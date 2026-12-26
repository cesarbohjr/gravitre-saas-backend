from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.services import objective_approved_research as research
from app.services import objective_capability_composer as composer
from app.services import objective_public_research as market
from app.services import objective_governed_research as governed
from app.workflows import audit


ORG, WORKSPACE, RUN, REQUESTER, REVIEWER, GOAL, REVISION, PLAY_RUN = (str(UUID(int=i)) for i in range(1, 9))
PLAY = "fixture-play"


def _subset(actual, wanted):
    return (isinstance(actual, dict) and all(_subset(actual.get(key), value) for key, value in wanted.items())
            if isinstance(wanted, dict) else actual == wanted)


class Query:
    def __init__(self, rows):
        self.rows = list(rows)

    def select(self, fields):
        return self

    def eq(self, field, value):
        self.rows = [row for row in self.rows if row.get(field) == value]
        return self

    def contains(self, field, value):
        self.rows = [row for row in self.rows if _subset(row.get(field), value)]
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows)


@pytest.fixture()
def approval_world(monkeypatch):
    contract = {"statement": "Raise throughput next month", "metricKey": "tickets_resolved",
                "environmentId": WORKSPACE, "target": {"period": "month"}}
    goal = {"status": "active", "plan": {"id": REVISION, "estimated_impact": {"environmentId": WORKSPACE}},
            "success_metrics": {"contract": contract, "continuation": {
                "mode": "unattended_with_approval", "actorId": REQUESTER, "environmentId": WORKSPACE,
                "definitionConfirmedBy": "auto", "consentedAt": "2026-12-10T00:00:00+00:00",
            }}}
    rows = {
        "organization_members": [{"org_id": ORG, "user_id": REVIEWER, "role": "admin"}],
        "organizations": [{"id": ORG, "settings": {}}],
        "environments": [{"id": WORKSPACE, "org_id": ORG, "name": "staging", "is_active": True}],
        "workflow_runs": [{"id": RUN, "org_id": ORG, "environment": "staging", "environment_id": WORKSPACE,
                           "status": "running", "approval_status": "approved", "run_type": "execute",
                           "triggered_by": REQUESTER, "parameters": {"_core_objective_environment": WORKSPACE,
                               "play": {"objective_id": GOAL, "run_id": PLAY_RUN, "key": PLAY}}}],
        "run_approvals": [{"org_id": ORG, "run_id": RUN, "approver_id": REVIEWER, "status": "approved"}],
        "play_runs": [{"id": PLAY_RUN, "org_id": ORG, "play_key": PLAY, "created_by": REQUESTER,
                       "workflow_run_ids": [RUN], "metadata": {"objective_id": GOAL,
                           "execution_authority": "canonical_workflow_runtime", "objective_execution": {
                               "version": 1, "environment_id": WORKSPACE, "revision": REVISION,
                           }}}],
    }
    client = SimpleNamespace(table=lambda name: Query(rows[name]))
    calls, events = [], []
    monkeypatch.setattr(research, "planning_read_context", lambda *_: SimpleNamespace(planning_environment_id=WORKSPACE))
    monkeypatch.setattr(composer, "load_objective", lambda _client, org, goal_id: goal if (org, goal_id) == (ORG, GOAL) else None)
    monkeypatch.setattr(composer, "plan_objective", lambda *args, **kwargs: calls.append((args, kwargs)) or {
        "plan": {"sourceGrounding": {"status": "ok"}}, "findingRecommendations": [{"findingKey": "supported-source"}],
    })
    monkeypatch.setattr(market, "observe_market_context", lambda *_: {"sourceOfRecord": False})
    monkeypatch.setattr(audit, "write_audit_event", lambda *args, delivery_id: events.append(args) or bool(UUID(delivery_id)))
    return client, rows, goal, calls, events


def test_approved_goal_research_uses_shared_planner_and_keeps_revision(approval_world):
    client, _, goal, calls, events = approval_world
    before = deepcopy(goal)
    evidence = research.observe_approved_goal_research(client, object(), ORG, "staging", RUN, REVIEWER, object())
    assert evidence["objectiveId"] == GOAL and evidence["revisionId"] == REVISION
    assert evidence["findingRecommendations"] == [{"findingKey": "supported-source"}]
    assert len(calls) == 1 and calls[0][1]["planning_context"].planning_environment_id == WORKSPACE
    assert events[0][2:] == (REVIEWER, "objective.approved_research", "workflow_run", RUN, evidence)
    assert goal == before
    assert "set_aside" not in calls[0][1]


