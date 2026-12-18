"""Phase 2A outbox migration against a real, throwaway PostgreSQL cluster.

Starts a private cluster (initdb + pg_ctl on a unix socket in a temp dir), creates
the Supabase roles and the minimal shapes of the tables the triggers attach to,
applies ``20261012024141_domain_event_outbox.sql`` unchanged, and checks the
properties the outbox relies on: same-transaction writes, idempotency, RLS,
SKIP LOCKED claiming across concurrent sessions, leases, retries and
dead-lettering. Skips when no PostgreSQL server binaries are installed.
"""
from __future__ import annotations

import concurrent.futures
import json

import psycopg

import pytest

from tests.db.pg_harness import MIGRATIONS, Pg, pg_cluster, requires_pg

MIGRATION = MIGRATIONS / "20261012024141_domain_event_outbox.sql"
# The relay passes p_event_types, added by this follow-up migration.
CLAIM_TYPES_MIGRATION = MIGRATIONS / "20261013020000_domain_event_claim_handled_types.sql"

ORG = "11111111-1111-4111-8111-111111111111"
USER = "22222222-2222-4222-8222-222222222222"


pytestmark = requires_pg


BOOTSTRAP_SQL = f"""
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE SCHEMA auth;
CREATE TABLE auth.users (id uuid PRIMARY KEY);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
CREATE TABLE public.organizations (id uuid PRIMARY KEY);
CREATE TABLE public.workflow_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  workflow_id uuid,
  status text NOT NULL CHECK (status IN ('running','completed','failed','cancelled',
    'pending_approval','awaiting_approval','paused','partial_success','flagged_for_review',
    'verification_inconclusive')),
  parameters jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz
);
CREATE TABLE public.connectors (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  type text NOT NULL,
  status text NOT NULL DEFAULT 'connected',
  deleted_at timestamptz
);
GRANT USAGE ON SCHEMA public, auth TO anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.workflow_runs, public.connectors
  TO authenticated, service_role;
GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
INSERT INTO public.organizations VALUES ('{ORG}');
INSERT INTO auth.users VALUES ('{USER}');
"""


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BOOTSTRAP_SQL, MIGRATION.read_text(), CLAIM_TYPES_MIGRATION.read_text()) as server:
        yield server


@pytest.fixture(autouse=True)
def _clean(pg):
    pg.psql("TRUNCATE public.domain_event_outbox; DELETE FROM public.workflow_runs; DELETE FROM public.connectors;")
    yield


def _new_run(pg, status: str = "running") -> str:
    return pg.value(
        f"INSERT INTO public.workflow_runs (org_id, status) VALUES ('{ORG}', '{status}') RETURNING id;"
    )


def _events(pg, event_type: str | None = None) -> list[dict]:
    where = f"WHERE event_type = '{event_type}'" if event_type else ""
    out = pg.value(f"SELECT coalesce(json_agg(o ORDER BY id), '[]') FROM public.domain_event_outbox o {where};")
    return json.loads(out)


# ---------------------------------------------------------------- producers


def test_migration_is_idempotent(pg):
    pg.psql(MIGRATION.read_text())  # second apply must not fail
    pg.psql(CLAIM_TYPES_MIGRATION.read_text())  # and the follow-up re-applies on top of it
    assert pg.value("SELECT count(*) FROM pg_trigger WHERE tgname = 'workflow_runs_emit_terminal_event';") == "1"


def test_terminal_transition_emits_one_event(pg):
    run_id = _new_run(pg)
    assert _events(pg) == []
    pg.psql(f"UPDATE public.workflow_runs SET status = 'completed', completed_at = now() WHERE id = '{run_id}';")
    events = _events(pg)
    assert len(events) == 1
    ev = events[0]
    assert ev["event_type"] == "execution.outcome_finalized"
    assert ev["aggregate_id"] == run_id
    assert ev["idempotency_key"] == f"{run_id}:completed"
    assert ev["payload"]["previous_status"] == "running"
    assert ev["status"] == "pending" and ev["criticality"] == "critical"


