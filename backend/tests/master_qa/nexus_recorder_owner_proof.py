"""Disposable Core owner prototype; not used by product finalizers."""
from pathlib import Path
from uuid import uuid4

import psycopg


FIXTURE = Path(__file__).parent / "fixtures/nexus_exact_recorder_owner_candidate.sql"
PIN = "SELECT public.qa_pin_actioned_recorder(%s,%s,%s,%s,%s,%s)"
GATE = "SELECT public.qa_guard_actioned_recorder(%s,%s,%s,%s,%s,%s,%s)"


def _connect(pg):
    return psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres")


def _call(cx, query, args):
    return cx.execute(query, args).fetchone()[0]


def pin_fixture_recorder_before_dispatch(pg, ctx, key):
    """Select the owner of the real staged write, before provider dispatch."""
    with _connect(pg) as cx:
        cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
        row, = cx.execute(
            """SELECT environment_id, step_row_id, receipt_id FROM public.core_governed_decision_links
               WHERE org_id=%s AND run_id=%s AND step_key=%s AND write_key=%s""",
            (ctx.org_id, str(ctx.run_id), str(ctx.step_id), key),
        ).fetchall()
        env, step, receipt = row
        assert receipt is None
        args = (ctx.org_id, env, str(ctx.run_id), step, key)
        assert _call(cx, PIN, (ctx.org_id, str(uuid4()), *args[2:], "receipt")) == "deferred"
        assert _call(cx, PIN, (*args[:3], str(uuid4()), key, "receipt")) == "deferred"
        with cx.transaction(force_rollback=True):
            assert _call(cx, PIN, (*args, "legacy")) == "pinned"
            assert _call(cx, PIN, (*args, "receipt")) == "conflict"
        assert _call(cx, PIN, (*args, "receipt")) == "pinned"
        assert _call(cx, PIN, (*args, "receipt")) == "unchanged"
        assert _call(cx, PIN, (*args, "legacy")) == "conflict"


def prove_recorder_ownership(pg, receipt, original, run_id):
    with _connect(pg) as cx:
        cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
        row, = cx.execute(
            "SELECT step_row_id, write_key FROM public.core_governed_decision_links WHERE receipt_id=%s",
            (receipt["id"],),
        ).fetchall()
        step, key = row
        scope = original.scope
        args = (scope.org_id, original.environment_id, scope.environment, run_id, step, receipt["id"])
        for sequence in (("legacy", "receipt"), ("receipt", "legacy")):
            assert {_call(cx, GATE, (*args, who)) for who in sequence} == {"excluded", "owned"}
        assert _call(cx, GATE, (*args, "legacy")) == "excluded"
        assert _call(cx, GATE, (*args, "receipt")) == "owned"
        for index in (0, 1, 3, 4, 5):
            wrong = list(args)
            wrong[index] = str(uuid4())
            assert _call(cx, GATE, (*wrong, "receipt")) == "deferred"
            assert _call(cx, GATE, (*wrong, "legacy")) == "deferred"
        assert _call(cx, GATE, (*args[:2], "other", *args[3:], "receipt")) == "deferred"
        assert _call(cx, PIN, (scope.org_id, original.environment_id, run_id, step, key, "legacy")) == "conflict"
        with cx.transaction(force_rollback=True):
            cx.execute(
                "UPDATE public.workflow_steps SET output_snapshot=output_snapshot-'outcome_verified' WHERE id=%s",
                (step,),
            )
            assert _call(cx, GATE, (*args, "receipt")) == "deferred"
            assert _call(cx, GATE, (*args, "legacy")) == "excluded"
        with cx.transaction(force_rollback=True):
            cx.execute(
                "UPDATE public.nexus_exact_learning_consent SET revoked_at=clock_timestamp() "
                "WHERE grant_id=(SELECT grant_id FROM public.nexus_step_consent_pins WHERE step_row_id=%s)",
                (step,),
            )
            assert _call(cx, GATE, (*args, "receipt")) == "deferred"
            assert _call(cx, GATE, (*args, "legacy")) == "excluded"
        with cx.transaction(force_rollback=True):
            cx.execute("UPDATE public.core_governed_decision_links SET qa_actioned_recorder=NULL WHERE receipt_id=%s",
                       (receipt["id"],))
            assert _call(cx, PIN, (scope.org_id, original.environment_id, run_id, step, key, "receipt")) == "deferred"
            assert _call(cx, GATE, (*args, "legacy")) == _call(cx, GATE, (*args, "receipt")) == "deferred"
        # Exercise the reciprocal settled owner policy on the same isolated
        # fixture. Direct row writes here are privileged test setup, not a
        # supported repin operation.
        with cx.transaction(force_rollback=True):
            cx.execute("UPDATE public.core_governed_decision_links SET qa_actioned_recorder='legacy' WHERE receipt_id=%s",
                       (receipt["id"],))
            assert _call(cx, GATE, (*args, "receipt")) == "excluded"
            assert _call(cx, GATE, (*args, "legacy")) == "owned"
        assert not _call(cx, "SELECT has_function_privilege('service_role',%s,'EXECUTE')",
                         ("public.qa_guard_actioned_recorder(uuid,uuid,text,uuid,uuid,uuid,text)",))
        return args


def run_guarded_fixture_writer(pg, args, owner, write, *, rollback=False):
    """Keep the candidate check and real receipt-backed insert in one fixture transaction."""
    from types import SimpleNamespace
    from psycopg.types.json import Jsonb
    from tests.master_qa.canonical_pg_repository import PgTable

    org, env, label, run, step, receipt = args
    with _connect(pg) as cx, cx.transaction(force_rollback=rollback):
        cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
        # Serialize before the shared guard. The existing recorder takes an
        # exclusive receipt lock as well; taking a shared lock first would
        # allow a lock-upgrade deadlock between two otherwise valid retries.
        found = cx.execute(
            "SELECT id FROM public.write_invoke_idempotency WHERE id=%s AND org_id=%s "
            "AND authority_run_id=%s AND status='completed' AND dispatch_committed_at IS NOT NULL FOR UPDATE",
            (receipt, org, run),
        ).fetchone()
        if not found:
            return "deferred", None
        verdict = _call(cx, GATE, (*args, owner))
        if verdict != "owned":
            return verdict, None

        class BoundRecorderClient:
            def table(self, name):
                assert name == "write_invoke_idempotency", name
                return PgTable(pg, name, connection=cx)

            def rpc(self, name, params):
                assert owner == "receipt" and name == "record_nexus_trusted_play_action"
                fields = ("p_org_id", "p_environment_id", "p_environment", "p_receipt_id")
                assert tuple(params[k] for k in fields) == (org, env, label, receipt)

                def execute():
                    cx.execute("SET LOCAL ROLE service_role")
                    value = _call(cx, "SELECT public.record_nexus_trusted_play_action(%s,%s,%s,%s,%s,%s)",
                                  (org, env, label, receipt, params["p_action"], Jsonb(params["p_candidates"])))
                    return SimpleNamespace(data=str(value) if value else None)
                return SimpleNamespace(execute=execute)

        # The fixture never hands out a write client for the legacy path.
        assert owner == "receipt"
        return verdict, write(BoundRecorderClient())
