"""Disposable Core owner prototype; not used by product finalizers."""
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row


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


def prove_step_route_identity(pg, args):
    """Two same-run writes to the same CRM record must not inherit each other's owner."""
    from app.services.connector_output_refs import collect_connector_output_refs
    from app.services.execution_outcome import ExecutionOutcomeEvent, _play_writes
    from tests.master_qa.nexus_terminal_legacy_proof import record_owned_legacy_step

    org, env, label, run, first_step, first_receipt = args
    second_step, second_receipt, decision = (str(uuid4()) for _ in range(3))
    resolve = "SELECT public.qa_resolve_step_actioned_owner(%s,%s,%s,%s,%s)"
    first = args[:5]
    second = (*args[:4], second_step)
    with _connect(pg) as cx, cx.transaction(force_rollback=True):
        cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
        # Duplicate the provider-facing result into a different persisted step.
        # Explicit fixture records represent a separate logical write; this
        # does not run an extra provider call or bypass product dispatch.
        cx.execute("""
            INSERT INTO public.workflow_steps
                (id,org_id,run_id,step_id,step_index,step_name,step_type,status,output_snapshot)
            SELECT %s,org_id,run_id,step_id||'-second',step_index+1,step_name,step_type,status,output_snapshot
            FROM public.workflow_steps WHERE id=%s
        """, (second_step, first_step))
        with cx.cursor(row_factory=dict_row) as cursor:
            snapshots = cursor.execute("""
                SELECT * FROM public.workflow_steps WHERE id IN (%s,%s) ORDER BY step_index
            """, (first_step, second_step)).fetchall()
        assert len(snapshots) == 2
        refs = collect_connector_output_refs(snapshots)
        event = ExecutionOutcomeEvent(org_id=org, run_id=run, status="completed", source="workflow",
                                      metadata={"connector_output_refs": refs})
        writes = _play_writes(event)
        assert len(writes) == 2
        assert writes[0]["action"] == writes[1]["action"]
        source_id = snapshots[0]["output_snapshot"]["verification"]["resource_id"]
        assert source_id
        assert writes[0]["output"]["entity_id"] == writes[1]["output"]["entity_id"] == source_id
        assert "step_row_id" not in refs[0] and "step_row_id" not in refs[1]
        assert _call(cx, resolve, second) is None  # No inference from identical projections.
        assert record_owned_legacy_step(pg, cx, second) == ("deferred", None)
        cx.execute("""
            INSERT INTO public.write_invoke_idempotency
            SELECT (jsonb_populate_record(NULL::public.write_invoke_idempotency,
              to_jsonb(w)||jsonb_build_object('id',%s::uuid, 'idempotency_key',idempotency_key||'-second'))).*
            FROM public.write_invoke_idempotency w WHERE id=%s
        """, (second_receipt, first_receipt))
        cx.execute("""
            INSERT INTO public.core_governed_decision_links
            SELECT (jsonb_populate_record(NULL::public.core_governed_decision_links,
              to_jsonb(l)||jsonb_build_object('step_row_id',%s::uuid,'decision_id',%s::uuid,
              'receipt_id',%s::uuid,'write_key',write_key||'-second','step_key',step_key||'-second',
              'qa_actioned_recorder','legacy'))).*
            FROM public.core_governed_decision_links l WHERE receipt_id=%s
        """, (second_step, decision, second_receipt, first_receipt))
        assert _call(cx, resolve, first) == {"receipt_id": first_receipt, "owner": "receipt"}
        assert _call(cx, resolve, second) == {"receipt_id": second_receipt, "owner": "legacy"}
        assert _call(cx, GATE, (*first, first_receipt, "legacy")) == "excluded"
        assert _call(cx, GATE, (*second, second_receipt, "receipt")) == "excluded"
        assert _call(cx, GATE, (*second, second_receipt, "legacy")) == "owned"
        assert _call(cx, GATE, (*second, first_receipt, "legacy")) == "deferred"
        assert record_owned_legacy_step(pg, cx, first) == ("excluded", None)
        with cx.transaction(force_rollback=True):
            verdict, discarded_id = record_owned_legacy_step(pg, cx, second)
            assert verdict == "recorded" and discarded_id
        assert not _call(cx, "SELECT EXISTS (SELECT 1 FROM public.intelligence_outcome_events WHERE id=%s)",
                         (discarded_id,))
        verdict, recorded_id = record_owned_legacy_step(pg, cx, second)
        assert verdict == "recorded" and recorded_id != discarded_id
        assert record_owned_legacy_step(pg, cx, second) == ("replay", recorded_id)
        assert not _call(cx, "SELECT EXISTS (SELECT 1 FROM public.nexus_trusted_play_outcome_links WHERE actioned_id=%s)",
                         (recorded_id,))
        for index in (0, 1, 3, 4):
            wrong = list(first)
            wrong[index] = str(uuid4())
            assert _call(cx, resolve, wrong) is None
        assert _call(cx, resolve, (*first[:2], label.upper(), *first[3:])) is None
        with cx.transaction(force_rollback=True):
            cx.execute(
                "UPDATE public.nexus_exact_learning_consent SET revoked_at=clock_timestamp() "
                "WHERE grant_id=(SELECT grant_id FROM public.nexus_step_consent_pins WHERE step_row_id=%s)",
                (first_step,),
            )
            assert _call(cx, resolve, first) == {"receipt_id": first_receipt, "owner": "receipt"}
            assert _call(cx, GATE, (*first, first_receipt, "receipt")) == "deferred"
            assert _call(cx, GATE, (*first, first_receipt, "legacy")) == "excluded"
            assert _call(cx, GATE, (*second, second_receipt, "legacy")) == "owned"
        cx.execute("SET LOCAL request.jwt.claim.role = 'authenticated'")
        assert _call(cx, resolve, first) is None