def test_rolled_back_change_leaves_no_event(pg):
    run_id = _new_run(pg)
    pg.psql(f"BEGIN; UPDATE public.workflow_runs SET status = 'failed' WHERE id = '{run_id}'; ROLLBACK;")
    assert _events(pg) == []
    assert pg.value(f"SELECT status FROM public.workflow_runs WHERE id = '{run_id}';") == "running"


def test_event_commits_with_the_change_in_one_transaction(pg):
    run_id = _new_run(pg)
    out = pg.value(
        f"""BEGIN;
        UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';
        SELECT txid_current() = (SELECT xmin::text::bigint FROM public.domain_event_outbox
                                  WHERE aggregate_id = '{run_id}');
        COMMIT;"""
    )
    assert out == "t"  # same transaction id wrote the run change and the event


def test_non_terminal_and_repeat_updates_emit_nothing(pg):
    run_id = _new_run(pg)
    pg.psql(f"UPDATE public.workflow_runs SET status = 'pending_approval' WHERE id = '{run_id}';")
    pg.psql(f"UPDATE public.workflow_runs SET status = 'running' WHERE id = '{run_id}';")
    assert _events(pg) == []
    pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    pg.psql(f"UPDATE public.workflow_runs SET parameters = '{{\"outcome_finalized\": true}}' WHERE id = '{run_id}';")
    assert len(_events(pg)) == 1


def test_terminal_reclassification_emits_a_second_event(pg):
    run_id = _new_run(pg)
    pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    pg.psql(f"UPDATE public.workflow_runs SET status = 'verification_inconclusive' WHERE id = '{run_id}';")
    keys = [e["idempotency_key"] for e in _events(pg)]
    assert keys == [f"{run_id}:completed", f"{run_id}:verification_inconclusive"]


def test_insert_as_terminal_emits(pg):
    _new_run(pg, status="failed")
    assert len(_events(pg, "execution.outcome_finalized")) == 1


def test_same_transition_replayed_is_deduplicated(pg):
    run_id = _new_run(pg)
    pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    pg.psql(f"UPDATE public.workflow_runs SET status = 'running' WHERE id = '{run_id}';")
    pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    assert len(_events(pg)) == 1  # (event_type, idempotency_key) unique, ON CONFLICT DO NOTHING


def test_connector_disconnect_emits_once(pg):
    cid = pg.value(f"INSERT INTO public.connectors (org_id, type) VALUES ('{ORG}', 'hubspot') RETURNING id;")
    pg.psql(f"UPDATE public.connectors SET status = 'error' WHERE id = '{cid}';")
    assert _events(pg) == []
    pg.psql(f"UPDATE public.connectors SET deleted_at = now(), status = 'disconnected' WHERE id = '{cid}';")
    pg.psql(f"UPDATE public.connectors SET deleted_at = now() WHERE id = '{cid}';")  # already gone
    events = _events(pg, "source.disconnected")
    assert len(events) == 1
    assert events[0]["payload"]["connector_type"] == "hubspot"
    assert events[0]["payload"]["hard_deleted"] is False
    # Hard delete of an already-disconnected row does not emit again.
    pg.psql(f"DELETE FROM public.connectors WHERE id = '{cid}';")
    assert len(_events(pg, "source.disconnected")) == 1


def test_connected_source_hard_deleted_by_org_cascade_emits(pg):
    org2 = "33333333-3333-4333-8333-333333333333"
    pg.psql(f"INSERT INTO public.organizations VALUES ('{org2}');")
    pg.psql(f"INSERT INTO public.connectors (org_id, type) VALUES ('{org2}', 'zendesk');")
    pg.psql(f"DELETE FROM public.organizations WHERE id = '{org2}';")
    events = _events(pg, "source.disconnected")
    assert len(events) == 1 and events[0]["payload"]["hard_deleted"] is True
    assert events[0]["org_id"] == org2  # event outlives the org (no FK)


# ---------------------------------------------------------------- security


