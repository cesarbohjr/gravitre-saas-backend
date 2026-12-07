"""Route/SQL integration checks; external planning and provider reads stay local."""
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_confirm_objective_capability_binding_pg import CONN, EXTRA, PLAN
from tests.db.test_legacy_goal_promotion_pg import ACTOR, ENV, GOAL, ORG, SCHEMA, STAMP
from tests.db.test_run_environment_binding_pg import connect


def _app(monkeypatch, client):
    from app.routers import goals
    from app.services import objective_execution_scope

    app = FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides[goals.require_org_member] = lambda: ({"user_id": ACTOR}, ORG, "admin")
    app.dependency_overrides[goals.get_environment_context] = lambda: "stage"
    app.dependency_overrides[goals.get_settings] = lambda: object()
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: client)
    monkeypatch.setattr(objective_execution_scope, "active_environment_id", lambda *_: ENV)
    return app, goals


@requires_pg
@pytest.mark.asyncio
async def test_joined_route_promotes_original_goal_once(monkeypatch):
    from app.services import goal_records

    migration = (MIGRATIONS / "20261207051000_promote_legacy_goal_in_place.sql").read_text()
    with pg_cluster(SCHEMA, migration) as pg:
        def rpc(name, p):
            assert name == "promote_legacy_goal_in_place"
            def execute():
                with connect(pg) as db:
                    data = db.execute("SELECT promote_legacy_goal_in_place(%s,%s,%s,%s,%s,%s,%s,%s,%s)", (
                        p["p_org"], p["p_actor"], p["p_environment"], p["p_environment_name"], p["p_goal"],
                        p["p_expected"], p["p_fingerprint"], Jsonb(p["p_contract"]), Jsonb(p["p_plan"]),
                    )).fetchone()[0]
                return SimpleNamespace(data=data)
            return SimpleNamespace(execute=execute)

        def get_goal(*_):
            with connect(pg) as db:
                row = db.execute("SELECT objective,status,category FROM goals WHERE id=%s", (GOAL,)).fetchone()
            return dict(zip(("objective", "status", "category"), row))

        app, goals = _app(monkeypatch, SimpleNamespace(rpc=rpc))
        monkeypatch.setattr(goal_records, "get_goal", get_goal)
        monkeypatch.setattr(goals, "_objective_brief", lambda *args: {
            "contract": {"statement": "Reduce SLA misses", "metricKey": "sla_compliance",
                         "definitionConfirmed": True, "target": {"value": 99, "period": "month"}},
            "plan": {"steps": []},
        })
        payload = {"expectedUpdatedAt": STAMP, "metricKey": "sla_compliance", "target": 99,
                   "period": "month", "confirmed": True}
        path = f"/api/goals/objectives/promote/{GOAL}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.invalid") as client:
            assert (await client.post(path, json=payload | {"confirmed": False})).status_code == 422
            for status in ("promoted", "resolved"):
                result = await client.post(path, json=payload)
                assert result.status_code == 200, result.text
                assert result.json() == {"status": status, "objectiveId": GOAL}
            assert (await client.post(path, json=payload | {"target": 100})).status_code == 409
        with connect(pg) as db:
            assert db.execute("SELECT goal_id::text, estimated_impact->>'revision' FROM goal_plans").fetchall() == [(GOAL, "1")]
            assert db.execute("SELECT count(*) FROM audit_events WHERE action='goal.promoted'").fetchone() == (1,)


@requires_pg
@pytest.mark.asyncio
async def test_joined_confirmation_route_writes_prepared_revision_but_cannot_dispatch(monkeypatch):
    from app.routers import plays
    from app.services import objective_capability_binding as binding, objective_capability_composer as composer

    migration = (MIGRATIONS / "20261207052000_confirm_objective_capability_binding.sql").read_text()
    with pg_cluster(SCHEMA, EXTRA, migration) as pg:
        def rpc(name, p):
            assert name == "confirm_objective_capability_binding"
            def execute():
                with connect(pg) as db:
                    data = db.execute("SELECT confirm_objective_capability_binding(%s,%s,%s,%s,%s,%s,%s,%s,%s)", (
                        p["p_org"], p["p_actor"], p["p_env"], p["p_env_name"], p["p_objective"], p["p_expected"],
                        p["p_connector"], p["p_selection"], Jsonb(p["p_binding"]) if p["p_binding"] else None,
                    )).fetchone()[0]
                return SimpleNamespace(data=data)
            return SimpleNamespace(execute=execute)

        def load(*_):
            with connect(pg) as db:
                plan, impact = db.execute(
                    "SELECT id::text,estimated_impact FROM goal_plans ORDER BY (estimated_impact->>'revision')::int DESC LIMIT 1"
                ).fetchone()
            return {"success_metrics": {"contract": {"environmentId": ENV}},
                    "plan": {"id": plan, "estimated_impact": impact}}

        calls = []
        def read(*_, scope, selected):
            calls.append(selected)
            return binding.CapabilityInputBinding(
                scope, "freshservice.tickets.update_status", CONN, STAMP, 7, 9, 42, 2, 4,
            )

        app, _ = _app(monkeypatch, SimpleNamespace(rpc=rpc))
        monkeypatch.setattr(composer, "load_objective", load)
        monkeypatch.setattr(binding, "bind_freshservice_ticket_input", read)
        monkeypatch.setattr(plays, "_run_play", lambda *_a, **_kw: pytest.fail("Prepared revision must not claim a run"))
        path = f"/api/goals/objectives/{GOAL}"
        payload = {"revisionId": PLAN, "playKey": "eligible", "action": "freshservice.tickets.update_status",
                   "connectorId": CONN, "ticketId": 42, "targetStatus": 4, "confirmed": True}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.invalid") as client:
            assert (await client.post(path + "/inputs/confirm", json=payload | {"confirmed": False})).status_code == 422
            prepared = (await client.post(path + "/inputs/confirm", json=payload)).json()
            assert prepared["status"] == "prepared" and prepared["dispatchable"] is False
            replay = (await client.post(path + "/inputs/confirm", json=payload)).json()
            assert replay == prepared | {"status": "replayed"}
            changed = (await client.post(path + "/inputs/confirm", json=payload | {"targetStatus": 3})).json()
            assert changed["status"] == "clarification_required"
            execute = (await client.post(path + "/execute", headers={"Idempotency-Key": "fixture"})).json()
            assert execute["started"] == []
            assert execute["steps"][0]["reason"]["code"] == "binding_awaits_approval_integration"
        assert len(calls) == 1
        with connect(pg) as db:
            assert db.execute("SELECT count(*) FROM goal_plans").fetchone() == (2,)
            assert db.execute("SELECT count(*) FROM audit_events WHERE action='goal.inputs_confirmed'").fetchone() == (1,)
