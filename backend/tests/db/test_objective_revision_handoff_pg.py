"""M1 step 6: a signed-in client gets the Objective's current revision from the public contract.

``POST /api/goals/objectives/{id}/inputs/confirm`` (and a prepared execute)
require ``revisionId`` to equal the Objective's current ``goal_plans.id``. Before
this change no registered response carried it, so a client could only learn it
from the database. Create, replan and progress now return it.

Real here, on one disposable PostgreSQL: the registered goals routes, the
Objective store (``goals`` / ``goal_plans``) and the confirmation RPC from
``20261210007000_confirm_objective_ticket_deadline.sql``. Fixture boundaries:
the planner's brief, the metric computation and the Freshservice ticket read
(no connector call). No authorization dependency is changed: the same
route dependencies are overridden the way the existing confirmation test does.
"""
from types import SimpleNamespace
from uuid import UUID

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb

from app.routers import goals
from app.services import objective_capability_binding as binding
from app.services import objective_capability_composer as composer
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import ACTOR, DDL, ENV, ORG, Query

CONNECTOR = str(UUID(int=81))
ACTION = "freshservice.tickets.update_status"
STEP = {"playKey": "sla-rescue", "capabilityActions": {"status": ACTION},
        "capabilityVendors": {"status": "freshservice"}, "approvals": []}
SCHEMA = """
CREATE TABLE organization_members (org_id uuid,user_id uuid,role text);
ALTER TABLE environments ADD COLUMN created_at timestamptz DEFAULT '2026-12-01';
ALTER TABLE goals ALTER COLUMN id SET DEFAULT gen_random_uuid(), ADD COLUMN objective text, ADD COLUMN department text,
    ADD COLUMN connected_systems jsonb, ADD COLUMN created_at timestamptz, ADD COLUMN updated_at timestamptz;
CREATE TABLE connectors (id uuid PRIMARY KEY, org_id uuid, environment text, type text, vendor text,
    status text, config jsonb, created_at timestamptz DEFAULT '2026-12-02', updated_at timestamptz DEFAULT '2026-12-03', deleted_at timestamptz);
ALTER TABLE goal_plans ALTER COLUMN id SET DEFAULT gen_random_uuid(),
    ADD COLUMN required_connectors text[], ADD COLUMN required_agents uuid[], ADD COLUMN approval_gates jsonb;
CREATE TABLE audit_events(org_id uuid,actor_id uuid,action text,resource_type text,resource_id uuid,metadata jsonb);
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO service_role;
"""


def _brief() -> dict:
    return {
        "contract": {"statement": "Rescue breaching SLA tickets", "metricKey": "sla_breaches",
                     "target": {"value": 0, "period": "month"}, "direction": "decrease"},
        "resources": [], "feasibility": None, "context": {"connected": ["freshservice"]},
        "plan": {"steps": [dict(STEP)], "unlocks": []}, "summary": "Rescue SLA tickets",
    }