def test_user_jwt_write_still_emits_but_cannot_read_outbox(pg):
    run_id = _new_run(pg)
    pg.psql(
        f"""SET ROLE authenticated;
        SELECT set_config('request.jwt.claim.sub', '{USER}', false);
        UPDATE public.workflow_runs SET status = 'cancelled' WHERE id = '{run_id}';
        RESET ROLE;"""
    )
    assert len(_events(pg)) == 1  # SECURITY DEFINER trigger wrote it
    denied = pg.psql("SET ROLE authenticated; SELECT count(*) FROM public.domain_event_outbox;", check=False)
    assert denied.returncode != 0 and "permission denied" in denied.stderr
    denied = pg.psql("SET ROLE anon; SELECT * FROM public.claim_domain_events('x', 1, 30);", check=False)
    assert denied.returncode != 0 and "permission denied" in denied.stderr
    allowed = pg.psql("SET ROLE service_role; SELECT count(*) FROM public.claim_domain_events('svc', 1, 30);")
    assert allowed.stdout.strip() == "1"


def test_outbox_has_rls_enabled(pg):
    assert pg.value("SELECT relrowsecurity FROM pg_class WHERE relname = 'domain_event_outbox';") == "t"


# ---------------------------------------------------------------- relay RPCs


def _seed(pg, n: int) -> None:
    pg.psql(
        f"""INSERT INTO public.domain_event_outbox (org_id, event_type, aggregate_type, aggregate_id, idempotency_key)
        SELECT '{ORG}', 'test.event', 'test', g::text, 'k' || g FROM generate_series(1, {n}) g;"""
    )


def test_concurrent_claimers_never_share_an_event(pg):
    _seed(pg, 200)

    def claim(worker: str) -> list[str]:
        out = pg.value(
            f"SELECT string_agg(id::text, ',') FROM public.claim_domain_events('{worker}', 25, 60);"
        )
        return [x for x in out.split(",") if x]

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        batches = list(pool.map(claim, [f"w{i}" for i in range(8)]))
    claimed = [i for b in batches for i in b]
    assert len(claimed) == 200
    assert len(set(claimed)) == 200  # no event handed to two workers
    assert pg.value("SELECT count(DISTINCT lease_owner) FROM public.domain_event_outbox;") == "8"


def test_claim_skips_rows_locked_by_another_session(pg):
    _seed(pg, 3)
    with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres") as holder:
        locked, = holder.execute(
            "SELECT id FROM public.domain_event_outbox ORDER BY id LIMIT 1 FOR UPDATE"
        ).fetchone()
        # The lock is held until this context exits. A missing SKIP LOCKED fails promptly.
        claimed = pg.value(
            "SET statement_timeout='3s'; SELECT id FROM public.claim_domain_events('b', 10, 60);"
        ).splitlines()
        assert len(set(claimed)) == 2
        assert str(locked) not in claimed
    assert pg.value("SELECT id FROM public.claim_domain_events('c', 10, 60);") == str(locked)


def test_lease_expiry_lets_another_worker_reclaim_and_fences_the_old_one(pg):
    _seed(pg, 1)
    eid = pg.value("SELECT id FROM public.claim_domain_events('old', 1, 60);")
    assert pg.value("SELECT count(*) FROM public.claim_domain_events('new', 1, 60);") == "0"  # lease holds
    pg.psql("UPDATE public.domain_event_outbox SET lease_expires_at = now() - interval '1 second';")
    assert pg.value("SELECT id FROM public.claim_domain_events('new', 1, 60);") == eid
    assert pg.value(f"SELECT attempts FROM public.domain_event_outbox WHERE id = {eid};") == "2"
    assert pg.value(f"SELECT public.complete_domain_event({eid}, 'old', '{{}}');") == "f"  # fenced
    assert pg.value(f"SELECT public.fail_domain_event({eid}, 'old', 'x', '{{}}', 5);") == ""
    assert pg.value(f"SELECT public.complete_domain_event({eid}, 'new', ARRAY['h1']);") == "t"
    row = json.loads(pg.value(f"SELECT row_to_json(o) FROM public.domain_event_outbox o WHERE id = {eid};"))
    assert row["status"] == "delivered" and row["lease_owner"] is None and row["delivered_handlers"] == ["h1"]


