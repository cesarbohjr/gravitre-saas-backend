"""F2 • compare signed decision requests with the fixed rule adviser present and absent."""

import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import dependencies
from app.config import Settings, get_settings
from app.ml import model_catalog
from app.routers import decisions
from app.services import decision_service
from tests.support.fake_supabase import FakeSupabase

URL = "/api/decisions/evaluate"


@pytest.fixture
def signed_route(monkeypatch):
    actor, org = str(uuid4()), str(uuid4())
    settings = Settings(
        app_env="dev", supabase_url="http://127.0.0.1:1", supabase_anon_key="fixture",
        supabase_service_role_key="fixture", supabase_jwt_secret="decision-fixture-only-disposable-signature",
        connector_secrets_encryption_key="a" * 64,
    )
    now = int(time.time())
    token = jwt.encode(
        {"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer, "iat": now, "exp": now + 300},
        settings.supabase_jwt_secret, algorithm="HS256",
    )
    db = FakeSupabase()
    db.tables["organization_members"] = [{"user_id": actor, "org_id": org, "role": "member"}]
    monkeypatch.setattr(dependencies, "_get_cached_service_client", lambda _: db)
    monkeypatch.setattr(dependencies, "is_platform_admin", lambda *_: False)
    monkeypatch.setattr(decision_service, "get_supabase_client", lambda _: db)
    monkeypatch.setattr(decision_service, "get_settings", lambda: settings)
    monkeypatch.setattr(model_catalog, "get_settings", lambda: settings)
    # Hold the model response fixed across arms. Only the real rule engine can add advice.
    completion = AsyncMock(return_value=SimpleNamespace(parsed={
        "selected_path_id": "nurture", "confidence": 0.5, "reasoning_summary": "Review first",
    }))
    service = decision_service.DecisionService(model_router=SimpleNamespace(complete=completion))
    app = FastAPI()
    app.include_router(decisions.router)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[decisions.get_decision_service] = lambda: service
    with TestClient(app) as client:
        yield client, {"Authorization": f"Bearer {token}", "x-org-id": org}, db, service, completion


def scenario(kind, score):
    return {
        "workflow_id": str(uuid4()), "run_id": str(uuid4()), "node_id": "route",
        "objective": "Choose next review", "decision_type": kind, "input_data": {"score": score},
        "paths": [{"id": "nurture", "label": "Nurture"}, {"id": "sales", "label": "Sales"}],
        "rules": [{"field": "score", "operator": "greater_than", "value": 80, "path_id": "sales"}],
    }


def test_neuro_scope_and_eligibility(signed_route, monkeypatch):
    client, headers, db, _, completion = signed_route
    infer = AsyncMock(wraps=model_catalog.infer_catalog_capability)
    monkeypatch.setattr(model_catalog, "infer_catalog_capability", infer)
    body = scenario("rule_based", 95)
    foreign = {**headers, "x-org-id": str(uuid4())}
    assert client.post(URL, json=body).status_code == 401
    assert client.post(URL, json=body, headers=foreign).status_code == 403
    assert not db.rows("decisions")
    # Supported by the ordinary rule scorer, outside the catalog operator allowlist.
    body["rules"][0]["operator"] = "not_equals"
    response = client.post(URL, json=body, headers=headers)
    assert response.status_code == 200
    assert response.json()["model_advice"] == {}
    assert response.json()["selected_path"]["id"] == "sales"
    assert [row["org_id"] for row in db.rows("decisions")] == [headers["x-org-id"]]
    infer.assert_not_called()
    completion.assert_not_called()


@pytest.mark.parametrize(
    "kind,score,selected", [("rule_based", 95, "sales"), ("rule_based", 80, "nurture"), ("hybrid", 95, "nurture")],
    ids=["match", "boundary", "human-review"],
)
def test_neuro_matched_arms(signed_route, monkeypatch, request, kind, score, selected):
    client, headers, db, service, completion = signed_route
    body = scenario(kind, score)
    org = headers["x-org-id"]
    hybrid = kind == "hybrid"
    outcomes = []
    for arm in ("present", "ablated", "timeout"):
        # Separate counterfactuals starting with the same empty decision table.
        db.tables["decisions"] = []
        completion.reset_mock()
        with monkeypatch.context() as patch:
            infer = AsyncMock(wraps=model_catalog.infer_catalog_capability)
            patch.setattr(model_catalog, "infer_catalog_capability", infer)
            if arm == "ablated":
                patch.setattr(service, "_catalog_advice", AsyncMock(return_value={}))
            elif arm == "timeout":
                infer.side_effect = TimeoutError
            start = time.perf_counter_ns()
            response = client.post(URL, json=body, headers=headers)
            request.node.user_properties.append((arm + "_http_us", (time.perf_counter_ns() - start) // 1000))
        assert response.status_code == 200
        result = response.json()
        advice = result.pop("model_advice")
        if arm == "ablated":
            infer.assert_not_called()
        else:
            infer.assert_awaited_once_with(org, "neuro_symbolic", {
                "facts": {"score": score},
                "rules": [{"id": "workflow-rule-0", "field": "score", "operator": "gt", "value": 80,
                           "effect": "sales"}],
            }, source="decision_service")
        if arm == "present":
            assert set(advice) == {"neuro_symbolic"}
            value = advice["neuro_symbolic"]
            assert value["advisory_only"] is True and value["used_fallback"] is False
            assert value["execution_evidence"]["recorded"] is False
            assert value["matches"] == ([{"rule_id": "workflow-rule-0", "effect": "sales"}] if score > 80 else [])
        else:
            assert advice == {}
        if hybrid:
            completion.assert_awaited_once()
            prompt = completion.await_args.kwargs["prompt"]
            assert completion.await_args.kwargs["org_id"] == org
            if advice:
                fenced = prompt.split("<untrusted_input>\n")[1].split("\n</untrusted_input>")[0]
                assert json.loads(fenced) == {"advisory_only": True, "model_outputs": advice}
            else:
                assert "neuro_symbolic" not in prompt
        else:
            completion.assert_not_called()
        assert result["selected_path"]["id"] == selected
        assert result["requires_human_approval"] is hybrid
        assert result["rule_matches"] == (body["rules"] if score > 80 else None)
        row, = db.rows("decisions")
        assert row["org_id"] == org and row["run_id"] == body["run_id"]
        assert row["selected_path"] == selected and row["requires_human_approval"] is hybrid
        outcomes.append((result, {k: v for k, v in row.items() if k != "id"}))
    assert outcomes[0] == outcomes[1] == outcomes[2]
    assert [(op, table) for op, table, _ in db.log if op != "select"] == [("insert", "decisions")] * 3
