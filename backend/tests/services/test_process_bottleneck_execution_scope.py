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


@pytest.mark.asyncio
async def test_slow_step_and_sequence_advice_exclude_simulation_steps():
    rows = []
    for org, kind, label in [
        ("org-a", "digital_twin", "simulated"),
        ("org-b", "execute", "foreign"),
        ("org-a", "execute", "actual"),
    ]:
        for run_num in range(24):
            run_id = f"{label}-{run_num}"
            for number, display in [(1, f"{label} scan"), (2, f"{label} save")]:
                duration = 1 if run_num < 16 or number == 2 else 4
                rows.append(dict(
                    org_id="org-a", run_id=run_id, step_id=str(number), step_name=display,
                    step_type="tool", status="completed", started_at="2026-12-02T00:00:00Z",
                    completed_at=f"2026-12-02T00:00:0{duration}Z",
                    run=dict(id=run_id, org_id=org, run_type=kind),
                ))
    requests = []

    def respond(request):
        assert request.url.path == "/workflow_steps"
        q = request.url.params
        requests.append(q)
        selected = [
            row for row in rows
            if (not q.get("run.run_type") or row["run"]["run_type"] == "execute")
            and (not q.get("run.org_id") or row["run"]["org_id"] == "org-a")
        ]
        return httpx.Response(200, json=selected[:int(q["limit"])])

    settings = SimpleNamespace()
    mining = ProcessMiningService(settings)
    service = OptimizationSuggestionService(settings)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        with (
            SyncPostgrestClient("http://process-fixture.test", http_client=http) as db,
            patch.object(mining, "_client", return_value=db),
            patch.object(service, "_client", return_value=db),
            patch("app.services.process_mining_service.collect_workflow_run_features", return_value=[]),
            patch.object(service, "_insert_suggestion", AsyncMock(return_value={})) as insert,
        ):
            patterns = await mining.discover_workflow_patterns("org-a")
            await service._detect_slow_steps("org-a")
    assert patterns["patterns"] == [{"sequence": "actual scan → actual save", "occurrences": 24}]
    insert.assert_awaited_once()
    assert insert.await_args.kwargs["target_entity_id"] == "actual scan"
    assert all(q["run.run_type"] == "eq.execute" and q["run.org_id"] == "eq.org-a" for q in requests)


@pytest.mark.parametrize("matching_runs", [0, 2, 3])
def test_legacy_sequence_recheck_counts_only_ordered_current_environment_runs(matching_runs):
    requests = []

    def step(run_id, index, name, *, org="org-a", env="production", kind="execute", status="completed"):
        return {
            "org_id": "org-a", "run_id": run_id, "step_index": index, "step_name": name,
            "run": {"id": run_id, "org_id": org, "environment": env, "run_type": kind, "status": status},
        }

    rows = []
    for run_id, invalid in [
        ("tie", {}), ("wrong-env", {"env": "sandbox"}),
        ("wrong-org", {"org": "org-b"}), ("twin", {"kind": "digital_twin"}),
        ("unfinished", {"status": "running"}), ("reverse", {}), ("missing", {}),
    ]:
        rows.extend([
            step(run_id, 1 if run_id == "tie" else 0, "B" if run_id == "reverse" else "A", **invalid),
            step(run_id, 2 if run_id == "missing" else 1, "A" if run_id == "reverse" else "B", **invalid),
        ])
    for i in range(matching_runs):
        rows.extend([step(f"actual-{i}", 1, "B"), step(f"actual-{i}", 0, "A")])

    def respond(request):
        q = request.url.params
        requests.append(q)
        assert q["run.environment"] == "eq.production"
        assert q["run.org_id"] == q["org_id"] == "eq.org-a"
        assert q["run.run_type"] == "eq.execute"
        assert q["run.status"] == q["status"] == "eq.completed"
        assert q["step_index"] == "lt.6" and q["limit"] == "500"
        assert "run_id" in q["order"] and "step_index" in q["order"]
        return httpx.Response(200, json=rows)

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as http,
        SyncPostgrestClient("http://process-fixture.test", http_client=http) as db,
    ):
        service = ProcessMiningService(SimpleNamespace())
        assert service._current_sequence_occurrences(db, "org-a", "production", ["A", "B"]) == matching_runs
    assert len(requests) == 1