def test_approved_goal_research_passes_the_stored_set_aside_record(approval_world):
    client, _, goal, calls, _ = approval_world
    record = {"play-a": {"review": {"disposition": "defer_failed_supporting_approach"}, "failedResultIds": ["r1"]}}
    goal["plan"].setdefault("estimated_impact", {})["setAside"] = record
    assert research.observe_approved_goal_research(client, object(), ORG, "staging", RUN, REVIEWER, object())
    assert calls[0][1]["set_aside"] == record


@pytest.mark.parametrize("table, field, value", [
    ("workflow_runs", "status", "pending_approval"),
    ("workflow_runs", "environment_id", ORG),
    ("run_approvals", "approver_id", REQUESTER),
    ("play_runs", "workflow_run_ids", []),
])
def test_unproved_approval_or_scope_never_reads(approval_world, table, field, value):
    client, rows, _, calls, events = approval_world
    rows[table][0][field] = value
    assert research.observe_approved_goal_research(client, object(), ORG, "staging", RUN, REVIEWER, object()) is None
    assert calls == events == []


def _source_settings():
    return SimpleNamespace(app_env="test", supabase_url="http://127.0.0.1:54321",
                           objective_source_research_qualification_enabled=True,
                           objective_source_research_org_id=ORG, objective_source_research_environment_id=WORKSPACE)


def _revenue_goal(goal):
    goal["success_metrics"]["contract"].update({
        "statement": "Increase sales next month", "metricKey": "won_revenue",
        "sourceSystem": "hubspot", "verificationRecipe": "crm-deal-progress",
        "target": {"value": None, "window": {"kind": "dated", "timezone": "UTC", "start": "2027-01-01", "end": "2027-01-31"}},
    })


def test_source_research_is_post_approval_and_independent_of_market_fixture(approval_world, monkeypatch):
    client, _, goal, calls, events = approval_world
    _revenue_goal(goal)
    before = deepcopy(goal)
    source_calls = []
    monkeypatch.setattr(research, "planning_read_context", lambda *_: None)

    def read(client_arg, org, contract, env, settings, actor, *, now, authorization_check):
        assert client_arg is client and org == ORG and env == "staging" and actor == REQUESTER
        assert contract == before["success_metrics"]["contract"] and authorization_check()
        source_calls.append(contract)
        return {"status": "proposal", "sourceSystem": "hubspot", "environmentId": WORKSPACE,
                "evidenceFingerprint": "fixture", "target": {"value": "100"},
                "requiresConfirmation": True, "executionAuthorized": False}

    monkeypatch.setattr(governed, "research_objective", read)
    evidence = research.observe_approved_goal_research(client, _source_settings(), ORG, "staging", RUN, REVIEWER, None)
    assert len(source_calls) == 1 and calls == []
    assert evidence["targetResearch"]["evidenceFingerprint"] == "fixture"
    assert evidence["targetResearch"]["requiresConfirmation"] is True
    assert evidence["targetResearch"]["executionAuthorized"] is False
    assert evidence["targetProposal"] is None and evidence["marketResearch"]["status"] == "not_run"
    assert goal == before and events[0][-1] == evidence


@pytest.mark.parametrize("change", ["review_revoked", "reviewer_demoted", "role_removed", "run_cancelled",
                                    "revision_changed", "contract_changed", "scope_changed", "link_removed"])
def test_source_research_drops_evidence_if_run_fence_changes_mid_read(approval_world, monkeypatch, change):
    client, rows, goal, calls, events = approval_world
    _revenue_goal(goal)
    source_calls = []

    def read(*args, authorization_check, **kwargs):
        assert authorization_check()
        source_calls.append(True)
        if change == "review_revoked":
            rows["run_approvals"][0]["status"] = "rejected"
        elif change == "reviewer_demoted":
            rows["organization_members"][0]["role"] = "viewer"
        elif change == "role_removed":
            rows["organization_members"].clear()
        elif change == "run_cancelled":
            rows["workflow_runs"][0]["status"] = "cancelled"
        elif change == "revision_changed":
            goal["plan"]["id"] = ORG
        elif change == "contract_changed":
            goal["success_metrics"]["contract"]["target"]["value"] = 10
        elif change == "scope_changed":
            rows["environments"][0]["is_active"] = False
        else:
            rows["play_runs"][0]["workflow_run_ids"] = []
        assert not authorization_check()
        return {"status": "unknown", "reason": "research_scope_changed",
                "requiresConfirmation": True, "executionAuthorized": False}

    monkeypatch.setattr(governed, "research_objective", read)
    assert research.observe_approved_goal_research(client, _source_settings(), ORG, "staging", RUN, REVIEWER, None) is None
    assert source_calls == [True] and calls == events == []


