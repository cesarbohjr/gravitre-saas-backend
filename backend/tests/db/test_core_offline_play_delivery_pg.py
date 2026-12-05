"""Test the real service-only bridge over immutable Core receipt lineage."""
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
def test_trusted_outbox_replay_and_delayed_measurement_remain_separate(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace

    import psycopg

    from app.services import core_trusted_play_delivery as delivery
    from app.services import domain_events
    from app.services import play_outcome_measurement as measurement
    from tests.master_qa.canonical_pg_repository import PgRepositoryClient, PgTable, Response
    from tests.services.test_core_trusted_play_delivery import ORG, RECEIPT, RUN, TEST_ENV, event, settings

    source = (MIGRATIONS / "20261203015800_nexus_trusted_outcome_consent.sql").read_text()
    current_recorder = (MIGRATIONS / "20261204103500_nexus_retained_receipt_replay_claims.sql").read_text()
    replay_state = (MIGRATIONS / "20261203015033_nexus_verified_receipt_evidence.sql").read_text()
    with pg_cluster(
        SCHEMA,
        (MIGRATIONS / "20260701170000_intelligence_outcome_events.sql").read_text(),
        (MIGRATIONS / "20261203003051_core_governed_decision_link.sql").read_text(),
        (MIGRATIONS / "20261203005517_nexus_durable_core_handoff.sql").read_text(),
        (MIGRATIONS / "20261205003800_core_pin_exact_decision_read_to_run.sql").read_text(),
        SEED.replace("'qa'", "'synthetic'").replace("crm.contacts.create", "hubspot.contacts.create"),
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
    ) as pg:
        connector_id = "00000000-0000-0000-0000-000000000030"
        pg.psql(f"""
          INSERT INTO public.connectors VALUES
            ('{connector_id}','{ORG}','synthetic','hubspot','active',NULL,now()-interval '2 minutes'),
            ('00000000-0000-0000-0000-000000000031','{ORG}','production','hubspot','active',NULL,now()-interval '2 minutes');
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

        class LocalClient(PgRepositoryClient):
            def rpc(self, name, params):
                commands = {
                    "read_core_offline_play_delivery": (
                        "SELECT public.read_core_offline_play_delivery(%s,%s)", ("p_org", "p_run")),
                    "read_core_durable_outcome": (
                        "SELECT public.read_core_durable_outcome(%s,%s,%s,%s)",
                        ("p_org_id", "p_environment_id", "p_environment", "p_run_id")),
                    "read_core_offline_measurement_source": (
                        "SELECT public.read_core_offline_measurement_source(%s,%s,%s,%s,%s,%s)",
                        ("p_org","p_actioned","p_pack","p_recipe","p_read","p_record")),
                }
                if name not in commands:
                    return super().rpc(name, params)
                query, keys = commands[name]

                def execute():
                    with psycopg.connect(host=pg.host,port=pg.port,user="postgres",dbname="postgres") as conn:
                        conn.execute("SET LOCAL ROLE service_role")
                        conn.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
                        row = conn.execute(query, tuple(params[key] for key in keys)).fetchone()
                    return Response(row[0])

                return SimpleNamespace(execute=execute)

        monkeypatch.setattr(domain_events, "_handlers", {})
        local = settings()
        assert delivery.register_trusted_play_delivery(local)
        assert delivery.register_trusted_play_delivery(local)
        handler, = domain_events.handlers_for(domain_events.EVENT_EXECUTION_OUTCOME_FINALIZED)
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
            assert scope.connector_id == connector_id and scope.read_action == "hubspot.contacts.get"
            assert scope.record_id == "synthetic-contact" and args["contact_id"] == scope.record_id
            reads.append(scope.record_id)
            if changed:
                pg.psql(f"UPDATE public.connectors SET status='revoked' WHERE id='{connector_id}'")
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
            assert shown.json()["durableEvidence"] == {
                "orgId": ORG, "runId": RUN, "environmentId": TEST_ENV, "effects": effects,
            }
            web.dependency_overrides[business_outcomes.get_environment_context] = lambda: "other"
            assert route.get(f"/api/business-outcomes/{RUN}").status_code == 404
