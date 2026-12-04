"""Offline execution-evidence replay for workflow model inputs."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest
from postgrest import SyncPostgrestClient

from app.ml.feature_extraction import collect_workflow_run_features, features_to_forecaster_train, features_to_success_train
from app.ml.intelligence_training import train_workflow_duration_forecaster
from app.services.predictive_operations_engine import PredictiveOperationsEngine


@pytest.fixture
def workflow_db():
    def row(run_id, run_type, *, org="org-a", status="completed", duration=50):
        return {
            "id": run_id, "run_type": run_type, "org_id": org, "workflow_id": "w",
            "status": status, "created_at": datetime.now(timezone.utc).isoformat(),
            "duration_ms": duration, "definition_snapshot": {"graph": {"nodes": [{"id": "a"}], "edges": []}},
        }

    rows = [row(f"twin-{i}", "digital_twin", duration=995) for i in range(500)]
    rows += [
        row("dry", "dry_run"), row("missing", None), row("foreign", "execute", org="org-b"),
        row("observed-success", "execute"), row("observed-failure", "execute", status="failed", duration=75),
    ]
    calls = []

    def handle(req):
        table = req.url.path.rsplit("/", 1)[-1]
        params = req.url.params
        calls.append((table, params))
        assert params.get("org_id") == "eq.org-a"
        if table == "workflow_steps":
            return httpx.Response(200, json=[])
        selected = [row for row in rows if row["org_id"] == "org-a"]
        if run_type := params.get("run_type"):
            selected = [row for row in selected if f'eq.{row["run_type"]}' == run_type]
        limit = int(params["limit"])
        # Reproduce the REST cap, then simulate a malformed extra adapter row
        # to check the application boundary independently of server filtering.
        selected = selected[:limit]
        if run_type:
            selected += [rows[0], rows[-3]]
        return httpx.Response(200, json=selected)

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        with SyncPostgrestClient("http://workflow-fixture.test", http_client=http) as db:
            yield db, calls


@pytest.mark.asyncio
async def test_simulations_cannot_displace_execution_features_or_satisfy_training_minimum(workflow_db):
    db, calls = workflow_db
    settings = SimpleNamespace()
    rows = collect_workflow_run_features(settings, "org-a", client=db)
    assert [row["run_id"] for row in rows] == ["observed-success", "observed-failure"]
    assert features_to_forecaster_train(rows)[1] == [50, 75]
    assert features_to_success_train(rows)[1] == [True, False]
    assert calls[0][1]["run_type"] == "eq.execute"
    assert calls[1][1]["run_id"] == "in.(observed-success,observed-failure)"
    with patch("app.ml.intelligence_training.WorkflowForecaster") as train:
        result = await train_workflow_duration_forecaster("org-a", settings=settings, client=db)
    train.assert_not_called()
    assert result == {"trained": False, "reason": "insufficient_data", "workflow_rows": 2, "required": 30}


@pytest.mark.asyncio
async def test_predictive_operations_scores_only_same_tenant_actual_executions(workflow_db):
    db, calls = workflow_db
    settings = SimpleNamespace()
    with (
        patch("app.ml.training_consent.training_is_approved", AsyncMock(return_value=True)),
        patch("app.ml.feature_extraction.get_supabase_client", Mock(return_value=db)),
        patch("app.ml.model_catalog.infer_catalog_capability", AsyncMock(return_value={"status": "ok"})) as infer,
    ):
        result = await PredictiveOperationsEngine(settings)._predict_workflow_runs("org-a", "workflow_anomaly_detector")
    assert result["run_ids"] == ["observed-success", "observed-failure"]
    args = infer.await_args.args
    assert args[:2] == ("org-a", "workflow_anomaly_detector")
    assert [row["duration_ms"] for row in args[2]["inputs"]] == [50, 75]
    assert calls[0][1]["run_type"] == "eq.execute"
