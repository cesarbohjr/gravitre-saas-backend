"""Test the real service-only bridge over immutable Core receipt lineage."""
import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_core_exact_decision_scope_pg import SCHEMA, SEED


SETUP = """
ALTER TABLE public.workflow_runs ADD COLUMN required_approvals integer NOT NULL DEFAULT 1,
  ADD COLUMN approval_status text NOT NULL DEFAULT 'approved', ADD COLUMN parameters jsonb;
ALTER TABLE public.workflow_steps ADD COLUMN output_snapshot jsonb, ADD COLUMN step_index integer DEFAULT 0;
UPDATE public.workflow_steps SET output_snapshot='{"outcome_verified":true,"outcome_effect":"created"}';
CREATE TABLE public.play_runs (id uuid PRIMARY KEY, org_id uuid NOT NULL, workflow_run_ids jsonb);
INSERT INTO public.play_runs VALUES (
  '00000000-0000-0000-0000-000000000023','00000000-0000-0000-0000-000000000001',
  '["00000000-0000-0000-0000-000000000004"]'
);
UPDATE public.workflow_runs SET environment_id='00000000-0000-0000-0000-000000000002',
  parameters='{"_core_trusted_play_delivery":"receipt-outbox-v1",
  "terminal_outcome_version":2,"outcome_rollup":{"status":"completed","consequential":1,"verified":1},
  "_offline_play_approval_ready":true,"_offline_play_reservation":{
  "org_id":"00000000-0000-0000-0000-000000000001",
  "environment_id":"00000000-0000-0000-0000-000000000002",
  "workflow_id":"00000000-0000-0000-0000-000000000005",
  "play_run_id":"00000000-0000-0000-0000-000000000023"},
  "play":{"run_id":"00000000-0000-0000-0000-000000000023","execution_authority":"canonical_workflow_runtime"}}';
"""

ASSERTIONS = """
DO $$
DECLARE
  org constant uuid := '00000000-0000-0000-0000-000000000001';
  env constant uuid := '00000000-0000-0000-0000-000000000002';
  run constant uuid := '00000000-0000-0000-0000-000000000004';
  receipt constant uuid := '00000000-0000-0000-0000-000000000008';
  expected jsonb := jsonb_build_object('environmentId',env,'receipts',jsonb_build_array(receipt));
BEGIN
  PERFORM set_config('request.jwt.claim.role','authenticated',true);
  IF has_function_privilege('authenticated','public.read_core_offline_play_delivery(uuid,uuid)','EXECUTE')
    OR public.read_core_offline_play_delivery(org,run) IS NOT NULL
    THEN RAISE EXCEPTION 'interactive caller was granted delivery details'; END IF;
  PERFORM set_config('request.jwt.claim.role','service_role',true);
  IF public.read_core_offline_play_delivery(org,run) IS DISTINCT FROM expected
    OR public.read_core_offline_play_delivery(gen_random_uuid(),run) IS NOT NULL
    THEN RAISE EXCEPTION 'receipt was not exact and tenant-local'; END IF;
  UPDATE public.workflow_steps SET output_snapshot=output_snapshot || '{"already_existed":true}';
  IF public.read_core_offline_play_delivery(org,run)->'receipts' IS DISTINCT FROM '[]'::jsonb
    THEN RAISE EXCEPTION 'a preexisting effect escaped into measurement'; END IF;
  UPDATE public.workflow_steps SET output_snapshot=output_snapshot-'already_existed';
  UPDATE public.write_invoke_idempotency SET claim_generation=2;
  IF public.read_core_offline_play_delivery(org,run)->'receipts' IS DISTINCT FROM '[]'::jsonb
    THEN RAISE EXCEPTION 'stale claim escaped into measurement'; END IF;
  UPDATE public.write_invoke_idempotency SET claim_generation=1;
  BEGIN
    UPDATE public.workflow_runs SET status='partial_success';
    PERFORM public.read_core_offline_play_delivery(org,run);
    RAISE EXCEPTION 'partial run yielded a trusted receipt';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  BEGIN
    UPDATE public.environments SET is_active=false WHERE id=env;
    INSERT INTO public.environments VALUES(gen_random_uuid(),org,'synthetic',true);
    PERFORM public.read_core_offline_play_delivery(org,run);
    RAISE EXCEPTION 'same-name replacement inherited the receipt';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  BEGIN
    UPDATE public.play_runs SET workflow_run_ids='[]'::jsonb;
    PERFORM public.read_core_offline_play_delivery(org,run);
    RAISE EXCEPTION 'an unowned run reused the reservation';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  UPDATE public.workflow_runs SET parameters=parameters-'_core_trusted_play_delivery';
  IF public.read_core_offline_play_delivery(org,run) IS NOT NULL
    THEN RAISE EXCEPTION 'old run was opted in by inference'; END IF;
END $$;
"""


@requires_pg
def test_resolves_only_the_original_approved_and_verified_receipt():
    with pg_cluster(
        SCHEMA,
        (MIGRATIONS / "20261203003051_core_governed_decision_link.sql").read_text(),
        (MIGRATIONS / "20261203005517_nexus_durable_core_handoff.sql").read_text(),
        (MIGRATIONS / "20261205003800_core_pin_exact_decision_read_to_run.sql").read_text(),
        SEED.replace("'qa'", "'synthetic'"),
        SETUP,
        (MIGRATIONS / "20261205015600_core_offline_play_receipt_delivery.sql").read_text(),
    ) as pg:
        pg.psql(ASSERTIONS)
        pg.psql("DROP FUNCTION public.read_core_offline_play_delivery(uuid,uuid);")
        assert pg.value("SELECT count(*) FROM public.core_governed_decision_links") == "1"