@pytest.mark.parametrize("disabled", ["flag", "workspace", "org", "endpoint", "role", "approved", "target"])
def test_unqualified_source_never_reads(approval_world, monkeypatch, disabled):
    client, rows, goal, calls, events = approval_world
    _revenue_goal(goal)
    settings = _source_settings()
    if disabled == "flag":
        settings.objective_source_research_qualification_enabled = False
    elif disabled == "workspace":
        settings.objective_source_research_environment_id = ORG
    elif disabled == "org":
        settings.objective_source_research_org_id = WORKSPACE
    elif disabled == "endpoint":
        settings.supabase_url = "https://external.invalid"
    elif disabled == "role":
        rows["organization_members"][0]["role"] = "viewer"
    elif disabled == "approved":
        rows["workflow_runs"][0]["status"] = "pending_approval"
    else:
        goal["success_metrics"]["contract"]["target"]["value"] = 10

    monkeypatch.setattr(governed, "research_objective", lambda *a, **k: pytest.fail("unqualified provider read"))
    assert research.observe_approved_goal_research(client, settings, ORG, "staging", RUN, REVIEWER, None) is None
    assert calls == events == []


def test_unknown_source_and_audit_failure_never_become_target_confirmation(approval_world, monkeypatch):
    client, _, goal, calls, events = approval_world
    _revenue_goal(goal)
    before = deepcopy(goal)
    unknown = {"status": "unknown", "reason": "incomplete_source", "requiresConfirmation": True,
               "executionAuthorized": False}
    monkeypatch.setattr(governed, "research_objective", lambda *a, **k: unknown)
    evidence = research.observe_approved_goal_research(client, _source_settings(), ORG, "staging", RUN, REVIEWER, None)
    assert evidence["targetResearch"] == unknown and "target" not in evidence["targetResearch"]
    monkeypatch.setattr(audit, "write_audit_event", lambda *a, **k: False)
    assert research.observe_approved_goal_research(client, _source_settings(), ORG, "staging", RUN, REVIEWER, None) is None
    assert goal == before and not calls


@pytest.fixture()
def confirmation_world(approval_world, monkeypatch):
    from datetime import datetime, timezone
    from uuid import NAMESPACE_URL, uuid5
    from app.services import objective_in_run_confirmation as confirmation
    from app.workflows import repository

    client, rows, goal, _, _ = approval_world
    _revenue_goal(goal)
    contract = goal["success_metrics"]["contract"]
    contract.update(definitionSource="platform", unit="currency", direction="increase")
    proposal = {"status": "proposal", "metricKey": "won_revenue", "currency": "USD",
                "environmentId": WORKSPACE, "sourceSystem": "hubspot", "measurementRecipe": "crm-deal-progress",
                "evidenceFingerprint": "a" * 64,
                "target": {"value": "100.5", "start": "2027-01-01", "endExclusive": "2027-02-01"},
                "basis": "complete_observed_crm_census_not_objective_attribution",
                "method": "recover_previously_observed_level",
                "notAForecast": True, "requiresConfirmation": True, "executionAuthorized": False}
    rows["audit_events"] = [{"id": str(uuid5(NAMESPACE_URL, f"gravitre:objective-approved-research:v1:{ORG}:{RUN}")),
                             "org_id": ORG, "resource_type": "workflow_run", "resource_id": RUN,
                             "action": "objective.approved_research", "actor_id": REVIEWER,
                             "metadata": {"objectiveId": GOAL, "revisionId": REVISION,
                                          "environmentId": WORKSPACE, "targetResearch": proposal}}]
    run = rows["workflow_runs"][0]
    monkeypatch.setattr(repository, "get_run_with_steps", lambda *args: deepcopy(run))
    monkeypatch.setattr(confirmation, "_now", lambda: datetime(2026, 12, 16, tzinfo=timezone.utc))
    offer = confirmation.gate_offer(client, _source_settings(), ORG, "staging", RUN, run["parameters"], "review")
    assert offer["status"] == "proposal"
    run["status"] = "awaiting_approval"
    run["parameters"]["approval_context"] = {confirmation.KEY: offer}
    reads = []
    def recheck(*args, authorization_check, **kwargs):
        assert authorization_check()
        reads.append(True)
        return deepcopy(proposal)
    monkeypatch.setattr(governed, "research_objective", recheck)
    return client, rows, goal, run, offer, reads