def test_fail_schedules_retry_keeps_progress_then_dead_letters(pg):
    pg.psql(
        f"""INSERT INTO public.domain_event_outbox
        (org_id, event_type, aggregate_type, aggregate_id, idempotency_key, max_attempts)
        VALUES ('{ORG}', 'test.event', 'test', '1', 'k1', 2);"""
    )
    eid = pg.value("SELECT id FROM public.claim_domain_events('w', 1, 60);")
    assert pg.value(f"SELECT public.fail_domain_event({eid}, 'w', 'boom', ARRAY['h1'], 3600);") == "pending"
    assert pg.value("SELECT count(*) FROM public.claim_domain_events('w', 1, 60);") == "0"  # backing off
    row = json.loads(pg.value(f"SELECT row_to_json(o) FROM public.domain_event_outbox o WHERE id = {eid};"))
    assert row["delivered_handlers"] == ["h1"] and row["last_error"] == "boom" and row["attempts"] == 1
    pg.psql(f"UPDATE public.domain_event_outbox SET available_at = now() WHERE id = {eid};")
    assert pg.value("SELECT id FROM public.claim_domain_events('w', 1, 60);") == eid
    assert pg.value(f"SELECT public.fail_domain_event({eid}, 'w', 'boom again', ARRAY['h1'], 1);") == "dead"
    assert pg.value("SELECT count(*) FROM public.claim_domain_events('w', 5, 60);") == "0"


def test_crashed_worker_on_final_attempt_is_dead_lettered(pg):
    pg.psql(
        f"""INSERT INTO public.domain_event_outbox
        (org_id, event_type, aggregate_type, aggregate_id, idempotency_key, max_attempts)
        VALUES ('{ORG}', 'test.event', 'test', '1', 'k1', 1);"""
    )
    pg.value("SELECT id FROM public.claim_domain_events('crashed', 1, 60);")
    pg.psql("UPDATE public.domain_event_outbox SET lease_expires_at = now() - interval '1 second';")
    assert pg.value("SELECT count(*) FROM public.claim_domain_events('w', 1, 60);") == "0"
    assert pg.value("SELECT status FROM public.domain_event_outbox;") == "dead"


def test_stats_and_prune(pg):
    _seed(pg, 4)
    ids = pg.value("SELECT string_agg(id::text, ',') FROM public.claim_domain_events('w', 2, 60);").split(",")
    pg.psql(f"SELECT public.complete_domain_event({ids[0]}, 'w', '{{}}');")
    stats = json.loads(pg.value("SELECT public.domain_event_outbox_stats();"))
    assert stats["pending"] == 2 and stats["processing"] == 1 and stats["delivered"] == 1
    assert stats["dead"] == 0 and stats["oldest_pending_age_seconds"] >= 0
    assert pg.value("SELECT public.prune_domain_events(14, 100);") == "0"  # too recent
    pg.psql(f"UPDATE public.domain_event_outbox SET delivered_at = now() - interval '15 days' WHERE id = {ids[0]};")
    assert pg.value("SELECT public.prune_domain_events(14, 100);") == "1"
    assert pg.value("SELECT count(*) FROM public.domain_event_outbox;") == "3"


def test_lease_state_constraint_rejects_inconsistent_rows(pg):
    bad = pg.psql(
        f"""INSERT INTO public.domain_event_outbox
        (org_id, event_type, aggregate_type, aggregate_id, idempotency_key, status)
        VALUES ('{ORG}', 'test.event', 'test', '1', 'k1', 'processing');""",
        check=False,
    )
    assert bad.returncode != 0 and "domain_event_outbox_lease_consistent" in bad.stderr
    bad = pg.psql(
        f"""INSERT INTO public.domain_event_outbox
        (org_id, event_type, aggregate_type, aggregate_id, idempotency_key)
        VALUES ('{ORG}', 'NotDotted', 'test', '1', 'k1');""",
        check=False,
    )
    assert bad.returncode != 0


# ---------------------------------------------------------------- relay end to end


