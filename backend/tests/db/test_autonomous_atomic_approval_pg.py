"""Atomic autonomous approval claims on disposable PostgreSQL, including revocation."""
from __future__ import annotations
import concurrent.futures
import json
import os
import pytest
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_write_invoke_idempotency_pg import BOOTSTRAP_SQL, ORG_A

pytestmark = requires_pg
RUN = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
MIGRATION = MIGRATIONS / "20261016032018_write_invoke_idempotency.sql"
GRANTS = MIGRATIONS / "20261016032029_write_invoke_idempotency_grants.sql"
ATOMIC = MIGRATIONS / "20261102095000_autonomous_atomic_write_claim.sql"
BOOT = BOOTSTRAP_SQL + f"""
CREATE FUNCTION auth.role() RETURNS text LANGUAGE sql STABLE AS $$ SELECT 'service_role'::text $$;
CREATE TABLE public.workflow_runs (
    id uuid PRIMARY KEY, org_id uuid NOT NULL,
    approval_status text, required_approvals integer);
INSERT INTO public.workflow_runs VALUES ('{RUN}', '{ORG_A}', 'approved', 1);
"""

def _call(pg, key):
    return json.loads(pg.psql(f"""SET ROLE service_role;
SELECT public.claim_approved_autonomous_write(
'{ORG_A}'::uuid, '{RUN}'::uuid, '{key}', 'hubspot.contacts.update', 'logical-1', 60)::text;
""").stdout.strip())

def test_atomic_approval_revocation_and_replay(tmp_path):
    with pg_cluster(BOOT, MIGRATION.read_text(), GRANTS.read_text(), ATOMIC.read_text()) as pg:
        first = _call(pg, "atomic-first")
        assert first["outcome"] == "claimed" and first["claim_token"]
        assert _call(pg, "atomic-first")["outcome"] == "blocked"
        pg.psql(f"UPDATE public.workflow_runs SET approval_status='revoked' WHERE id='{RUN}';")
        denied = _call(pg, "atomic-second")
        assert denied["outcome"] == "blocked"
        assert denied["reason"] == "approval_revoked_or_missing"
        assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency;") == "1"
        pg.stop()
        opts=f"-k {pg.sock} -p {pg.port} -c listen_addresses='' -c fsync=off"
        import subprocess
        subprocess.run(pg._cmd("pg_ctl", "-D", str(pg.data), "-o", opts, "-w",
                               "-l", str(pg.root / "restart.log"), "start"),
                       check=True, capture_output=True)
        assert _call(pg, "atomic-first")["outcome"] == "blocked"
        assert _call(pg, "atomic-second")["outcome"] == "blocked"

def test_atomic_claim_same_key_has_single_winner():
    with pg_cluster(BOOT, MIGRATION.read_text(), GRANTS.read_text(), ATOMIC.read_text()) as pg:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            rows=list(pool.map(lambda _: _call(pg, "race-1"),range(6)))
        assert sum(row["outcome"] == "claimed" for row in rows) == 1
        assert sum(row["outcome"] == "blocked" for row in rows) == 5

def test_concurrent_revocation_wins_before_claim():
    """An uncommitted revocation holds the run lock until commit."""
    import threading
    import time
    with pg_cluster(BOOT, MIGRATION.read_text(), GRANTS.read_text(), ATOMIC.read_text()) as pg:
        started = threading.Event()
        errors = []
        def revoke():
            try:
                # Signal before transaction start, then allow it to acquire
                # the row lock before the claimant attempts the RPC.
                started.set()
                pg.psql(f"""BEGIN;
UPDATE public.workflow_runs SET approval_status='revoked' WHERE id='{RUN}';
SELECT pg_sleep(1);
COMMIT;""")
            except Exception as exc:
                errors.append(str(exc))
        thread=threading.Thread(target=revoke)
        thread.start()
        assert started.wait(timeout=2)
        time.sleep(.25)
        result=_call(pg, "concurrent-revoked")
        thread.join(timeout=5)
        assert not thread.is_alive() and not errors
        assert result["outcome"] == "blocked", result
        assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency") == "0"


# Exercise the additive dispatch migration with the existing ledger, real
# recovery leases and independently connected PostgreSQL transactions.
from tests.db.test_write_invoke_idempotency_pg import ORG_B