def _confirm(world, selection, reviewer=REVIEWER):
    from app.services import objective_in_run_confirmation as confirmation
    client, _, _, run, offer, _ = world
    return confirmation.confirm_gate(client, _source_settings(), ORG, "staging", deepcopy(run),
                                     reviewer, "review", offer, selection)


def _selector(offer):
    return {"gateId": offer["gateId"], "evidenceFingerprint": offer["evidenceFingerprint"]}


def test_in_run_target_confirmation_is_exact_and_non_authorizing(confirmation_world):
    _, _, goal, run, offer, reads = confirmation_world
    before = deepcopy((goal, run))
    receipt = _confirm(confirmation_world, _selector(offer))
    assert receipt["target"]["value"] == 100.5
    assert receipt["executionAuthorized"] is False and receipt["parentRevisionId"] == REVISION
    assert receipt["runId"] == RUN and receipt["actorId"] == REVIEWER
    assert (goal, run) == before and reads == [True]


@pytest.mark.parametrize("bad_selection", [None, {"gateId": "wrong", "evidenceFingerprint": "a" * 64},
                                          {"gateId": "review", "evidenceFingerprint": "b" * 64}])
def test_in_run_target_requires_explicit_exact_selection(confirmation_world, bad_selection):
    from app.services.objective_research_confirmation import ResearchConfirmationBlocked
    with pytest.raises(ResearchConfirmationBlocked):
        _confirm(confirmation_world, bad_selection)
    assert confirmation_world[-1] == []


@pytest.mark.parametrize("change", ["requester", "demoted", "revision", "unlinked", "audit", "wrong_workspace"])
def test_in_run_target_refuses_changed_authority(confirmation_world, change):
    from app.services.objective_research_confirmation import ResearchConfirmationBlocked
    _, rows, goal, run, offer, reads = confirmation_world
    reviewer = REVIEWER
    if change == "requester":
        reviewer = REQUESTER
    elif change == "demoted":
        rows["organization_members"][0]["role"] = "viewer"
    elif change == "revision":
        goal["plan"]["id"] = ORG
    elif change == "unlinked":
        rows["play_runs"][0]["workflow_run_ids"] = []
    elif change == "audit":
        rows["audit_events"].clear()
    else:
        run["environment_id"] = ORG
    with pytest.raises(ResearchConfirmationBlocked):
        _confirm(confirmation_world, _selector(offer), reviewer)
    assert reads == []


def test_in_run_target_refuses_changed_source_or_cancel_during_recheck(confirmation_world, monkeypatch):
    from app.services.objective_research_confirmation import ResearchConfirmationBlocked
    _, rows, _, run, offer, _ = confirmation_world
    proposal = rows["audit_events"][0]["metadata"]["targetResearch"]
    monkeypatch.setattr(governed, "research_objective", lambda *a, **k: proposal | {"currency": "CAD"})
    with pytest.raises(ResearchConfirmationBlocked):
        _confirm(confirmation_world, _selector(offer))
    def cancelled(*a, authorization_check, **k):
        assert authorization_check()
        run["status"] = "cancelled"
        assert not authorization_check()
        return proposal
    monkeypatch.setattr(governed, "research_objective", cancelled)
    with pytest.raises(ResearchConfirmationBlocked):
        _confirm(confirmation_world, _selector(offer))


