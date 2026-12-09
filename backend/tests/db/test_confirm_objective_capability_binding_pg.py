from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_legacy_goal_promotion_pg import SCHEMA, ORG, ACTOR, ENV, GOAL, OTHER, STAMP
from tests.db.test_run_environment_binding_pg import connect

PLAN, CONN = [str(UUID(int=n)) for n in (55, 56)]
EXTRA = f"""
ALTER TABLE goal_plans ADD COLUMN required_agents uuid[], ADD COLUMN created_at timestamptz DEFAULT now();
CREATE TABLE connectors(id uuid,org_id uuid,environment text,deleted_at timestamptz,
 vendor text,type text,status text,config jsonb,updated_at timestamptz);
INSERT INTO connectors VALUES ('{CONN}','{ORG}','stage',NULL,'freshservice','custom','connected',
 '{{"auth_provider":"managed","freshservice_workspace_id":7,"freshservice_client_id":9}}','{STAMP}');
UPDATE goals SET category='objective',success_metrics=jsonb_build_object('contract',jsonb_build_object('environmentId','{ENV}'));
INSERT INTO goal_plans(id,org_id,goal_id,proposed_steps,required_connectors,required_agents,approval_gates,estimated_impact)
VALUES ('{PLAN}','{ORG}','{GOAL}',
 '[{{"playKey":"eligible","capabilityActions":{{"status":"freshservice.tickets.update_status"}},"capabilityVendors":{{"status":"freshservice"}}}}]',
 '{{freshservice}}','{{}}','[]',jsonb_build_object('revision',1,'environmentId','{ENV}'));
"""
BINDING = {
    "connector_id": CONN, "connector_revision": STAMP, "provider_workspace_id": 7,
    "provider_client_id": 9, "record_id": 42, "target_status": 4, "observed_status": 2, "due_by": "2026-12-08T12:00:00.123456789Z",
    "action": "freshservice.tickets.update_status", "source_payload_canary": "must not persist",
    "scope": {"org_id": ORG, "actor_id": ACTOR, "environment_id": ENV, "environment_name": "stage",
              "objective_id": GOAL, "revision_id": PLAN, "play_key": "eligible", "raw": "must not persist"},
}


def confirm(db, *, actor=ACTOR, selection="a"*64, binding=BINDING):
    return db.execute("SELECT confirm_objective_capability_binding(%s,%s,%s,'stage',%s,%s,%s,%s,%s)",
                      (ORG, actor, ENV, GOAL, PLAN, CONN, selection, Jsonb(binding) if binding else None)).fetchone()[0]


@requires_pg
def test_confirmation_is_concurrent_idempotent_and_rejects_connector_revision_drift():
    migration = (MIGRATIONS / "20261207052000_confirm_objective_capability_binding.sql").read_text()
    deadline_migration = (MIGRATIONS / "20261208051500_seal_freshservice_sla_deadline.sql").read_text()
    with pg_cluster(SCHEMA, EXTRA, migration, deadline_migration) as pg:
        with connect(pg) as db:
            assert confirm(db, actor=OTHER) is None
            assert confirm(db, binding=BINDING | {"provider_client_id": 10}) is None
            assert confirm(db, binding=BINDING | {"due_by": None}) is None
            assert confirm(db, binding=None) is None

        def run(_):
            with connect(pg) as db:
                return confirm(db)

        with ThreadPoolExecutor(2) as threads:
            results = list(threads.map(run, range(2)))
        assert {r["status"] for r in results} == {"prepared", "replayed"}
        assert results[0]["revisionId"] == results[1]["revisionId"]
        with connect(pg) as db:
            assert confirm(db, binding=None)["status"] == "replayed"
            assert confirm(db, selection="b"*64) is None
            impact = db.execute("SELECT estimated_impact FROM goal_plans WHERE id=%s", (results[0]["revisionId"],)).fetchone()[0]
            assert impact["bindingDispatchable"] is False and impact["revision"] == 2
            assert impact["capabilityInputBinding"]["due_by"] == BINDING["due_by"]
            assert impact["capabilityInputBinding"]["record_id"] == 42
            assert "must not persist" not in repr(impact)
            assert db.execute("SELECT count(*) FROM audit_events").fetchone()[0] == 1
            db.execute("UPDATE connectors SET updated_at=now()")
            assert confirm(db, binding=None) is None


@pytest.mark.asyncio
async def test_confirmed_inputs_do_not_authorize_any_play_claim(monkeypatch):
    from app.routers import goals, plays
    from app.services import objective_capability_composer as composer, objective_execution_scope as scope

    client = object()
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: client)
    monkeypatch.setattr(composer, "load_objective", lambda *_: {
        "success_metrics": {"contract": {"environmentId": ENV}},
        "plan": {"estimated_impact": {"environmentId": ENV, "bindingDispatchable": False}},
    })
    monkeypatch.setattr(scope, "active_environment_id", lambda *_: ENV)
    monkeypatch.setattr(plays, "_run_play", lambda *_a, **_kw: pytest.fail("Must not claim"))
    result = await goals.execute_objective(GOAL, ({"user_id": ACTOR}, ORG, "admin"), "stage", object())
    assert result["started"] == []
    assert result["steps"][0]["reason"]["code"] == "binding_awaits_approval_integration"