CONTEXT = MIGRATIONS / "20261118030000_write_recovery_context.sql"
DUE = MIGRATIONS / "20261118040000_write_recovery_due_queue.sql"
LEASES = MIGRATIONS / "20261118050000_write_recovery_leases.sql"
DISPATCH = MIGRATIONS / "20261128150000_run_write_dispatch_commit.sql"
ACTION = "hubspot.contacts.update"
OTHER_RUN = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"


@pytest.fixture
def fenced_pg():
    from tests.db.write_recovery_context_fixture import AUTH_ROLE_SQL
    with pg_cluster(
        BOOT, MIGRATION.read_text(), GRANTS.read_text(), ATOMIC.read_text(),
        AUTH_ROLE_SQL, CONTEXT.read_text(), DUE.read_text(), LEASES.read_text(),
        DISPATCH.read_text(),
        f"INSERT INTO public.workflow_runs VALUES ('{OTHER_RUN}','{ORG_A}','approved',1);",
    ) as pg:
        yield pg


def _fenced_rpc(pg, expr):
    return json.loads(pg.psql(
        "SET ROLE service_role; SET request.jwt.claim.role='service_role'; "
        f"SELECT {expr}::text;"
    ).stdout.strip())


def _reserve(pg, key, run=RUN):
    return _fenced_rpc(pg,
        f"public.claim_approved_autonomous_write('{ORG_A}'::uuid,"
        f"'{run}'::uuid,'{key}','{ACTION}','logical',60)")


def _bind(pg, key, claim):
    return _fenced_rpc(pg,
        f"public.bind_write_recovery_context('{ORG_A}'::uuid,'{key}',"
        f"'{claim['claim_token']}'::uuid,'{ACTION}','conn-a','{{}}'::jsonb)")


def _dispatch(pg, key, claim, *, run=RUN, org=ORG_A, action=ACTION, generation=None):
    gen = claim["claim_generation"] if generation is None else generation
    return _fenced_rpc(pg,
        f"public.commit_run_write_dispatch('{org}'::uuid,'{run}'::uuid,"
        f"'{key}','{claim['claim_token']}'::uuid,{gen}::bigint,'{action}')")


def _prepare(pg, key):
    claim = _reserve(pg, key)
    assert claim["outcome"] == "claimed"
    assert _bind(pg, key, claim)["outcome"] == "bound"
    return claim


def test_revocation_after_reservation_denies_dispatch(fenced_pg):
    pg = fenced_pg
    claim = _prepare(pg, "revoked")
    pg.psql(f"UPDATE public.workflow_runs SET approval_status='revoked' WHERE id='{RUN}'")
    assert _dispatch(pg, "revoked", claim)["outcome"] == "denied"
    assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency WHERE dispatch_committed_at IS NOT NULL") == "0"


def test_dispatch_commit_wins_once_then_revocation_cannot_reauthorize(fenced_pg):
    pg = fenced_pg
    claim = _prepare(pg, "single")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: _dispatch(pg, "single", claim), range(6)))
    assert sum(r["outcome"] == "committed" for r in results) == 1
    assert sum(r["reason"] == "dispatch_already_committed"
               for r in results if r["outcome"] == "rejected") == 5
    pg.psql(f"UPDATE public.workflow_runs SET approval_status='revoked' WHERE id='{RUN}'")
    assert _dispatch(pg, "single", claim)["outcome"] == "rejected"
    assert _reserve(pg, "single")["outcome"] == "blocked"
    assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency WHERE dispatch_claim_generation=claim_generation") == "1"


def test_dispatch_requires_exact_live_prepared_claim(fenced_pg):
    pg = fenced_pg
    claim = _reserve(pg, "fenced")
    assert _dispatch(pg, "fenced", claim)["outcome"] == "rejected"
    assert _bind(pg, "fenced", claim)["outcome"] == "bound"
    assert _dispatch(pg, "fenced", claim, run=OTHER_RUN)["outcome"] == "rejected"
    assert _dispatch(pg, "fenced", claim, org=ORG_B)["outcome"] == "rejected"
    assert _dispatch(pg, "fenced", claim, action="hubspot.contacts.create")["outcome"] == "rejected"
    assert _dispatch(pg, "fenced", claim, generation=claim["claim_generation"]+1)["outcome"] == "rejected"
    assert _dispatch(pg, "fenced", {**claim, "claim_token": OTHER_RUN})["outcome"] == "rejected"
    pg.psql("UPDATE public.write_invoke_idempotency SET lease_expires_at=clock_timestamp()-interval '1 second'")
    assert _dispatch(pg, "fenced", claim)["outcome"] == "rejected"
    assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency WHERE dispatch_committed_at IS NOT NULL") == "0"