@pytest.mark.parametrize("case", ["verified", "supporting", "wrong_recipe", "foreign_source", "no_result", "not_terminal", "changed_contract", "ambiguous", "currency", "rpc_conflict"])
def test_in_run_target_settlement_waits_for_canonical_verified_decision(confirmation_world, monkeypatch, case):
    from app.services import objective_in_run_confirmation as confirmation, objective_performance_intelligence as performance
    from app.plays import outcomes
    from collections import Counter
    from datetime import datetime, timezone

    client, _, goal, run, offer, _ = confirmation_world
    receipt = _confirm(confirmation_world, _selector(offer))
    goal.update(id=GOAL, org_id=ORG)
    step_id, result_id = str(UUID(int=99)), str(UUID(int=100))
    run["steps"] = [{"id": step_id, "step_id": "review", "status": "completed",
                     "output_snapshot": {"approved": True, "decision": "approved", confirmation.KEY: receipt}}]
    run["status"] = "completed"
    decision = {"revisionId": REVISION, "metricKey": "won_revenue", "workflowRunId": RUN,
                "currency": "USD", "resultId": result_id, "recipeKey": "crm-deal-progress", "authorityAction": "hubspot.deals.create"}
    rows = [{"metadata": {"objective_id": GOAL, "metric_key": "won_revenue", "recipe_key": "crm-deal-progress"}}]
    decisions = [decision]
    if case == "supporting":
        decision.update(metricKey="opportunities_created", currency=None)
        rows[0]["metadata"]["metric_key"] = "opportunities_created"
    elif case == "wrong_recipe":
        decision["recipeKey"] = "different-recipe"
    elif case == "foreign_source":
        decision["authorityAction"] = "salesforce.opportunities.create"
    elif case == "no_result":
        decisions.clear()
    elif case == "not_terminal":
        run["status"] = "running"
    elif case == "changed_contract":
        receipt["confirmedContract"]["target"]["value"] = 999
    elif case == "ambiguous":
        decisions.append(decision | {"workflowRunId": str(UUID(int=101))})
    elif case == "currency":
        decision["currency"] = "CAD"
    monkeypatch.setattr(outcomes, "list_play_business_results", lambda *a, **kw: rows)
    monkeypatch.setattr(performance, "qualified_objective_decisions", lambda *a, **kw: (decisions, Counter()))
    calls = []
    def rpc(name, args):
        calls.append((name, args))
        data = None if case == "rpc_conflict" else {
            "status": "confirmed", "objectiveId": GOAL, "parentRevisionId": REVISION,
            "revisionId": str(UUID(int=102)), "executionAuthorized": False}
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=data))
    client.rpc = rpc
    before = deepcopy(goal)
    assert confirmation.settle_confirmed_target(client, _source_settings(), ORG, "staging", goal,
        now=datetime(2026, 12, 20, tzinfo=timezone.utc)) is (case in ("verified", "supporting"))
    assert goal == before
    if case in ("verified", "supporting", "rpc_conflict"):
        assert len(calls) == 1 and calls[0][0] == "settle_objective_in_run_target"
        assert calls[0][1]["p_gate_step"] == step_id and calls[0][1]["p_result"] == result_id
        assert calls[0][1]["p_expected_metrics"] == before["success_metrics"]
    else:
        assert calls == []


@pytest.mark.parametrize("case", ["approved", "changed_role", "wrong_readback"])
def test_target_receipt_rechecks_after_resume_claim(confirmation_world, monkeypatch, case):
    from app.services import objective_in_run_confirmation as confirmation
    from app.services.objective_research_confirmation import ResearchConfirmationBlocked
    client, rows, _, run, offer, _ = confirmation_world
    receipt = _confirm(confirmation_world, _selector(offer))
    run["status"] = "running"
    if case == "changed_role":
        rows["organization_members"][0]["role"] = "viewer"
    def write(_client, org, actor, action, resource_type, run_id, metadata, *, delivery_id):
        rows["audit_events"].append({"id": delivery_id, "org_id": org, "actor_id": actor,
            "action": action, "resource_type": resource_type, "resource_id": run_id,
            "metadata": metadata if case != "wrong_readback" else {**metadata, "evidenceFingerprint": "b"*64}})
        return True
    monkeypatch.setattr(audit, "write_audit_event", write)
    def call():
        return confirmation.record_gate_confirmation(client, _source_settings(), ORG, "staging",
                                                     REVIEWER, RUN, receipt)
    if case == "approved":
        assert call() is None
    else:
        with pytest.raises(ResearchConfirmationBlocked):
            call()
