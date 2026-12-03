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


def run_guarded_fixture_writer(pg, args, owner, write):
    """Apply the candidate policy to real recorder calls from this fixture only."""
    with _connect(pg) as cx:
        cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
        verdict = _call(cx, GATE, (*args, owner))
    return verdict, write() if verdict == "owned" else None
