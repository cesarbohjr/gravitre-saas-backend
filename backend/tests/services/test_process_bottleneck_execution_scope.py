"""Replay the optimization advice path with mixed recorded run types."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from postgrest import SyncPostgrestClient

from app.services.optimization_suggestion_service import OptimizationSuggestionService
from app.services.process_mining_service import ProcessMiningService


@pytest.mark.asyncio
@pytest.mark.parametrize("executed", [False, True])
async def test_bottleneck_recommendations_use_only_actual_same_tenant_steps(executed):
    def step(name, run_type, index, *, run_org="org-a"):
        return {
            "org_id": "org-a",
            "run_id": f"{run_type}-{run_org}-{index}",
            "run": {"id": f"{run_type}-{run_org}-{index}", "org_id": run_org, "run_type": run_type},
            "step_name": name,
            "step_type": "tool",
            "started_at": "2026-12-02T00:00:00Z",
            "completed_at": "2026-12-02T00:00:02Z",
        }

    rows = [step("simulation only", "digital_twin", i) for i in range(3000)]
    rows += [step("dry only", "dry_run", i) for i in range(3)]
    rows += [step("foreign parent", "execute", i, run_org="org-b") for i in range(3)]
    if executed:
        rows += [step("review invoice", "execute", i) for i in range(3)]
    queries = []

    def respond(request):
        assert request.url.path == "/workflow_steps"
        q = request.url.params
        queries.append(q)
        assert q["org_id"] == "eq.org-a" and q["status"] == "eq.completed"
        selected = rows
        if q.get("run.run_type") == "eq.execute":
            selected = [row for row in selected if row["run"]["run_type"] == "execute"]
        if q.get("run.org_id") == "eq.org-a":
            selected = [row for row in selected if row["run"]["org_id"] == "org-a"]
        selected = selected[:int(q["limit"])]
        if q.get("run.run_type"):
            # The application must also reject unexpected adapter output.
            selected += rows[:3] + rows[3003:3006]
        return httpx.Response(200, json=selected)

    settings = SimpleNamespace()
    mining = ProcessMiningService(settings)
    optimization = OptimizationSuggestionService(settings)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        with SyncPostgrestClient("http://process-fixture.test", http_client=http) as db, (
            patch.object(mining, "_client", return_value=db)
        ), patch(
            "app.services.process_mining_service.get_process_mining_service", return_value=mining
        ), patch.object(optimization, "_insert_suggestion", AsyncMock(return_value={"id": "review"})) as insert:
            result = await optimization._detect_process_mining_bottlenecks("org-a")

    assert result == ([{"id": "review"}] if executed else [])
    assert len(queries) == 1
    assert "run:workflow_runs!inner(id,org_id,run_type)" in queries[0]["select"]
    assert queries[0]["run.org_id"] == "eq.org-a"
    assert queries[0]["run.run_type"] == "eq.execute"
    if executed:
        insert.assert_awaited_once()
        assert insert.await_args.kwargs["target_entity_id"] == "review invoice"
        assert insert.await_args.kwargs["evidence"]["occurrences"] == 3
        assert insert.await_args.kwargs["evidence"]["avg_duration_ms"] == 2000.0
    else:
        insert.assert_not_awaited()
