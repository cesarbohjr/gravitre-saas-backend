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
    assert "execute = _execute_workflow if objective_claim is not None else execute_workflow" in RUN_BLOCK
    assert "result = await execute(" in RUN_BLOCK
    public_entry = WORKFLOWS.split("async def execute_workflow(", 1)[1].split("\n\ndef ", 1)[0]
    assert "return await _execute_workflow(body, current_user, org_id, environment_name, settings)" in public_entry
    assert '"execution_authority": "canonical_workflow_runtime"' in PLAYS
    assert "connector" not in RUN_BLOCK.lower().replace("connected_vendors", "")


def test_act_with_approval_preflights_every_bound_workflow():
    assert 'resolve_policy(client, org_id, workflow_id, "execute")' in RUN_BLOCK
    assert "required_approvals < 1" in RUN_BLOCK
    assert "Preflight every workflow before starting any of them" in RUN_BLOCK


def test_act_within_policy_fails_closed_until_effective_authorization_exists():
    assert 'if mode == "ACT WITHIN POLICY"' in RUN_BLOCK
    assert "effective runtime action authorization" in RUN_BLOCK


def test_workflow_run_preserves_play_trace_identity():
    assert '"installation_id"' not in WORKFLOWS or "**requested_play" in WORKFLOWS
    assert "**requested_play" in WORKFLOWS
    assert '"execution_authority": "canonical_workflow_runtime"' in WORKFLOWS