def test_committed_dispatch_expiration_blocks_retry_and_negative_recovery(fenced_pg):
    pg = fenced_pg
    claim = _prepare(pg, "recovery")
    assert _dispatch(pg, "recovery", claim)["outcome"] == "committed"
    pg.psql("UPDATE public.write_invoke_idempotency SET lease_expires_at=clock_timestamp()-interval '1 second'")
    lease = _fenced_rpc(pg, "coalesce((SELECT row_to_json(x) FROM public.claim_due_write_recoveries(1,60) x),'{}'::json)")
    assert lease["idempotency_key"] == "recovery"
    assert _reserve(pg, "recovery")["outcome"] == "blocked"
    assert _dispatch(pg, "recovery", claim)["outcome"] == "rejected"
    # Even a service-role caller with the valid recovery token cannot
    # release a committed generation using negative readback alone.
    neg = pg.psql("SET ROLE service_role; SET request.jwt.claim.role='service_role'; "
        f"SELECT public.settle_leased_write_recovery('{ORG_A}'::uuid,'recovery',"
        f"'{lease['recovery_lease_token']}'::uuid,'failed','{{}}'::jsonb)", check=False)
    assert neg.returncode != 0
    assert "committed_dispatch_requires_reconciliation" in neg.stderr
    assert pg.value("SELECT status FROM public.write_invoke_idempotency") == "uncertain"
    stale = _fenced_rpc(pg,
        f"public.finalize_write_invoke_idempotency('{ORG_A}'::uuid,'recovery',"
        f"'{claim['claim_token']}'::uuid,'completed','{{}}'::jsonb)")
    assert stale["outcome"] == "rejected"
    positive = _fenced_rpc(pg,
        f"public.settle_leased_write_recovery('{ORG_A}'::uuid,'recovery',"
        f"'{lease['recovery_lease_token']}'::uuid,'completed',"
        f"'{{\"success\":true,\"action\":\"{ACTION}\",\"data\":{{\"id\":\"verified-1\"}}}}'::jsonb)")
    assert positive["outcome"] == "reconciled"
    replay = _reserve(pg, "recovery")
    assert replay["outcome"] == "replay"
    assert replay["result"]["data"]["id"] == "verified-1"


def test_dispatch_rpc_not_callable_by_authenticated(fenced_pg):
    pg = fenced_pg
    claim = _prepare(pg, "forbidden")
    result = pg.psql("SET ROLE authenticated; SET request.jwt.claim.role='authenticated'; "
        f"SELECT public.commit_run_write_dispatch('{ORG_A}'::uuid,'{RUN}'::uuid,"
        f"'forbidden','{claim['claim_token']}'::uuid,1::bigint,'{ACTION}')", check=False)
    assert result.returncode != 0
    assert "permission denied" in result.stderr.lower()


def test_pre_dispatch_failure_cannot_downgrade_run_bound_key(fenced_pg):
    pg = fenced_pg
    claim = _prepare(pg, "no-downgrade")
    pg.psql(f"UPDATE public.workflow_runs SET approval_status='revoked' WHERE id='{RUN}'")
    assert _dispatch(pg, "no-downgrade", claim)["outcome"] == "denied"
    failed = _fenced_rpc(pg,
        f"public.finalize_write_invoke_idempotency('{ORG_A}'::uuid,'no-downgrade',"
        f"'{claim['claim_token']}'::uuid,'failed','{{}}'::jsonb)")
    assert failed["outcome"] == "finalized"
    generic = _fenced_rpc(pg,
        f"public.claim_write_invoke_idempotency('{ORG_A}'::uuid,"
        f"'no-downgrade','{ACTION}','logical',60)")
    assert generic["outcome"] == "blocked" and generic["reason"] == "claim_run_mismatch"
    other = _reserve(pg, "no-downgrade", run=OTHER_RUN)
    assert other["outcome"] == "blocked" and other["reason"] == "claim_run_mismatch"
    assert _reserve(pg, "no-downgrade")["outcome"] == "blocked"
    assert pg.value("SELECT claim_generation FROM public.write_invoke_idempotency") == "1"
    assert pg.value("SELECT status FROM public.write_invoke_idempotency") == "failed"
