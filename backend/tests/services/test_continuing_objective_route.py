"""Verify opt-in goes through atomic persistence, without granting write approval."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException, Request
from postgrest.exceptions import APIError

from app.routers import goals
from app.services import objective_capability_composer as composer, objective_continuation as continuation
from app.services import objective_execution_scope as scope


@pytest.fixture
def call(monkeypatch):
    brief = {"contract": {"statement": "Increase opportunities"}, "plan": {"steps": []}}
    calls = []

    class Client:
        def rpc(self, name, params):
            calls.append((name, params))
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=[{
                "objective_id": "persisted-goal", "revision_id": "persisted-revision",
                "consented_at": "2026-12-14T15:00:00Z",
            }]))

    monkeypatch.setattr(goals, "shared_service_client", lambda *_: Client())
    monkeypatch.setattr(scope, "active_environment_id", lambda *_: "workspace-1")
    monkeypatch.setattr(goals, "_objective_brief", Mock(return_value=brief))
    monkeypatch.setattr(composer, "save_objective", lambda *_a, **_k: {"objectiveId": "manual-goal"})

    def invoke(mode=None):
        return goals.create_objective(
            body=goals.ObjectiveRequest(statement="Increase opportunities", continuation=mode),
            _user={"user_id": "member-1"}, org_id="org-1", environment_name="test",
            settings=None, request=Request({"type": "http", "headers": []}),
        )
    return invoke, calls, brief


def test_manual_creation_does_not_record_consent(call):
    invoke, calls, _ = call
    assert invoke()["objectiveId"] == "manual-goal"
    assert calls == []
    assert call[2]["contract"]["environmentId"] == "workspace-1"
    assert goals._objective_brief.call_args.kwargs["requester_id"] == "member-1"


def test_workspace_changed_after_planning_refuses_all_persistence(call, monkeypatch):
    invoke, calls, _ = call
    monkeypatch.setattr(scope, "active_environment_id", Mock(side_effect=["workspace-1", "workspace-2"]))
    save = Mock()
    monkeypatch.setattr(composer, "save_objective", save)
    with pytest.raises(HTTPException) as problem:
        invoke()
    assert problem.value.status_code == 409
    assert calls == []
    save.assert_not_called()


def test_explicit_consent_and_plan_use_single_rpc(call, monkeypatch):
    invoke, calls, _ = call
    monkeypatch.setattr(continuation, "prepare_continuation_consent",
                        lambda *_a, **_k: (continuation.consent_record("member-1", "workspace-1",
                                                                     definition_confirmed_by="auto"), []))
    result = invoke("unattended")
    assert result["objectiveId"] == "persisted-goal" and result["revisionId"] == "persisted-revision"
    assert result["continuation"]["state"] == "consent_recorded"
    [(name, fields)] = calls
    assert name == "save_continuing_objective"
    assert fields["p_environment"] == "workspace-1" and fields["p_actor"] == "member-1"
    assert fields["p_contract"]["confirmedBy"] == "auto"
    assert "runId" not in result


def test_ineligible_member_gets_no_persistence(call, monkeypatch):
    invoke, calls, _ = call
    monkeypatch.setattr(continuation, "prepare_continuation_consent",
                        lambda *_a, **_k: (None, ["continuation_member_not_eligible"]))
    with pytest.raises(HTTPException) as problem:
        invoke("unattended")
    assert problem.value.status_code == 403 and calls == []


def test_named_unique_conflict_is_explicit_and_does_not_fall_back(call, monkeypatch):
    invoke, calls, _ = call
    monkeypatch.setattr(continuation, "prepare_continuation_consent",
                        lambda *_a, **_k: (continuation.consent_record("member-1", "workspace-1"), []))

    def conflict(*args):
        raise APIError({"code": "23505", "message": continuation.CONTINUATION_UNIQUE_INDEX})

    monkeypatch.setattr(composer, "save_continuing_objective", conflict)
    with pytest.raises(HTTPException) as problem:
        invoke("unattended")
    assert problem.value.status_code == 409 and calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("case, status", [("revoked", 403), ("wrong_actor", 403), ("new_revision", 409)])
async def test_internal_continuation_refuses_before_loading_play_bindings(monkeypatch, case, status):
    goal = {"status": "active", "plan": {"id": "stored-revision"}, "success_metrics": {
        "contract": {"environmentId": "workspace-1"},
        "continuation": continuation.consent_record("member-1", "workspace-1"),
    }}
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: object())
    monkeypatch.setattr(scope, "objective_environment_id", lambda *_: "workspace-1")
    monkeypatch.setattr(composer, "load_objective", lambda *_: goal)
    monkeypatch.setattr(continuation, "current_execution_role",
                        lambda *_: None if case == "revoked" else "member")

    def no_play_lookup(*_a, **_k):
        pytest.fail("Invalid continuation reached Play bindings")

    monkeypatch.setattr(composer, "org_context", no_play_lookup)
    with pytest.raises(HTTPException) as problem:
        await goals._execute_objective(
            "objective-1", ({"user_id": "member-2" if case == "wrong_actor" else "member-1"}, "org-1", "member"),
            "test", None, None, None, None,
            initial_continuation_revision="stale" if case == "new_revision" else "stored-revision",
        )
    assert problem.value.status_code == status


@pytest.mark.asyncio
async def test_initial_event_uses_saved_revision_and_canonical_execution(monkeypatch):
    from app.workflows import audit

    receipts = []
    reviewer = object()
    monkeypatch.setattr(continuation, "current_execution_role", lambda *_: "member")
    monkeypatch.setattr(audit, "write_audit_event", lambda *args: receipts.append(args[-1]))

    async def canonical(objective_id, member, environment, settings, key, observed_reviewer, body, **kwargs):
        assert objective_id == "goal-1" and member == ({"user_id": "member-1"}, "org-1", "member")
        assert environment == "test" and observed_reviewer is reviewer and key is None and body is None
        assert kwargs == {"initial_continuation_revision": "revision-1"}
        return {"started": ["crm"], "steps": [{"playKey": "crm", "state": "started",
                                                "runStatus": "awaiting_approval"}]}

    monkeypatch.setattr(goals, "_execute_objective", canonical)
    args = (None, SimpleNamespace(objective_initial_continuation_enabled=True),
            "org-1", "test", "goal-1", "revision-1", "member-1", reviewer)
    await goals._start_initial_continuation(*args)
    assert receipts[-1] == {"revisionId": "revision-1", "started": ["crm"], "outcome": "started",
                            "steps": [{"playKey": "crm", "state": "started", "runStatus": "awaiting_approval"}]}
    monkeypatch.setattr(continuation, "current_execution_role", lambda *_: None)
    await goals._start_initial_continuation(*args)
    assert receipts[-1]["outcome"] == "member_no_longer_eligible"
    await goals._start_initial_continuation(args[0], SimpleNamespace(objective_initial_continuation_enabled=False),
                                            *args[2:])
    assert receipts[-1]["outcome"] == "disabled"


@pytest.mark.asyncio
async def test_unattended_member_input_play_does_not_prevent_other_play_approval(monkeypatch):
    from app.routers import plays

    client = object()
    goal = {"status": "active", "plan": {"id": "rev-1", "proposed_steps": [{}, {}]},
            "success_metrics": {"contract": {"environmentId": "env-1"},
                                "continuation": continuation.consent_record("member-1", "env-1")}}
    requests = [
        {"playKey": "needs-input", "state": "runnable", "installationId": "a", "capabilityVendors": {}},
        {"playKey": "ready", "state": "runnable", "installationId": "b", "capabilityVendors": {}},
    ]
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: client)
    monkeypatch.setattr(scope, "objective_environment_id", lambda *_: "env-1")
    monkeypatch.setattr(composer, "load_objective", lambda *_: goal)
    monkeypatch.setattr(continuation, "current_execution_role", lambda *_: "member")
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_k: {"playInstallations": {}})
    monkeypatch.setattr(composer, "execution_requests", lambda *_: requests)
    monkeypatch.setattr(continuation, "_start_refusal",
                        lambda *_a, **_k: "play_inputs_required" if _a[4]["playKey"] == "needs-input" else None)

    def claims(**kwargs):
        assert [r["playKey"] for r in kwargs["requests"]] == ["ready"]
        return [object()]

    async def run_play(key, _body, **kwargs):
        assert key == "ready" and kwargs["continuation"] is True
        # Exact replay is not a new start; no new approval or write is claimed.
        return {"objectiveReplay": True, "playRunId": "existing", "status": "awaiting_approval"}

    monkeypatch.setattr(scope, "objective_claims", claims)
    monkeypatch.setattr(plays, "_run_play", run_play)
    result = await goals._execute_objective("goal-1", ({"user_id": "member-1"}, "org-1", "member"),
                                            "sandbox", None, None, None, None,
                                            initial_continuation_revision="rev-1")
    assert result["started"] == []
    assert [r["state"] for r in result["steps"]] == ["needs_member_input", "existing_execution"]


def test_research_enabled_unattended_intake_cannot_read_before_workflow_approval(monkeypatch):
    from app.services import objective_qualification_scope as qualification, objective_public_research as external

    planner = Mock(return_value={"contract": {"statement": "Increase sales next month"}, "plan": {"steps":[]}})
    context = Mock()
    market = Mock()
    monkeypatch.setattr(composer, "plan_objective", planner)
    monkeypatch.setattr(qualification, "planning_read_context", context)
    monkeypatch.setattr(external, "observe_market_context", market)
    body = goals.ObjectiveRequest(statement="Increase sales next month", continuation="unattended")
    goals._objective_brief(body, object(), "org", "staging", SimpleNamespace(),
                           requester_id="requester", research_actor_id="requester", market_reader=Mock())
    assert planner.call_args.kwargs["planning_context"] is None
    assert "research_actor_id" not in planner.call_args.kwargs
    context.assert_not_called()
    market.assert_not_called()


def test_explicit_draft_research_keeps_separate_scoped_reader(monkeypatch):
    from app.services import objective_qualification_scope as qualification

    planner = Mock(return_value={"contract": {"statement": "Increase sales next month"}, "plan": {"steps":[]}})
    context = object()
    monkeypatch.setattr(composer, "plan_objective", planner)
    monkeypatch.setattr(qualification, "planning_read_context", Mock(return_value=context))
    body = goals.ObjectiveRequest(statement="Increase sales next month")
    goals._objective_brief(body, object(), "org", "staging", SimpleNamespace(),
                           requester_id="requester", research_actor_id="requester")
    assert planner.call_args.kwargs["research_actor_id"] == "requester"
    assert planner.call_args.kwargs["planning_context"] is context