@requires_pg
@pytest.mark.parametrize("recovery_cut", ["none", "terminal", "before_terminal", "wrong_record", "effect_unproven", "fresh_dispatch", "checkpoint_drift", "approval_dispatch", "sla_missing", "sla_invalid", "sla_late", "sla_on_time", "sla_drift", "sla_wrong_client", "sla_unsealed"])
def test_trusted_outbox_replay_and_delayed_measurement_remain_separate(monkeypatch, recovery_cut):
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace

    import psycopg
    from psycopg.types.json import Jsonb

    from app.services import core_trusted_play_delivery as delivery
    from app.services import batch_terminal_relay, domain_events, execution_outcome, workflow_orphan_reconciler
    from app.services import sealed_read_execution
    from app.services import play_outcome_measurement as measurement
    from app.services.nexus_trusted_outcome_recorder import prepare_trusted_play_action
    from app.workflows import execution_engine_runtime as runtime
    from tests.db.test_domain_event_outbox_pg import _PsqlRpcClient
    from tests.master_qa.canonical_pg_repository import PgRepositoryClient, PgTable, Response
    from tests.services.test_core_trusted_play_delivery import ORG, RECEIPT, RUN, TEST_ENV, event, settings

    sla = recovery_cut.startswith("sla_")
    vendor = "freshservice" if sla else "hubspot"
    action = "freshservice.tickets.update_status" if sla else "hubspot.contacts.create"
    read_action = "freshservice.tickets.get" if sla else "hubspot.contacts.get"
    source_id = "42" if sla else "synthetic-contact"

    source = (MIGRATIONS / "20261203015800_nexus_trusted_outcome_consent.sql").read_text()
    current_recorder = (MIGRATIONS / "20261204103500_nexus_retained_receipt_replay_claims.sql").read_text()
    replay_state = (MIGRATIONS / "20261203015033_nexus_verified_receipt_evidence.sql").read_text()
    with pg_cluster(
        SCHEMA,
        (MIGRATIONS / "20260701170000_intelligence_outcome_events.sql").read_text(),
        (MIGRATIONS / "20261203003051_core_governed_decision_link.sql").read_text(),
        (MIGRATIONS / "20261203005517_nexus_durable_core_handoff.sql").read_text(),
        (MIGRATIONS / "20261205003800_core_pin_exact_decision_read_to_run.sql").read_text(),
        SEED.replace("'qa'", "'synthetic'").replace("crm.contacts.create", action),
        SETUP,
        replay_state.split("CREATE FUNCTION public.admit_nexus_verified_receipt_evidence(", 1)[0],
        source.split("-- Explicit, versioned opt-in", 1)[0],
        current_recorder.split("CREATE OR REPLACE FUNCTION public.admit_nexus_verified_receipt_evidence(", 1)[0],
        (MIGRATIONS / "20261205005200_core_scoped_durable_outcome_read.sql").read_text(),
        (MIGRATIONS / "20261205015600_core_offline_play_receipt_delivery.sql").read_text(),
        (MIGRATIONS / "20261118030000_write_recovery_context.sql").read_text().split("CREATE OR REPLACE FUNCTION", 1)[0],
        """CREATE TABLE public.connectors (
          id uuid PRIMARY KEY, org_id uuid NOT NULL, environment text NOT NULL, type text NOT NULL,
          status text NOT NULL, deleted_at timestamptz, updated_at timestamptz
        );""",
        (MIGRATIONS / "20261205022500_core_offline_measurement_source.sql").read_text(),
        (MIGRATIONS / "20261206204000_atomic_offline_play_delivery.sql").read_text(),
        "ALTER TABLE public.workflow_runs ADD COLUMN definition_snapshot jsonb;",
        (MIGRATIONS / "20261208052000_read_core_sealed_sla_deadline.sql").read_text(),
    ) as pg:
        connector_id = "00000000-0000-0000-0000-000000000030"
        pg.psql(f"""
          INSERT INTO public.connectors VALUES
            ('{connector_id}','{ORG}','synthetic','{vendor}','active',NULL,now()-interval '2 minutes'),
            ('00000000-0000-0000-0000-000000000031','{ORG}','production','{vendor}','active',NULL,now()-interval '2 minutes');
          UPDATE public.write_invoke_idempotency SET connector_id='{connector_id}',
            recovery_context_bound_at=dispatch_committed_at-interval '1 second';
        """)
        pg.psql("""
          UPDATE public.write_invoke_idempotency SET result='{"success":true,"data":{"id":"synthetic-contact"}}';
          UPDATE public.workflow_steps SET output_snapshot=output_snapshot ||
            '{"verification":{"resource_id":"synthetic-contact","read_action":"hubspot.contacts.get"}}';
          UPDATE public.workflow_runs SET parameters=jsonb_set(parameters,'{play}',parameters->'play' ||
            '{"key":"fixture","version":"1","objective_id":"fixture-objective"}');
        """)

        if sla:
            pg.psql("""
              UPDATE public.write_invoke_idempotency SET result='{"success":true,"data":{"id":"42"}}';
              UPDATE public.workflow_steps SET output_snapshot=output_snapshot ||
                '{"verification":{"resource_id":"42","read_action":"freshservice.tickets.get"}}';
            """)

        class LocalClient(PgRepositoryClient):
            recovering = False
            lose_play_ack = False
            lose_readback_ack = False

            def rpc(self, name, params):
                if self.recovering:
                    assert name not in {"persist_scoped_batch_graph_terminal", "persist_workflow_run_outcome"}
                if name in {"claim_domain_events", "complete_domain_event", "fail_domain_event"}:
                    return _PsqlRpcClient(self.pg).rpc(name, params)
                commands = {
                    "read_core_offline_play_delivery": (
                        "SELECT public.read_core_offline_play_delivery(%s,%s)", ("p_org", "p_run")),
                    "record_core_offline_play_delivery": (
                        "SELECT public.record_core_offline_play_delivery(%s,%s,%s,%s)",
                        ("p_org", "p_run", "p_environment_id", "p_items")),
                    "read_core_durable_outcome": (
                        "SELECT public.read_core_durable_outcome(%s,%s,%s,%s)",
                        ("p_org_id", "p_environment_id", "p_environment", "p_run_id")),
                    "read_core_offline_measurement_source": (
                        "SELECT public.read_core_offline_measurement_source(%s,%s,%s,%s,%s,%s)",
                        ("p_org","p_actioned","p_pack","p_recipe","p_read","p_record")),
                }
                terminal_rpc = {
                    "access_scoped_graph_approval_batch": ("org_id","run_id","environment_name","environment_id",
                        "batch_id","checkpoint","mode","actor_id","decisions","expected_items"),
                    "claim_stale_graph_recovery": ("owner", "stale_seconds", "lease_seconds"),
                    "assert_graph_recovery_lease": ("run_id", "token"),
                    "release_graph_recovery_lease": ("run_id", "token"),
                    "scoped_batch_graph_effect_allowed": ("org_id", "run_id", "environment_name", "environment_id",
                        "actor_id", "lease"),
                    "persist_scoped_batch_graph_checkpoint": ("org_id", "run_id", "environment_name",
                        "environment_id", "actor_id", "lease", "batch_id", "generation", "expected", "checkpoint"),
                    "claim_scoped_workflow_resume": ("org_id", "run_id", "environment_name", "environment_id",
                        "checkpoint", "commit", "recovery_token"),
                    "bind_scoped_batch_graph_write": ("org_id", "run_id", "environment_name", "environment_id",
                        "actor_id", "lease", "step_id", "key", "claim_token", "action"),
                    "read_scoped_batch_graph_write": ("org_id", "run_id", "environment_name", "environment_id",
                        "actor_id", "lease", "step_id"),
                    "persist_scoped_batch_graph_tail_readback": ("org_id", "run_id", "environment_name",
                        "environment_id", "actor_id", "lease", "checkpoint", "step_id", "step_input", "proof"),
                    "scoped_batch_graph_terminal_snapshot": ("org_id", "run_id", "environment_name",
                        "environment_id", "actor_id", "lease", "intent_id", "create"),
                    "persist_scoped_batch_graph_terminal": ("run_id", "org_id", "status", "patch", "completed_at",
                        "error_message", "approval_status", "completion_proven", "actor_id", "environment_name",
                        "environment_id", "intent_id"),
                    "scoped_batch_graph_fanout_snapshot": ("org_id", "run_id", "environment_name",
                        "environment_id", "actor_id", "intent_id"),
                    "checkpoint_scoped_batch_graph_fanout": ("run_id", "org_id", "status", "receipt", "finalize",
                        "actor_required", "environment_name", "environment_id", "intent_id", "actor_id", "fanout_digest"),
                }
                if name in terminal_rpc:
                    keys = tuple("p_" + k for k in terminal_rpc[name])
                    placeholders = ",".join("%s" for _ in keys)
                    stmt = (f"SELECT coalesce(jsonb_agg(q),'[]'::jsonb) FROM public.{name}({placeholders}) q"
                            if name == "claim_stale_graph_recovery" else f"SELECT public.{name}({placeholders})")
                    commands[name] = (stmt, keys)
                if name not in commands:
                    return super().rpc(name, params)
                query, keys = commands[name]

                def execute():
                    with psycopg.connect(host=pg.host,port=pg.port,user="postgres",dbname="postgres") as conn:
                        conn.execute("SET LOCAL ROLE service_role")
                        conn.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
                        args = tuple(Jsonb(params[key]) if isinstance(params[key], (dict, list)) else params[key]
                                     for key in keys)
                        row = conn.execute(query, args).fetchone()
                    if self.lose_readback_ack and name == "persist_scoped_batch_graph_tail_readback":
                        assert row[0] is not None
                        raise SystemExit("worker stopped after recovered readback commit")
                    if self.lose_play_ack and name == "record_core_offline_play_delivery":
                        assert row[0] is not None
                        raise SystemExit("relay stopped after Play evidence commit")
                    return Response(row[0])

                return SimpleNamespace(execute=execute)

        monkeypatch.setattr(domain_events, "_handlers", {})
        local = settings(disable_execute=False)
        assert delivery.register_trusted_play_delivery(local)
        assert delivery.register_trusted_play_delivery(local)
        handler, = domain_events.handlers_for(domain_events.EVENT_EXECUTION_OUTCOME_FINALIZED)
        # Two fully linked writes; sabotage only the second staged recipe.
        # The canonical first insert must be rolled back in the same transaction.
        extra_receipt = "00000000-0000-0000-0000-000000000018"
        extra_step = "00000000-0000-0000-0000-000000000017"
        pg.psql(f"""
          INSERT INTO workflow_steps(id,org_id,run_id,step_id,step_type,status,output_snapshot,step_index)
            SELECT '{extra_step}',org_id,run_id,'write-2',step_type,status,
                   jsonb_set(output_snapshot,'{{verification,resource_id}}','"another-contact"'),1
              FROM workflow_steps;
          INSERT INTO write_invoke_idempotency (id,org_id,authority_run_id,idempotency_key,invoke_action,
             claim_generation,dispatch_claim_generation,dispatch_committed_at,status,result,connector_id,recovery_context_bound_at)
            SELECT '{extra_receipt}',org_id,authority_run_id,'key-2',invoke_action,claim_generation,
              dispatch_claim_generation,dispatch_committed_at,status,jsonb_set(result,'{{data,id}}','"another-contact"'),
              connector_id,recovery_context_bound_at FROM write_invoke_idempotency;
          INSERT INTO core_governed_decision_links (org_id,environment_id,environment,run_id,step_row_id,
            workflow_id,workflow_version_id,run_hash,step_key,write_key,action_key,decision_id,consumer,policy_version,
            segment_key,selected_key,receipt_id,dispatched_generation)
            SELECT org_id,environment_id,environment,run_id,'{extra_step}',workflow_id,workflow_version_id,
              run_hash,'write-2','key-2',action_key,gen_random_uuid(),consumer,policy_version,segment_key,selected_key,
              '{extra_receipt}',dispatched_generation FROM core_governed_decision_links;
          UPDATE workflow_runs SET parameters=jsonb_set(parameters,'{{outcome_rollup}}',
            '{{"status":"completed","consequential":2,"verified":2}}');
        """)
        worker = LocalClient(pg)
        first = prepare_trusted_play_action(worker, org_id=ORG, receipt_id=RECEIPT)
        second = prepare_trusted_play_action(worker, org_id=ORG, receipt_id=extra_receipt)
        assert first and second

        def publish(items):
            return worker.rpc("record_core_offline_play_delivery", {
                "p_org": ORG, "p_run": RUN, "p_environment_id": TEST_ENV, "p_items": items,
            }).execute().data

        assert publish([first]) is None
        assert pg.value("SELECT count(*) FROM public.intelligence_outcome_events") == "0"
        bad = {**second, "action": "different.action"}
        with pytest.raises(psycopg.errors.CheckViolation):
            publish([first, bad])
        assert pg.value("SELECT count(*) FROM public.intelligence_outcome_events") == "0"
        assert pg.value("SELECT count(*) FROM public.nexus_trusted_action_receipt_claims") == "0"

        with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres") as cx:
            cx.execute("SET LOCAL request.jwt.claim.role='service_role'")
            query = "SELECT public.record_core_offline_play_delivery(%s,%s,%s,%s)"
            result = cx.execute(query, (ORG, RUN, TEST_ENV, Jsonb([second, first]))).fetchone()[0]
            assert set(result) == {RECEIPT, extra_receipt} and len(set(result.values())) == 2
            assert cx.execute(query, (ORG, RUN, TEST_ENV, Jsonb([first, second]))).fetchone()[0] == result
            assert cx.execute("SELECT count(*) FROM intelligence_outcome_events").fetchone()[0] == 2
            cx.rollback()  # Preserve the original one-receipt measurement fixture.

        pg.psql(f"""DELETE FROM core_governed_decision_links WHERE receipt_id='{extra_receipt}';
          DELETE FROM workflow_steps WHERE id='{extra_step}';
          DELETE FROM write_invoke_idempotency WHERE id='{extra_receipt}';""")
        # A damaged manifest cannot silently deliver the valid subset.
        assert publish([first]) is None
        pg.psql("""UPDATE workflow_runs SET parameters=jsonb_set(parameters,'{outcome_rollup}',
                   '{"status":"completed","consequential":1,"verified":1}');""")
        assert pg.value("SELECT has_function_privilege('authenticated',"
                        "'public.record_core_offline_play_delivery(uuid,uuid,uuid,jsonb)','EXECUTE')::text") == "false"
        if recovery_cut != "none" and not sla:
            before_terminal = recovery_cut in {"before_terminal", "wrong_record", "effect_unproven", "fresh_dispatch", "checkpoint_drift", "approval_dispatch"}
            actor = "00000000-0000-0000-0000-000000000041"
            batch = "00000000-0000-0000-0000-000000000042"
            pg.psql(f"""
              -- Match the hosted service role, as in the canonical outbox fixture.
              ALTER ROLE service_role BYPASSRLS;
              ALTER TABLE workflow_runs ADD COLUMN completed_at timestamptz, ADD COLUMN created_at timestamptz DEFAULT now(),
                  ADD COLUMN error_message text, ADD COLUMN triggered_by uuid;
              ALTER TABLE workflow_steps ALTER COLUMN id SET DEFAULT gen_random_uuid();
              ALTER TABLE workflow_steps ADD COLUMN step_name text, ADD COLUMN logs text, ADD COLUMN is_retryable boolean,
                  ADD COLUMN started_at timestamptz, ADD COLUMN completed_at timestamptz,
                  ADD COLUMN input_snapshot jsonb, ADD COLUMN error_code text, ADD COLUMN error_message text;
              ALTER TABLE write_invoke_idempotency ADD COLUMN IF NOT EXISTS original_args jsonb,
                   ADD COLUMN IF NOT EXISTS claim_token uuid, ADD COLUMN IF NOT EXISTS lease_expires_at timestamptz;
              GRANT INSERT ON workflow_steps TO service_role;
              CREATE TABLE public.agent_execution_interrupts(
                target_type text,target_id uuid,org_id uuid,signal text,status text,acknowledged_at timestamptz,metadata jsonb,created_at timestamptz DEFAULT now());
              GRANT UPDATE, SELECT ON agent_execution_interrupts TO service_role;
              GRANT SELECT, UPDATE ON workflow_runs, workflow_steps, environments, write_invoke_idempotency TO service_role;
              UPDATE workflow_runs SET status='running',triggered_by='{actor}',parameters=parameters ||
                '{{"_workflow_batch_continuation":{{"version":1,"phase":"dispatch_started","batch_id":"{batch}",
                "environment_id":"{TEST_ENV}","actor_id":"{actor}"}}}}'::jsonb;
              UPDATE workflow_steps SET output_snapshot=output_snapshot ||
                '{{"success":true,"invoke_action":"hubspot.contacts.create","data":{{"id":"synthetic-contact"}},
                "verification":{{"verified":true,"method":"entity_get+field_assert",
                "resource_id":"synthetic-contact","read_action":"hubspot.contacts.get"}}}}'::jsonb;
              CREATE TABLE local_fanout_sink(channel text PRIMARY KEY);
            """)
            for migration in (
                "20261012024141_domain_event_outbox.sql", "20261013020000_domain_event_claim_handled_types.sql",
                "20261107235500_p27_graph_recovery_leases.sql", "20261116160849_atomic_workflow_run_parameters.sql",
                "20261116161807_atomic_outcome_and_monotonic_receipts.sql",
                "20261206202400_claim_scoped_workflow_resume.sql",
                "20261206203000_scope_batch_graph_orphan_recovery.sql",
                "20261206203100_scope_batch_graph_effect_and_readback.sql",
                "20261206203200_link_batch_graph_dispatch_to_write_ledger.sql",
                "20261206203300_scoped_batch_terminal_handoff.sql",
                "20261206203500_scope_batch_terminal_tail_receipt.sql",
                "20261206203600_scope_batch_terminal_tail_readback.sql",
                "20261206203700_scope_batch_terminal_fanout_recovery.sql",
            ):
                pg.psql((MIGRATIONS / migration).read_text())
            old_worker = LocalClient(pg)
            if before_terminal:
                root_node = {"id": "root", "node_type": "source"}
                write_node = {"id": "write-1", "node_type": "connector", "config": {"action": "hubspot.contacts.create"}}
                definition = {"nodes": [root_node, write_node],
                              "edges": [{"from_node_id": "root", "to_node_id": "write-1"}]}
                graph, batches = runtime._graph_from_run({"definition_snapshot": definition})
                step = "00000000-0000-0000-0000-000000000007"
                checkpoint = {
                    "paused_at_node": "write-1", "pause_reason": "executor_in_flight", "batch_index": len(batches)-1,
                    "step_index": 0, "node_outputs": {"root": {"passthrough": True}}, "skipped_nodes": [],
                    "nodes": list(graph.nodes_by_id.values()), "edges": runtime._graph.graph_edge_dicts(graph),
                    "terminal_tail": {"version": 1, "node_id": "write-1", "step_id": step, "step_index": 0},
                }
                if recovery_cut == "approval_dispatch":
                    from app.routers import workflows
                    from fastapi import HTTPException
                    from uuid import UUID

                    pg.psql(f"""
                      CREATE SCHEMA IF NOT EXISTS auth;
                      CREATE TABLE IF NOT EXISTS public.organizations(id uuid PRIMARY KEY);
                      INSERT INTO public.organizations VALUES ('{ORG}') ON CONFLICT DO NOTHING;
                      CREATE TABLE IF NOT EXISTS auth.users(id uuid PRIMARY KEY);
                      INSERT INTO auth.users VALUES ('{actor}') ON CONFLICT DO NOTHING;
                      CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS $$ SELECT NULL::uuid $$;
                      CREATE TABLE IF NOT EXISTS public.organization_members(org_id uuid, user_id uuid);
                      CREATE OR REPLACE FUNCTION public.set_updated_at() RETURNS trigger LANGUAGE plpgsql AS
                         $$ BEGIN NEW.updated_at=clock_timestamp(); RETURN NEW; END $$;
                    """)
                    for name in ("20260709140000_approval_batches.sql", "20261206202800_scope_graph_approval_batch_decisions.sql",
                                 "20261206202900_relay_pending_graph_batch_continuation.sql"):
                        ddl = pg.psql((MIGRATIONS/name).read_text(), check=False)
                        assert ddl.returncode == 0, (name, ddl.stderr)
                    pg.psql("GRANT SELECT, INSERT, UPDATE ON approval_batches, approval_batch_items TO service_role")
                    root_node = {"id": "root", "node_type": "approval"}
                    definition["nodes"][0] = root_node
                    graph, batches = runtime._graph_from_run({"definition_snapshot": definition})
                    reviewed = {"paused_at_node":"root", "approval_context":{"batch_id":batch},
                                "nodes":definition["nodes"], "edges":definition["edges"],
                                "node_outputs":{}, "step_index":0, "batch_index":0}
                if recovery_cut in {"fresh_dispatch", "checkpoint_drift", "approval_dispatch"}:
                    from app.workflows.batch_graph_effect_scope import batch_begin_checkpoint, effect_scope_params
                    from app.services.tool_service import tool_context_from_step

                    writes = []
                    claim = "00000000-0000-0000-0000-000000000043"
                    begin_cursor = batch_begin_checkpoint(batch, {"paused_at_node": "root"})
                    context = runtime._GraphRunContext(
                        settings=local, org_id=ORG, user_id=actor, run_id=RUN, graph=graph,
                        edge_dicts=runtime._graph.graph_edge_dicts(graph), parameters={}, client=old_worker,
                        environment_name="synthetic", node_outputs={}, skipped_nodes=[], batch_environment_id=TEST_ENV,
                        batch_id=batch, batch_checkpoint_predecessor=begin_cursor,
                    )
                    with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres") as db:
                        db.execute("DELETE FROM core_governed_decision_links")
                        db.execute("DELETE FROM workflow_steps")
                        db.execute("DELETE FROM write_invoke_idempotency")
                        db.execute("""UPDATE workflow_runs SET definition_snapshot=%s,
                                   parameters=parameters||%s""", (Jsonb(definition), Jsonb({"_graph_execution": begin_cursor})))
                        if recovery_cut == "approval_dispatch":
                            db.execute("""UPDATE workflow_runs SET status='awaiting_approval',
                                          parameters=(parameters-'_workflow_batch_continuation') || %s""",
                                       (Jsonb({"_graph_execution":reviewed}),))
                            db.execute("INSERT INTO approval_batches(id,org_id,run_id,node_id) VALUES (%s,%s,%s,'root')",
                                       (batch,ORG,RUN))
                            db.execute("INSERT INTO approval_batch_items(batch_id,org_id,item_key,label) VALUES (%s,%s,'write','CRM contact')",
                                       (batch,ORG))
                    assert pg.value("SELECT count(*) FROM workflow_steps") == "0"
                    if recovery_cut == "approval_dispatch":
                        assert pg.value("SELECT parameters->>'_workflow_batch_continuation' FROM workflow_runs") == ""
                    else:
                        assert pg.value("SELECT parameters#>>'{_graph_execution,pause_reason}' FROM workflow_runs") == "batch_begin_unconfirmed"

                    def dispatch(step_ctx):
                        tool_ctx = tool_context_from_step(step_ctx)
                        step_id = tool_ctx.graph_step_uuid
                        assert step_id and step_id != step and tool_ctx.batch_environment_id == TEST_ENV
                        with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres") as db:
                            saved = db.execute("SELECT parameters->'_graph_execution' FROM workflow_runs").fetchone()[0]
                            assert saved["terminal_tail"] == {"version": 1, "node_id": "write-1", "step_id": step_id, "step_index": step_ctx.step_index}
                            assert saved["pause_reason"] == "executor_in_flight"
                            assert db.execute("SELECT status FROM workflow_steps WHERE id=%s", (step_id,)).fetchone()[0] == "running"
                            db.execute("""INSERT INTO write_invoke_idempotency(id,org_id,authority_run_id,idempotency_key,
                                invoke_action,claim_generation,dispatch_claim_generation,dispatch_committed_at,status,
                                connector_id,recovery_context_bound_at,original_args,claim_token,lease_expires_at)
                                VALUES (%s,%s,%s,'key','hubspot.contacts.create',1,1,now(),'in_progress',%s,now(),
                                  '{"properties":{"email":"fixture@example.invalid"}}',%s,now()+interval '5 minutes')""",
                                       (RECEIPT, ORG, RUN, connector_id, claim))
                        if recovery_cut == "checkpoint_drift":
                            with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres") as db:
                                db.execute("""UPDATE workflow_runs SET parameters=jsonb_set(parameters,
                                    '{_graph_execution,terminal_tail,step_index}','999'::jsonb)""")
                        bound = old_worker.rpc("bind_scoped_batch_graph_write", {
                            **effect_scope_params(context), "p_step_id": step_id, "p_key": "key", "p_claim_token": claim,
                            "p_action": "hubspot.contacts.create",
                        }).execute().data
                        if recovery_cut == "checkpoint_drift":
                            assert bound is False
                            raise SystemExit("dispatch refused at the scoped provider boundary")
                        assert bound is True
                        with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres") as db:
                            writes.append(step_id)
                            db.execute("""UPDATE write_invoke_idempotency SET status='completed',
                                result='{"success":true,"action":"hubspot.contacts.create",
                                 "data":{"id":"synthetic-contact","outcome_effect":"created"}}'""")
                            db.execute("""INSERT INTO core_governed_decision_links
                              (org_id,environment_id,environment,run_id,step_row_id,workflow_id,workflow_version_id,run_hash,
                               step_key,write_key,action_key,decision_id,consumer,policy_version,segment_key,selected_key,
                               receipt_id,dispatched_generation)
                              SELECT org_id,environment_id,environment,id,%s,workflow_id,workflow_version_id,run_hash,
                               'write-1','key','hubspot.contacts.create',gen_random_uuid(),'model-selector','v1','sales',
                               'llm:fast',%s,1 FROM workflow_runs""", (step_id, RECEIPT))
                            db.execute("UPDATE workflow_steps SET started_at=now()-interval '2 hours' WHERE id=%s", (step_id,))
                        raise SystemExit("fresh dispatch stopped after provider commit")
                    monkeypatch.setattr(runtime, "get_handler", lambda _: SimpleNamespace(supports_execute=True, execute=dispatch))
                    if recovery_cut == "checkpoint_drift":
                        with pytest.raises(SystemExit, match="dispatch refused"):
                            runtime._run_graph_batches(context, batches)
                        assert writes == []
                        assert pg.value("SELECT input_snapshot->>'_batch_write_key' FROM workflow_steps") == ""
                        assert pg.value("SELECT count(*) FROM domain_event_outbox WHERE event_type<>'workflow.graph_batch_continuation_pending'") == "0"
                        return
                    with pytest.raises(SystemExit, match="fresh dispatch"):
                        if recovery_cut == "approval_dispatch":
                            monkeypatch.setattr(workflows, "get_supabase_client", lambda _: old_worker)
                            monkeypatch.setattr(workflows, "_require_graph_approval_admin",
                                                lambda _, org, who, __: (org, who) == (ORG, actor) or pytest.fail("bad actor"))
                            user = {"user_id":actor}
                            wrong = workflows.ApprovalBatchDecideRequest(batchId="00000000-0000-0000-0000-000000000049",
                                 decisions=[{"itemKey":"write","decision":"approved"}])
                            with pytest.raises(HTTPException) as stopped:
                                workflows.decide_run_approval_batch(UUID(RUN),wrong,user,ORG,"synthetic",local)
                            assert stopped.value.status_code == 409 and not writes
                            assert pg.value("SELECT status FROM approval_batch_items") == "pending"
                            approved = workflows.ApprovalBatchDecideRequest(batchId=batch,
                                 decisions=[{"itemKey":"write","decision":"approved"}])
                            workflows.decide_run_approval_batch(UUID(RUN),approved,user,ORG,"synthetic",local)
                        else:
                            runtime._run_graph_batches(context, batches)
                    assert len(writes) == 1
                else:
                    with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres") as db:
                        db.execute("UPDATE workflow_runs SET definition_snapshot=%s, parameters=parameters||%s",
                                   (Jsonb(definition), Jsonb({"_graph_execution": checkpoint})))
                        db.execute("""UPDATE workflow_steps SET status='running', output_snapshot=NULL,
                                   started_at=now()-interval '2 hours',
                                   input_snapshot='{"_batch_write_key":"key","config":{"action":"hubspot.contacts.create"}}'""")
                        db.execute("""UPDATE write_invoke_idempotency SET original_args='{"properties":{"email":"fixture@example.invalid"}}',
                          result=result || '{"action":"hubspot.contacts.create",
                          "data":{"id":"synthetic-contact","outcome_effect":"created"}}'""")
                if recovery_cut == "effect_unproven":
                    pg.psql("UPDATE write_invoke_idempotency SET result=result #- '{data,outcome_effect}'")
                assert pg.value("SELECT count(*) FROM domain_event_outbox WHERE event_type<>'workflow.graph_batch_continuation_pending'") == "0"
                if recovery_cut == "approval_dispatch":
                    from app.services import batch_continuation_relay

                    assert pg.value("SELECT parameters#>>'{_workflow_batch_continuation,phase}' FROM workflow_runs") == "dispatch_started"
                    with monkeypatch.context() as replay_patch:
                        replay_patch.setattr(runtime, "_run_graph_batches",
                                              lambda *_a, **_k: pytest.fail("redelivered approval ran the graph"))
                        batch_continuation_relay.register_batch_continuation_handler()
                        assert domain_events.DomainEventRelay(LocalClient(pg),worker_id="fixture-approval-replay").run_once().delivered == 1
                    assert pg.value("SELECT count(*) FROM domain_event_outbox WHERE status='delivered' "
                                    "AND event_type='workflow.graph_batch_continuation_pending'") == "1"
                reads = []
                def exact_read(ctx, action, params):
                    assert action == "hubspot.contacts.get" and ctx.environment_name == "synthetic"
                    assert ctx.org_id == ORG and ctx.connector_id == connector_id
                    assert params["connector_id"] == connector_id and "synthetic-contact" in params.values()
                    reads.append(action)
                    return SimpleNamespace(success=True, data={
                        "id": "wrong-id" if recovery_cut == "wrong_record" else "synthetic-contact",
                        "properties": {"email": "fixture@example.invalid"},
                    })
                monkeypatch.setattr(sealed_read_execution, "invoke_compiled_read", exact_read)
                monkeypatch.setattr(workflow_orphan_reconciler, "get_supabase_client", lambda _: old_worker)
                from app.routers import workflows
                from app.services import tool_service
                # This test starts a worker/relay without starting the server
                # lifecycle, so register only the inert fixture read route.
                monkeypatch.setattr(tool_service, "list_registered_actions", lambda: ["hubspot.contacts.get"])
                checked = []
                monkeypatch.setattr(workflows, "_require_graph_approval_admin",
                                    lambda _, org, who, _settings: checked.append((org, who)))
                monkeypatch.setattr(runtime, "_run_graph_batches", lambda *_a, **_k: pytest.fail("replayed write"))
                recover_step = runtime._reconcile_step
                read_decisions = []
                def trace_step(*args, **kwargs):
                    result = recover_step(*args, **kwargs)
                    read_decisions.append(result.detail)
                    return result
                monkeypatch.setattr(runtime, "_reconcile_step", trace_step)
                old_worker.lose_readback_ack = True
                if recovery_cut == "wrong_record":
                    assert workflow_orphan_reconciler.recover_one_stale_graph_run(local)["state"] == "blocked"
                    assert pg.value("SELECT status FROM workflow_runs") == "paused"
                    assert pg.value("SELECT count(*) FROM domain_event_outbox WHERE event_type<>'workflow.graph_batch_continuation_pending'") == "0"
                    assert pg.value("SELECT count(*) FROM nexus_trusted_play_outcome_links") == "0"
                    assert len(reads) >= 1 and checked == [(ORG, actor)]
                    return
                resume = runtime.resume_paused_workflow_graph
                failures = []
                def traced_resume(*args, **kwargs):
                    try:
                        return resume(*args, **kwargs)
                    except Exception as exc:
                        failures.append(exc)
                        raise
                monkeypatch.setattr(runtime, "resume_paused_workflow_graph", traced_resume)
                try:
                    result = workflow_orphan_reconciler.recover_one_stale_graph_run(local)
                except SystemExit as exc:
                    assert "after recovered readback" in str(exc)
                else:
                    pytest.fail(f"No cut: {result}, {failures}, {reads}, {read_decisions}")
                assert reads == ["hubspot.contacts.get"] and checked == [(ORG, actor)]
                assert pg.value("SELECT status FROM workflow_runs") == "running"
                assert pg.value("SELECT output_snapshot->>'outcome_effect' FROM workflow_steps") == (
                    "unknown" if recovery_cut == "effect_unproven" else "created"
                )
                intent_id = pg.value("SELECT parameters#>>'{_workflow_batch_terminal_intent,id}' FROM workflow_runs")
                intent = batch_terminal_relay.read_batch_terminal_snapshot(LocalClient(pg), {
                    "p_org_id": ORG, "p_run_id": RUN, "p_environment_name": "synthetic",
                    "p_environment_id": TEST_ENV, "p_actor_id": actor, "p_lease": None,
                }, intent_id=intent_id)
            else:
                intent = batch_terminal_relay.read_batch_terminal_snapshot(old_worker, {
                    "p_org_id": ORG, "p_run_id": RUN, "p_environment_name": "synthetic",
                    "p_environment_id": TEST_ENV, "p_actor_id": actor, "p_lease": None,
                }, create=True)
            assert intent and pg.value("SELECT count(*) FROM domain_event_outbox WHERE event_type<>'workflow.graph_batch_continuation_pending'") == "1"
            dispatched = []
            stopping = True

            def channel(e, terminal, name):
                assert e.actor_id == actor
                if recovery_cut != "effect_unproven":
                    assert terminal == "completed"
                if stopping and name == "notification":
                    raise SystemExit("worker stopped after terminal commit and audit")
                dispatched.append(name)
                with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres") as db:
                    db.execute("INSERT INTO local_fanout_sink VALUES (%s)", (name,))
                return name

            monkeypatch.setattr(execution_outcome, "_write_audit", lambda _, e, st: channel(e, st, "audit"))
            monkeypatch.setattr(execution_outcome, "_emit_notification", lambda _, e, st: channel(e, st, "notification"))
            monkeypatch.setattr(execution_outcome, "_record_learning", lambda _, e, st, ts: channel(e, st, "observation"))
            monkeypatch.setattr(runtime, "_run_graph_batches", lambda *_a, **_k: pytest.fail("ran provider graph again"))
            if recovery_cut == "effect_unproven":
                stopping = False
                status, *_ = runtime._finalize_run(
                    SimpleNamespace(client=old_worker, settings=local, org_id=ORG, user_id=actor, run_id=RUN,
                                    batch_environment_id=TEST_ENV, environment_name="synthetic", parameters={}),
                    final_status="completed", errors=[], run_error_message=None, rate_limited=False,
                    batch_snapshot=intent,
                )
                batch_terminal_relay.register_batch_terminal_handler()
                final_probe = domain_events.DomainEventRelay(LocalClient(pg), worker_id="fixture-unproven").run_once()
                assert pg.value("SELECT count(*) FROM nexus_trusted_play_outcome_links") == "0"
                assert pg.value("SELECT count(*) FROM nexus_pending_verified_receipt_evidence") == "0"
                assert status != "completed", (status, final_probe)
                return
            with pytest.raises(SystemExit, match="after terminal"):
                runtime._finalize_run(
                    SimpleNamespace(client=old_worker, settings=local, org_id=ORG, user_id=actor, run_id=RUN,
                                    batch_environment_id=TEST_ENV, environment_name="synthetic", parameters={}
                    ), final_status="completed", errors=[], run_error_message=None, rate_limited=False,
                    batch_snapshot=intent,
                )
            assert dispatched == ["audit"]
            first_stamp = pg.value("SELECT completed_at::text FROM workflow_runs")
            assert pg.value("SELECT count(*) FROM domain_event_outbox WHERE event_type<>'workflow.graph_batch_continuation_pending'") == "2"
            assert pg.value("SELECT count(*) FROM nexus_trusted_play_outcome_links") == "0"
            stopping = False
            batch_terminal_relay.register_batch_terminal_handler()
            worker = LocalClient(pg)
            worker.recovering = True
            worker.lose_play_ack = True
            with pytest.raises(SystemExit, match="after Play"):
                domain_events.DomainEventRelay(worker, worker_id="fixture-restart-1").run_once()
            assert dispatched == ["audit", "notification", "observation"]
            first_actioned = pg.value("SELECT actioned_id FROM nexus_trusted_play_outcome_links")
            assert first_actioned
            pg.psql("UPDATE domain_event_outbox SET lease_expires_at=now()-interval '1 second' WHERE status='processing';")
            final_worker = LocalClient(pg)
            final_worker.recovering = True
            assert domain_events.DomainEventRelay(final_worker, worker_id="fixture-restart-2").run_once().delivered == 1
            assert pg.value("SELECT count(*) FROM domain_event_outbox WHERE status='delivered' "
                            "AND event_type<>'workflow.graph_batch_continuation_pending'") == "2"
            assert pg.value("SELECT actioned_id FROM nexus_trusted_play_outcome_links") == first_actioned
            assert pg.value("SELECT completed_at::text FROM workflow_runs") == first_stamp
            assert pg.value("SELECT parameters#>>'{outcome_fanout,complete}' FROM workflow_runs") == "true"
        else:
            handler.fn(LocalClient(pg), event())
        action_id = pg.value("SELECT actioned_id FROM public.nexus_trusted_play_outcome_links")
        assert action_id
        # Replay with a fresh service client after the simulated missing ack.
        handler.fn(LocalClient(pg), event())
        assert pg.value("SELECT actioned_id FROM public.nexus_trusted_play_outcome_links") == action_id
        assert pg.value("SELECT count(*) FROM public.intelligence_outcome_events WHERE measurement_status='actioned'") == "1"
        assert pg.value("SELECT count(*) FROM public.intelligence_outcome_events WHERE core_measurement_attested") == "0"
        assert pg.value("SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence") == "0"
        assert pg.value(f"SELECT count(*) FROM public.workflow_runs WHERE org_id='{ORG}' AND id='{RUN}'") == "1"

        # The receipt and source remain real local database rows. Rebase only
        # the disposable recipe age to exercise both sides of its 24-hour gate
        # without setting the attested database measurement time in the future.
        pg.psql(f"""
            SET request.jwt.claim.role='service_role';
            UPDATE public.intelligence_outcome_events SET created_at=now()-interval '25 hours'
              WHERE id='{action_id}';
        """)
        reads = []

        changed = False
        wrong_record = False

        def transport(scope, args):
            assert (scope.org_id, scope.environment_id, scope.run_id, scope.receipt_id) == (ORG, TEST_ENV, RUN, RECEIPT)
            assert scope.connector_id == connector_id and scope.read_action == read_action
            assert scope.record_id == source_id and args["ticket_id" if sla else "contact_id"] == scope.record_id
            reads.append(scope.record_id)
            if changed:
                pg.psql(f"UPDATE public.connectors SET status='revoked' WHERE id='{connector_id}'")
            if sla:
                assert args["include"] == "stats"
                base_instant = datetime.fromisoformat(actioned["created_at"]).replace(microsecond=0)
                due = base_instant + timedelta(minutes=30)
                alternate = due.astimezone(timezone(timedelta(hours=-8))).isoformat(timespec="seconds")
                observed_due = alternate[:-6] + ".123456789" + alternate[-6:]
                if recovery_cut == "sla_drift":
                    observed_due = observed_due.replace(".123456789", ".123456790")
                ticket = {"id": 42, "status": 4, "due_by": observed_due, "workspace_id": 7,
                          "client_id": 10 if recovery_cut == "sla_wrong_client" else 9,
                          "created_at": (base_instant - timedelta(hours=1)).isoformat()}
                if recovery_cut != "sla_missing":
                    resolved = due.isoformat(timespec="seconds")[:-6] + (
                        ".123456790Z" if recovery_cut == "sla_late" else ".123456789Z")
                    ticket["stats"] = {"resolved_at": "not-a-timestamp" if recovery_cut == "sla_invalid" else resolved}
                return {"id": source_id, "data": {"ticket": ticket}}
            return {"id": "wrong-record" if wrong_record else scope.record_id,
                    "data": {"evidence": {"lifecyclestage": "salesqualifiedlead"}}}

        query = "SELECT public.read_core_durable_outcome(%s,%s,'synthetic',%s)"
        connect = dict(host=pg.host, port=pg.port, user="postgres", dbname="postgres")
        with psycopg.connect(**connect, autocommit=True) as conn:
            conn.execute("SET request.jwt.claim.role = 'service_role'")
            assert not conn.execute(
                "SELECT has_function_privilege('authenticated',"
                "'public.read_core_offline_measurement_source(uuid,uuid,text,text,text,text)','EXECUTE')"
            ).fetchone()[0]

            class BoundClient(LocalClient):
                def table(self, name):
                    return PgTable(self.pg, name, connection=conn)

            worker = BoundClient(pg)
            actioned, = worker.table("intelligence_outcome_events").select("*").eq("id", action_id).execute().data
            # The native fixture supplies its persisted single row; the
            # existing scheduled measurement entry point owns due/retry logic.
            def scan(db, *, org_id, **_):
                assert org_id == ORG
                return db.table("intelligence_outcome_events").select("*").eq("id", action_id).execute().data

            monkeypatch.setattr(measurement, "_actioned_rows", scan)

            def run(clock):
                return measurement.measure_pending_play_results(
                    worker, settings=local, org_id=ORG, now=clock, scoped_fixture_transport=transport,
                )

            if sla:
                due = datetime.fromisoformat(actioned["created_at"]).replace(microsecond=0) + timedelta(minutes=30)
                revision = conn.execute("SELECT updated_at FROM public.connectors WHERE id=%s",
                                        (connector_id,)).fetchone()[0].isoformat()
                seal = {"action": action, "connectorRevision": revision,
                        "providerWorkspaceId": 7, "providerClientId": 9,
                        "arguments": {"connector_id": connector_id, "ticket_id": 42, "status": 4},
                        "scope": {"org_id": ORG, "environment_id": TEST_ENV,
                                  "environment_name": "synthetic", "objective_id": "fixture-objective"}}
                if recovery_cut != "sla_unsealed":
                    seal["dueBy"] = due.isoformat(timespec="seconds")[:-6] + ".123456789Z"
                conn.execute("UPDATE public.workflow_runs SET definition_snapshot=%s WHERE id=%s",
                             (Jsonb({"_core_objective_binding": seal}), RUN))
                early = datetime.fromisoformat(actioned["created_at"]) + timedelta(minutes=59)
                assert run(early)["pending"] > 0 and not reads
                assert conn.execute(query, (ORG, TEST_ENV, RUN)).fetchone()[0] == []
                result = run(datetime.now(timezone.utc))
                if recovery_cut == "sla_unsealed":
                    assert result["errors"] == 1 and not reads
                    assert conn.execute(query, (ORG, TEST_ENV, RUN)).fetchone()[0] == []
                    return
                assert result["errors"] == 0, result["exceptions"]
                effects = conn.execute(query, (ORG, TEST_ENV, RUN)).fetchone()[0]
                rescue_ids = {str(row[0]) for row in conn.execute(
                    """SELECT id FROM public.intelligence_outcome_events
                       WHERE metadata->>'metric_key'='tickets_rescued'"""
                )}
                rescue = [e for e in effects if e["outcomeId"] in rescue_ids]
                if recovery_cut in {"sla_missing", "sla_invalid", "sla_drift", "sla_wrong_client"}:
                    assert rescue == [] and result["pending"] > 0
                else:
                    assert len(rescue) == 1
                    assert rescue[0]["receiptId"] == RECEIPT
                    assert rescue[0]["result"] == ("success" if recovery_cut == "sla_on_time" else "failure")
                assert reads == [source_id]
                run(datetime.now(timezone.utc))
                assert conn.execute(query, (ORG, TEST_ENV, RUN)).fetchone()[0] == effects
                assert pg.value("SELECT count(*) FROM public.nexus_trusted_play_outcome_links") == "1"
                if rescue:
                    if recovery_cut == "sla_on_time":
                        assert conn.execute("""SELECT metadata->'delta_value'
                            FROM public.intelligence_outcome_events WHERE id=%s""",
                            (rescue[0]["outcomeId"],)).fetchone()[0] == 1
                    with conn.transaction():
                        conn.execute("""UPDATE public.workflow_runs SET parameters =
                            jsonb_set(parameters, '{play,objective_id}', '"different-objective"') WHERE id=%s""",
                            (RUN,))
                        assert conn.execute(query, (ORG, TEST_ENV, RUN)).fetchone()[0] == []
                        conn.execute("""UPDATE public.workflow_runs SET parameters =
                            jsonb_set(parameters, '{play,objective_id}', '"fixture-objective"') WHERE id=%s""",
                            (RUN,))
                    assert conn.execute(query, (ORG, TEST_ENV, RUN)).fetchone()[0] == effects
                return

            early_clock = datetime.fromisoformat(actioned["created_at"]) + timedelta(hours=23)
            early = run(early_clock)
            assert early["pending"] == 2 and not reads
            assert conn.execute(query, (ORG, TEST_ENV, RUN)).fetchone()[0] == []

            pg.psql(f"UPDATE public.environments SET is_active=false WHERE id='{TEST_ENV}';"
                    f"INSERT INTO public.environments VALUES(gen_random_uuid(),'{ORG}','synthetic',true);")
            assert run(datetime.now(timezone.utc))["errors"] == 1 and not reads
            pg.psql(f"DELETE FROM public.environments WHERE org_id='{ORG}' AND id<>'{TEST_ENV}' AND name='synthetic';"
                    f"UPDATE public.environments SET is_active=true WHERE id='{TEST_ENV}';")
            pg.psql(f"UPDATE public.workflow_runs SET approval_status='revoked' WHERE id='{RUN}'")
            assert run(datetime.now(timezone.utc))["errors"] == 1 and not reads
            pg.psql(f"UPDATE public.workflow_runs SET approval_status='approved' WHERE id='{RUN}'")
            pg.psql(f"UPDATE public.connectors SET environment='production' WHERE id='{connector_id}'")
            assert run(datetime.now(timezone.utc))["errors"] == 1 and not reads
            pg.psql(f"UPDATE public.connectors SET environment='synthetic', updated_at=now() WHERE id='{connector_id}'")
            assert run(datetime.now(timezone.utc))["errors"] == 1 and not reads
            pg.psql(f"UPDATE public.connectors SET updated_at=now()-interval '2 minutes' WHERE id='{connector_id}'")

            wrong_record = True
            assert run(datetime.now(timezone.utc))["errors"] == 1 and len(reads) == 1
            wrong_record = False
            changed = True
            assert run(datetime.now(timezone.utc))["errors"] == 1 and len(reads) == 2
            assert conn.execute(query, (ORG, TEST_ENV, RUN)).fetchone()[0] == []
            changed = False
            pg.psql(f"UPDATE public.connectors SET status='active' WHERE id='{connector_id}'")
            measured = run(datetime.now(timezone.utc))
            assert measured["verified"] == 2 and measured["errors"] == 0, measured["exceptions"]
            assert reads == ["synthetic-contact"] * 3
            assert run(datetime.now(timezone.utc))["verified"] == 0 and len(reads) == 3
        # Reopen via another service connection: the same authoritative evidence
        # is available without replaying the provider mutation or measuring early.
        with psycopg.connect(**connect) as conn:
            conn.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            effects = conn.execute(query, (ORG, TEST_ENV, RUN)).fetchone()[0]
            assert len(effects) == 2 and {e["receiptId"] for e in effects} == {RECEIPT}
            assert {e["result"] for e in effects} == {"success"}
            assert conn.execute(query, (ORG, TEST_ENV, RUN)).fetchone()[0] == effects
            assert conn.execute("SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence").fetchone()[0] == 0

        if recovery_cut == "none":
            # Test admission with real measured rows but deliberately synthetic
            # provenance on the seeded receipt. This is not Goal execution proof.
            old_admission = (MIGRATIONS / "20261204104000_nexus_preserve_core_objective_and_retention_order.sql").read_text()
            old_admission = old_admission.split(
                "CREATE OR REPLACE FUNCTION public.lock_nexus_learning_eligibility_against_grant(", 1,
            )[0]
            deny = (MIGRATIONS / "20261208051000_deny_offline_objective_learning_admission.sql").read_text()
            admit_sql = "SELECT public.admit_nexus_verified_receipt_evidence(%s,%s,%s,%s,%s,%s,%s,%s,%s)"
            with psycopg.connect(**connect) as conn:
                with conn.transaction(force_rollback=True):
                    conn.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
                    consumer, policy, segment, selected = conn.execute(
                        "SELECT consumer,policy_version,segment_key,selected_key "
                        "FROM public.core_governed_decision_links WHERE receipt_id=%s", (RECEIPT,),
                    ).fetchone()
                    args = (ORG, TEST_ENV, "synthetic", consumer, policy, segment,
                            selected, RECEIPT, effects[0]["outcomeId"])
                    synthetic = "core-offline-objective-v1"
                    synthetic_args = (*args[:3], synthetic, *args[4:])
                    with conn.transaction(force_rollback=True):
                        conn.execute(old_admission)
                        conn.execute("UPDATE public.core_governed_decision_links SET consumer=%s WHERE receipt_id=%s",
                                     (synthetic, RECEIPT))
                        assert conn.execute(admit_sql, synthetic_args).fetchone()[0] == "admitted"
                    conn.execute(deny)
                    with conn.transaction(force_rollback=True):
                        conn.execute("UPDATE public.core_governed_decision_links SET consumer=%s WHERE receipt_id=%s",
                                     (synthetic, RECEIPT))
                        assert conn.execute(admit_sql, synthetic_args).fetchone()[0] == "rejected"
                        assert conn.execute(admit_sql, args).fetchone()[0] == "rejected"
                        for table in ("nexus_pending_verified_receipt_evidence", "nexus_measured_evidence_receipt_claims"):
                            assert conn.execute(f"SELECT count(*) FROM public.{table}").fetchone()[0] == 0
                    assert conn.execute(admit_sql, args).fetchone()[0] == "admitted"
                    assert conn.execute(admit_sql, args).fetchone()[0] == "duplicate"

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from app.routers import business_outcomes

        web = FastAPI()
        web.include_router(business_outcomes.router)
        web.dependency_overrides.update({
            business_outcomes.get_current_user: lambda: {"user_id": "disposable-reader"},
            business_outcomes.get_org_context: lambda: ORG,
            business_outcomes.get_environment_context: lambda: "synthetic",
            business_outcomes.get_settings: lambda: local,
        })
        monkeypatch.setattr(business_outcomes, "get_supabase_client", lambda _: LocalClient(pg))
        with TestClient(web) as route:
            shown = route.get(f"/api/business-outcomes/{RUN}")
            assert shown.status_code == 200, shown.text
            assert shown.headers["Cache-Control"] == "private, no-store"
            from datetime import datetime

            def normalized_time(effect):
                # PostgreSQL JSON and the HTTP serializer can differ only in
                # trailing fractional zeros. Preserve the full instant and
                # compare every other part of the evidence unchanged.
                stamp = datetime.fromisoformat(effect["verifiedAt"])
                assert stamp.utcoffset() is not None
                return {**effect, "verifiedAt": stamp.isoformat(timespec="microseconds")}

            actual = shown.json()["durableEvidence"]
            assert {**actual, "effects": [normalized_time(effect) for effect in actual["effects"]]} == {
                "orgId": ORG, "runId": RUN, "environmentId": TEST_ENV,
                "effects": [normalized_time(effect) for effect in effects],
            }
            web.dependency_overrides[business_outcomes.get_environment_context] = lambda: "other"
            assert route.get(f"/api/business-outcomes/{RUN}").status_code == 404