class _PsqlRpcClient:
    """Minimal supabase-py stand-in: ``rpc(name, params).execute()`` over psql."""

    def __init__(self, pg: Pg) -> None:
        self._pg = pg

    @staticmethod
    def _lit(value) -> str:
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, int):
            return str(value)
        if isinstance(value, list):
            inner = ",".join(_PsqlRpcClient._lit(str(v)) for v in value)
            return f"ARRAY[{inner}]::text[]"
        return "'" + str(value).replace("'", "''") + "'"

    def rpc(self, name: str, params: dict):
        args = ", ".join(f"{k} => {self._lit(v)}" for k, v in params.items())
        pg = self._pg

        class _Call:
            def execute(self_inner):
                if name == "claim_domain_events":
                    out = pg.value(f"SELECT coalesce(json_agg(c), '[]') FROM public.{name}({args}) c;")
                else:
                    out = pg.value(f"SELECT to_json(public.{name}({args}));")
                from types import SimpleNamespace

                return SimpleNamespace(data=json.loads(out) if out else None)

        return _Call()


def test_relays_on_two_replicas_deliver_each_event_exactly_once(pg):
    from app.services import domain_events as de

    for _ in range(60):
        run_id = _new_run(pg)
        pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    handled: list[str] = []
    de.reset_domain_event_handlers_for_tests()
    de.register_domain_event_handler(
        de.EVENT_EXECUTION_OUTCOME_FINALIZED, "record", lambda c, e: handled.append(e["event_id"])
    )
    try:
        relays = [
            de.DomainEventRelay(_PsqlRpcClient(pg), worker_id=f"replica-{i}", batch_size=7)
            for i in range(2)
        ]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            for _ in range(6):
                list(pool.map(lambda r: r.run_once(), relays))
    finally:
        de.reset_domain_event_handlers_for_tests()
    assert len(handled) == 60 and len(set(handled)) == 60
    stats = json.loads(pg.value("SELECT public.domain_event_outbox_stats();"))
    assert stats["delivered"] == 60 and stats["pending"] == 0 and stats["processing"] == 0


def test_relay_failure_is_persisted_and_retried_on_real_db(pg):
    from app.services import domain_events as de

    run_id = _new_run(pg)
    pg.psql(f"UPDATE public.workflow_runs SET status = 'failed' WHERE id = '{run_id}';")
    attempts: list[int] = []
    completed_ids = []
    attempted_ids = []

    def flaky(client, event):
        attempted_ids.append(event["event_id"])
        attempts.append(event["attempts"])
        if event["attempts"] == 1:
            raise RuntimeError("transient")

    de.reset_domain_event_handlers_for_tests()
    de.register_domain_event_handler(de.EVENT_EXECUTION_OUTCOME_FINALIZED, "ok", lambda c, e: completed_ids.append(e["event_id"]))
    de.register_domain_event_handler(de.EVENT_EXECUTION_OUTCOME_FINALIZED, "flaky", flaky)
    try:
        relay = de.DomainEventRelay(_PsqlRpcClient(pg), worker_id="w")
        first = relay.run_once()
        row = json.loads(pg.value("SELECT row_to_json(o) FROM public.domain_event_outbox o;"))
        assert first.retried == 1 and row["status"] == "pending" and row["delivered_handlers"] == ["ok"]
        assert "transient" in row["last_error"]
        pg.psql("UPDATE public.domain_event_outbox SET available_at = now();")  # skip the backoff wait
        second = relay.run_once()
        assert relay.run_once().claimed == 0
    finally:
        de.reset_domain_event_handlers_for_tests()
    assert len(completed_ids) == 1
    assert attempted_ids == completed_ids * 2
    assert second.delivered == 1 and attempts == [1, 2]
    row = json.loads(pg.value("SELECT row_to_json(o) FROM public.domain_event_outbox o;"))
    assert row["status"] == "delivered" and row["delivered_handlers"] == ["ok", "flaky"]


# ------------------------------------------- unhandled event types stay pending
# Release 1 gate: with the outcome-learning handler off, turning the relay on
# must not consume pending execution.outcome_finalized events.


