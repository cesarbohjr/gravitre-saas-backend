from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAYS = (ROOT / "app" / "routers" / "plays.py").read_text()
WORKFLOWS = (ROOT / "app" / "routers" / "workflows.py").read_text()
RUN_BLOCK = PLAYS[
    PLAYS.index("async def run_play") : PLAYS.index('@router.get("/{play_key}/workflow-bindings")')
]


def test_play_run_delegates_to_canonical_workflow_execute():
    assert "return await _run_play(" in RUN_BLOCK
    assert "from app.routers.workflows import ExecuteRequest, _execute_workflow, execute_workflow" in RUN_BLOCK
    assert "execute = _execute_workflow if objective_claim is not None or opportunity_environment_id is not None or from_briefing else execute_workflow" in RUN_BLOCK
    assert "result = await execute(" in RUN_BLOCK
    public_entry = WORKFLOWS.split("async def execute_workflow(", 1)[1].split("\n\ndef ", 1)[0]
    assert "return await _execute_workflow(body, current_user, org_id, environment_name, settings)" in public_entry
    assert '"execution_authority": "canonical_workflow_runtime"' in PLAYS
    assert "connector" not in RUN_BLOCK.lower().replace("connected_vendors", "")


def test_act_with_approval_preflights_every_bound_workflow(monkeypatch):
    from types import SimpleNamespace
    import pytest
    from fastapi import HTTPException
    from app.routers import plays

    bindings = [{"workflowId": "first"}, {"workflowId": "second"}]
    monkeypatch.setattr(plays, "connected_vendors", lambda *_: {"freshservice"})
    monkeypatch.setattr(plays, "resolve_play_readiness",
                       lambda *a, **kw: SimpleNamespace(act_with_approval_ready=True))
    monkeypatch.setattr(plays, "_observed_signals", lambda *_: [])
    monkeypatch.setattr(plays, "list_play_workflow_bindings", lambda *_: bindings)
    monkeypatch.setattr(plays, "get_workflow_def", lambda *_: {"id": "workflow"})
    calls = []

    def policy(client, org_id, workflow_id, action):
        assert org_id == "org" and action == "execute"
        calls.append(workflow_id)
        return (1 if workflow_id == "first" else 0), []

    monkeypatch.setattr(plays, "resolve_policy", policy)
    with pytest.raises(HTTPException) as exc:
        plays.play_start_preflight(
            object(), object(), org_id="org", environment_name="production",
            play=SimpleNamespace(key="play"), installation={"operating_mode": "ACT WITH APPROVAL"},
        )
    assert calls == ["first", "second"]
    assert exc.value.status_code == 409
    assert "second" in exc.value.detail
    # The actual run calls preflight before delegating to canonical execution.
    run_source = RUN_BLOCK[RUN_BLOCK.index("async def _run_play("):]
    assert run_source.index("bindings = play_start_preflight(") < run_source.index("result = await execute(")


def test_act_within_policy_fails_closed_until_effective_authorization_exists():
    assert 'if mode == "ACT WITHIN POLICY"' in RUN_BLOCK
    assert "effective runtime action authorization" in RUN_BLOCK


def test_workflow_run_preserves_play_trace_identity():
    assert '"installation_id"' not in WORKFLOWS or "**requested_play" in WORKFLOWS
    assert "**requested_play" in WORKFLOWS
    assert '"execution_authority": "canonical_workflow_runtime"' in WORKFLOWS