def _client(db):
    class Table(Query):
        def is_(self, key, value):
            assert (key, value) == ("deleted_at", "null") and self.table == sql.Identifier("connectors")
            self.live_connector = True
            return self

        def insert(self, data):
            # PostgREST turns a JSON array into the real text[] column; mirror that here.
            if isinstance(data.get("required_connectors"), list):
                data = {**data, "required_connectors": "{" + ",".join(data["required_connectors"]) + "}"}
            return super().insert(data)

        def execute(self):
            if not getattr(self, "live_connector", False):
                return super().execute()
            where = sql.SQL(" AND ").join(sql.Identifier(k) + sql.SQL("=%s") for k, _ in self.filters)
            rows = db.execute(sql.SQL("SELECT to_jsonb(c.*) FROM connectors c WHERE deleted_at IS NULL AND ") + where,
                              [v for _, v in self.filters]).fetchall()
            return SimpleNamespace(data=[r[0] for r in rows])

    def rpc(name, args):
        assert name == "confirm_objective_capability_binding"
        keys = ("p_org", "p_actor", "p_env", "p_env_name", "p_objective", "p_expected", "p_connector", "p_selection")
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=db.execute(
            "SELECT confirm_objective_capability_binding(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            [args[k] for k in keys] + [Jsonb(args["p_binding"])]).fetchone()[0]))

    return SimpleNamespace(table=lambda t: Table(db, t, lambda: None), rpc=rpc)


@requires_pg
def test_signed_in_client_confirms_and_replans_with_the_exposed_revision(monkeypatch):
    migration = (MIGRATIONS / "20261210007000_confirm_objective_ticket_deadline.sql").read_text()
    idempotency = (MIGRATIONS / "20261016032018_write_invoke_idempotency.sql").read_text()
    with pg_cluster(DDL, "CREATE TABLE organizations(id uuid PRIMARY KEY);", idempotency, SCHEMA, migration) as pg, \
            psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, ACTOR))
        db.execute("INSERT INTO environments(id,org_id,name,is_active) VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        db.execute("INSERT INTO connectors(id,org_id,environment,type,status,config) VALUES (%s,%s,'synthetic','freshservice','active',%s)",
                   (CONNECTOR, ORG, Jsonb({"auth_provider": "managed", "freshservice_workspace_id": 7,
                                           "freshservice_client_id": 9, "freshservice_subdomain": "acme-msp"})))
        db.execute("SET ROLE service_role")
        client = _client(db)

        # Fixture boundaries only: planner, metrics, and the provider ticket read.
        monkeypatch.setattr(goals, "shared_service_client", lambda *_: client)
        monkeypatch.setattr(goals, "_objective_brief", lambda *_a, **_k: _brief())
        monkeypatch.setattr(composer, "plan_objective", lambda *_a, **_k: _brief())
        monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics",
                            lambda *_a, **_k: {"metrics": []})
        monkeypatch.setattr("app.plays.outcomes.list_play_business_results", lambda *_a, **_k: [])
        ticket = {"id": 42, "workspace_id": 7, "client_id": 9, "status": 2, "due_by": "2026-12-14T12:00:00Z"}
        monkeypatch.setattr(binding, "_freshservice_tickets_get", lambda ctx, args: SimpleNamespace(
            success=True, connector_id=CONNECTOR, data={"ticket": dict(ticket)}))

        app = FastAPI()
        app.include_router(goals.router)
        app.dependency_overrides.update({
            goals.get_current_user: lambda: {"user_id": ACTOR},
            goals.get_org_context: lambda: ORG,
            goals.require_org_member: lambda: ({"user_id": ACTOR}, ORG, "admin"),
            goals.get_environment_context: lambda: "synthetic",
            goals.get_settings: lambda: SimpleNamespace(),
        })
        http = TestClient(app)

        def plans(goal_id):
            return [str(r[0]) for r in db.execute(
                "SELECT id FROM goal_plans WHERE goal_id=%s ORDER BY (estimated_impact->>'revision')::int", (goal_id,)).fetchall()]

        def progress_revision(goal_id):
            response = http.get(f"/api/goals/objectives/{goal_id}/progress")
            assert response.status_code == 200, response.text
            return response.json()["revisionId"]

        def confirm(goal_id, revision_id):
            response = http.post(f"/api/goals/objectives/{goal_id}/inputs/confirm", json={
                "revisionId": revision_id, "playKey": "sla-rescue", "action": ACTION, "connectorId": CONNECTOR,
                "ticketId": 42, "targetStatus": 4, "confirmed": True})
            assert response.status_code == 200, response.text
            return response.json()

        # 1. Create returns the revision it stored.
        created = http.post("/api/goals/objectives", json={"statement": "Rescue breaching SLA tickets", "definitionConfirmed": True})
        assert created.status_code == 200, created.text
        goal_id, first = created.json()["objectiveId"], created.json()["revisionId"]
        assert plans(goal_id) == [first]
        # 2. Progress reads the same current revision.
        assert progress_revision(goal_id) == first

        # 3. A replan refreshes it; progress follows.
        replanned = http.post(f"/api/goals/objectives/{goal_id}/replan")
        assert replanned.status_code == 200, replanned.text
        second = replanned.json()["revisionId"]
        assert second != first and plans(goal_id) == [first, second]
        assert replanned.json()["revision"] == 2
        assert progress_revision(goal_id) == second

        # 4. The superseded revision is refused and stores nothing.
        stale = confirm(goal_id, first)
        assert stale["status"] == "clarification_required" and stale["dispatchable"] is False
        assert "revisionId" not in stale and plans(goal_id) == [first, second]

        # 5. The exposed current revision is what confirmation binds.
        bound = confirm(goal_id, second)
        assert bound["status"] == "prepared" and bound["dispatchable"] is False, bound
        third = bound["revisionId"]
        assert plans(goal_id) == [first, second, third]
        seal = db.execute("SELECT estimated_impact->'capabilityInputBinding' FROM goal_plans WHERE id=%s", (third,)).fetchone()[0]
        assert seal["scope"]["revision_id"] == second and seal["scope"]["objective_id"] == goal_id
        assert progress_revision(goal_id) == third

        # 6. Execute only accepts the prepared revision progress shows; the earlier one is refused.
        superseded = http.post(f"/api/goals/objectives/{goal_id}/execute", json={"revisionId": second})
        assert superseded.status_code == 409 and superseded.json()["detail"] == "Prepared Objective revision changed"

        db.execute("RESET ROLE")
        assert db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)