def test_relay_leaves_unhandled_outcome_events_pending(pg):
    from app.services import domain_events as de

    for _ in range(12):
        run_id = _new_run(pg)
        pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    cid = pg.value(f"INSERT INTO public.connectors (org_id, type) VALUES ('{ORG}', 'gmail') RETURNING id;")
    pg.psql(f"UPDATE public.connectors SET deleted_at = now(), status = 'disconnected' WHERE id = '{cid}';")

    purged: list[str] = []
    de.reset_domain_event_handlers_for_tests()
    # Only the source purge handler is on (OUTCOME_LEARNING_HANDLER_ENABLED=false).
    de.register_domain_event_handler(de.EVENT_SOURCE_DISCONNECTED, "purge", lambda c, e: purged.append(e["event_id"]))
    try:
        relay = de.DomainEventRelay(_PsqlRpcClient(pg), worker_id="w", batch_size=50)
        for _ in range(3):
            relay.run_once()
    finally:
        de.reset_domain_event_handlers_for_tests()

    assert len(purged) == 1
    outcome = pg.value(
        "SELECT string_agg(DISTINCT status || ':' || attempts, ',') FROM public.domain_event_outbox "
        "WHERE event_type = 'execution.outcome_finalized';"
    )
    assert outcome == "pending:0"
    assert pg.value(
        "SELECT count(*) FROM public.domain_event_outbox WHERE event_type = 'execution.outcome_finalized' AND status = 'pending';"
    ) == "12"
    stats = json.loads(pg.value("SELECT public.domain_event_outbox_stats();"))
    assert stats["pending_by_type"] == {"execution.outcome_finalized": 12}


def test_relay_with_no_handlers_does_not_touch_the_outbox(pg):
    from app.services import domain_events as de

    run_id = _new_run(pg)
    pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    de.reset_domain_event_handlers_for_tests()
    result = de.DomainEventRelay(_PsqlRpcClient(pg), worker_id="w").run_once()
    assert result.claimed == 0
    assert pg.value("SELECT status || ':' || attempts FROM public.domain_event_outbox;") == "pending:0"


def test_claim_type_filter_and_empty_list(pg):
    run_id = _new_run(pg)
    pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    assert pg.value("SELECT count(*) FROM public.claim_domain_events('w', 10, 60, ARRAY['source.disconnected']);") == "0"
    assert pg.value("SELECT count(*) FROM public.claim_domain_events('w', 10, 60, ARRAY[]::text[]);") == "0"
    assert pg.value("SELECT status FROM public.domain_event_outbox;") == "pending"
    # NULL keeps the old any-type behaviour for callers not yet passing types.
    assert pg.value("SELECT count(*) FROM public.claim_domain_events('w', 10, 60);") == "1"


def test_release_returns_event_without_spending_an_attempt(pg):
    run_id = _new_run(pg)
    pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    eid = pg.value("SELECT id FROM public.claim_domain_events('w', 1, 60);")
    assert pg.value(f"SELECT attempts FROM public.domain_event_outbox WHERE id = {eid};") == "1"
    assert pg.value(f"SELECT public.release_domain_event({eid}, 'someone-else');") == "f"
    assert pg.value(f"SELECT public.release_domain_event({eid}, 'w');") == "t"
    row = pg.value(f"SELECT status || ':' || attempts || ':' || (lease_owner IS NULL) FROM public.domain_event_outbox WHERE id = {eid};")
    assert row == "pending:0:true"
    denied = pg.psql(f"SET ROLE authenticated; SELECT public.release_domain_event({eid}, 'w');", check=False)
    assert denied.returncode != 0 and "permission denied" in denied.stderr


def test_real_outbox_relay_handler_effect_and_privacy_safe_link(pg, monkeypatch, caplog):
    """Real PostgreSQL run -> trigger -> claimed relay -> durable consumer effect.

    This is an isolated *partial* runtime handoff, not a complete agent/play
    execution and not a production acceptance test.
    """
    import logging
    import re
    from app.services import domain_events as de

    monkeypatch.setenv("PR605_EXECUTION_EDGE_TELEMETRY_ENABLED", "true")
    monkeypatch.setenv("PR605_EXECUTION_EDGE_HMAC_KEY", "synthetic-postgres-evidence-key-" * 2)
    pg.psql("""CREATE TABLE IF NOT EXISTS public.gate26_consumer_effects (
        event_id bigint PRIMARY KEY, aggregate_id uuid NOT NULL,
        effect_kind text NOT NULL CHECK (effect_kind = 'synthetic_recorded')
    ); TRUNCATE public.gate26_consumer_effects;""")
    run_id = _new_run(pg)
    pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{run_id}';")
    row = _events(pg)[0]
    assert row["aggregate_id"] == run_id

    def persist_effect(_client, event):
        # Simulates a real idempotent consumer write, rather than a list append.
        # Event and aggregate identities come from the claimed database row.
        assert event["aggregate_type"] == "workflow_run"
        assert event["aggregate_id"] == run_id
        pg.psql(
            "INSERT INTO public.gate26_consumer_effects (event_id, aggregate_id, effect_kind) "
            f"VALUES ({int(event['id'])}, '{run_id}', 'synthetic_recorded') "
            "ON CONFLICT (event_id) DO NOTHING;"
        )

    de.reset_domain_event_handlers_for_tests()
    de.register_domain_event_handler(de.EVENT_EXECUTION_OUTCOME_FINALIZED,
                                     "gate26_synthetic_effect", persist_effect)
    try:
        relay = de.DomainEventRelay(_PsqlRpcClient(pg), worker_id="gate26-acceptance")
        with caplog.at_level(logging.INFO, logger="app.runtime_execution_edges"):
            tick = relay.run_once()
            replay = relay.run_once()
    finally:
        de.reset_domain_event_handlers_for_tests()
    assert tick.delivered == 1 and replay.claimed == 0
    assert pg.value("SELECT count(*) FROM public.gate26_consumer_effects;") == "1"
    effect = json.loads(pg.value(
        "SELECT row_to_json(e) FROM public.gate26_consumer_effects e;"
    ))
    assert effect["aggregate_id"] == run_id
    delivered = _events(pg)[0]
    assert delivered["status"] == "delivered"
    assert delivered["delivered_handlers"] == ["gate26_synthetic_effect"]
    lines = caplog.text.splitlines()
    link = next(x for x in lines if "kind=workflow_run_outbox" in x)
    consumer = next(x for x in lines if "owner=event_consumer stage=completed" in x)
    event_digest = re.search(r"event=([0-9a-f]{24})", link).group(1)
    assert f"correlation={event_digest}" in consumer
    assert run_id not in caplog.text
    assert "runtime_edge_link_v1" in link


# --- Recovered from historical PR #611 (e2e6c84f): cases development lacked ---


def test_telemetry_failure_after_sql_effect_does_not_redeliver(pg, monkeypatch):
    """Real relay/SQL settlement; an unavailable evidence sink is advisory."""
    from app.services import domain_events as events
    from app.services import runtime_execution_edge_telemetry as telemetry

    monkeypatch.setenv("PR605_EXECUTION_EDGE_TELEMETRY_ENABLED", "true")
    monkeypatch.setenv("PR605_EXECUTION_EDGE_HMAC_KEY", "isolated-correlation-key-" * 3)
    def sink(message, *args):
        if "completed" in args:
            raise RuntimeError("log sink unavailable after commit")
    monkeypatch.setattr(telemetry.logger, "info", sink)
    run_id = _new_run(pg)
    pg.psql(f"UPDATE public.workflow_runs SET status='completed' WHERE id='{run_id}'")
    pg.psql("CREATE TABLE qa_sink_failure_effects (event_id bigint PRIMARY KEY)")
    def consume(_client, event):
        pg.psql(f"INSERT INTO qa_sink_failure_effects VALUES ({int(event['id'])})")
    events.reset_domain_event_handlers_for_tests()
    events.register_domain_event_handler(events.EVENT_EXECUTION_OUTCOME_FINALIZED, "sql-effect", consume)
    try:
        first = events.DomainEventRelay(_PsqlRpcClient(pg), worker_id="first").run_once()
        second = events.DomainEventRelay(_PsqlRpcClient(pg), worker_id="restarted").run_once()
    finally:
        events.reset_domain_event_handlers_for_tests()
    assert first.delivered == 1 and first.retried == 0
    assert second.claimed == 0
    assert pg.value("SELECT count(*) FROM qa_sink_failure_effects") == "1"
    assert pg.value("SELECT status FROM public.domain_event_outbox") == "delivered"
