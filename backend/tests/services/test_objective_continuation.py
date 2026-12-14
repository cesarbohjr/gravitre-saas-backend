"""Consent to unattended continuation: who may give it, what is stored, and what a forged record gets."""
import asyncio
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import goals
from app.services import objective_capability_composer as composer
from app.services import objective_continuation as continuation

ORG, ENV, ACTOR, GOAL = (str(UUID(int=i)) for i in (1, 2, 3, 4))


def _path(row, col):
    """PostgREST-style column: ``a->b->>c`` reads row["a"]["b"]["c"]."""
    node = row
    for part in col.replace("->>", "->").split("->"):
        node = node.get(part) if isinstance(node, dict) else None
    return node


class _Rows:
    def __init__(self, rows): self.rows, self.filters = rows, {}
    def select(self, *_): return self
    def limit(self, *_): return self
    def eq(self, col, val):
        self.filters[col] = val
        return self
    def execute(self):
        return SimpleNamespace(data=[r for r in self.rows if all(_path(r, k) == v for k, v in self.filters.items())])


_APP_AUDITS: list = []


def _app(monkeypatch, role, saved, scheduled, blockers=(), brief=None):
    members = [{"org_id": ORG, "user_id": ACTOR, "role": role}] if role else []
    client = SimpleNamespace(table=lambda t: _Rows(members if t == "organization_members" else []))
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: client)
    monkeypatch.setattr(goals, "_objective_brief",
                        lambda *_a, **_k: brief if brief is not None else {"plan": {"id": "p"}, "contract": {}})
    monkeypatch.setattr("app.services.objective_execution_scope.active_environment_id", lambda *_: ENV)

    def save(_client, org, brief, *, status, continuation=None):
        saved.append({"org": org, "status": status, "continuation": continuation, "contract": dict(brief["contract"])})
        return {"objectiveId": GOAL}
    monkeypatch.setattr(composer, "save_objective", save)

    async def continue_objective(*args, **kwargs):
        scheduled.append((args, kwargs))
    monkeypatch.setattr(continuation, "continue_objective", continue_objective)
    _APP_AUDITS[:] = []
    monkeypatch.setattr(continuation, "consent_audit", lambda *a: _APP_AUDITS.append(a))
    if brief is None:
        monkeypatch.setattr(continuation, "auto_confirm_blockers", lambda *_a, **_k: list(blockers))
        monkeypatch.setattr(continuation, "continuation_blockers", lambda *_a, **_k: list(blockers))
    else:
        monkeypatch.setattr(continuation, "_start_refusal", lambda *_a, **_k: None)
        monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])
    app = FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides.update({
        goals.get_current_user: lambda: {"user_id": ACTOR}, goals.get_org_context: lambda: ORG,
        goals.get_environment_context: lambda: "synthetic", goals.get_settings: lambda: SimpleNamespace(),
    })
    return TestClient(app)


def test_confirmed_member_consent_is_stored_and_continues_by_event(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled).post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "definitionConfirmed": True, "continuation": "unattended"})
    assert response.status_code == 200, response.text
    record, = saved
    assert record["status"] == "active"
    assert {k: record["continuation"][k] for k in ("mode", "actorId", "environmentId")} == {
        "mode": continuation.CONTINUATION_MODE, "actorId": ACTOR, "environmentId": ENV}
    assert response.json()["continuation"]["mode"] == continuation.CONTINUATION_MODE
    (args, kwargs), = scheduled
    assert args[2:] == (ORG, GOAL) and kwargs["trigger"] == "event"


def test_without_consent_nothing_is_stored_or_scheduled(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled).post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "definitionConfirmed": True})
    assert response.status_code == 200
    assert saved[0]["continuation"] is None and scheduled == []


def test_unambiguous_intake_is_confirmed_and_continued_without_the_member(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled).post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "continuation": "unattended"})
    assert response.status_code == 200
    assert saved[0]["status"] == "active" and saved[0]["contract"]["definitionConfirmed"] is True
    assert saved[0]["continuation"]["actorId"] == ACTOR and len(scheduled) == 1
    assert response.json()["continuation"]["state"] == "continuing"


def test_ambiguous_intake_stays_a_draft_and_asks(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled, blockers=["period_not_resolved"]).post(
        "/api/goals/objectives", json={"statement": "Increase sales", "continuation": "unattended"})
    assert response.status_code == 200
    assert saved[0]["status"] == "draft" and saved[0]["continuation"] is None and scheduled == []
    assert "definitionConfirmed" not in saved[0]["contract"]
    assert response.json()["continuation"] == {"state": "needs_confirmation", "reasons": ["period_not_resolved"]}


@pytest.mark.parametrize("role", ["viewer", None, "billing"])
def test_only_an_executing_member_may_consent(monkeypatch, role):
    saved, scheduled = [], []
    response = _app(monkeypatch, role, saved, scheduled).post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "definitionConfirmed": True, "continuation": "unattended"})
    assert response.status_code == 403
    assert saved == [] and scheduled == []


def test_unknown_continuation_mode_is_rejected(monkeypatch):
    saved, scheduled = [], []
    response = _app(monkeypatch, "admin", saved, scheduled).post("/api/goals/objectives", json={
        "statement": "x" * 10, "definitionConfirmed": True, "continuation": "autonomous_writes"})
    assert response.status_code == 422 and saved == []


# --- the stored record ----------------------------------------------------------

def _goal(**consent):
    record = {**continuation.consent_record(ACTOR, ENV), **consent}
    return {"success_metrics": {"contract": {"environmentId": ENV}, "continuation": record}}


def test_valid_record_is_consent():
    assert continuation._consent(_goal())["actorId"] == ACTOR


@pytest.mark.parametrize("forged", [{"mode": "unattended_writes"}, {"actorId": ""}, {"environmentId": str(UUID(int=9))}])
def test_altered_record_is_not_consent(forged):
    assert continuation._consent(_goal(**forged)) is None


def test_member_role_ignores_duplicates_and_absence():
    rows = [{"org_id": ORG, "user_id": ACTOR, "role": "Admin "}]
    client = SimpleNamespace(table=lambda _t: _Rows(rows))
    assert continuation.member_role(client, ORG, ACTOR) == "admin"
    assert continuation.member_role(SimpleNamespace(table=lambda _t: _Rows(rows * 2)), ORG, ACTOR) is None
    assert continuation.member_role(SimpleNamespace(table=lambda _t: _Rows([])), ORG, ACTOR) is None


def test_continuation_never_raises_and_records_failure(monkeypatch):
    recorded = []
    goal = {"status": "active", "plan": {"id": "p"}, **_goal()}
    monkeypatch.setattr(composer, "load_objective", lambda *_: goal)
    monkeypatch.setattr(continuation, "member_role", lambda *_: "member")
    monkeypatch.setattr(continuation, "_environment_name", lambda *_: "synthetic")
    monkeypatch.setattr("app.services.objective_execution_scope.active_environment_id", lambda *_: ENV)

    async def boom(*_a, **_k):
        raise RuntimeError("down")
    monkeypatch.setattr(goals, "execute_objective", boom)
    monkeypatch.setattr(continuation, "_record", lambda *a: recorded.append(a[-1]))
    result = asyncio.run(continuation.continue_objective(None, None, ORG, GOAL, trigger="schedule"))
    assert result["outcome"] == "failed" and recorded == [result]


def test_continuation_acts_only_as_the_consenting_member_with_their_current_role(monkeypatch):
    calls = []
    goal = {"status": "active", "plan": {"id": "p"}, **_goal()}
    monkeypatch.setattr(composer, "load_objective", lambda *_: goal)
    monkeypatch.setattr(continuation, "member_role", lambda *_: "member")
    monkeypatch.setattr(continuation, "_environment_name", lambda *_: "synthetic")
    monkeypatch.setattr("app.services.objective_execution_scope.active_environment_id", lambda *_: ENV)

    async def execute(objective_id, **kwargs):
        calls.append((objective_id, kwargs))
        return {"started": ["p1"], "steps": [{"playKey": "p1", "state": "started", "runStatus": "awaiting_approval"}]}
    monkeypatch.setattr(goals, "execute_objective", execute)
    monkeypatch.setattr(continuation, "_record", lambda *_a: None)
    result = asyncio.run(continuation.continue_objective(None, "s", ORG, GOAL, trigger="event"))
    (objective_id, kwargs), = calls
    assert objective_id == GOAL and kwargs["member"] == ({"user_id": ACTOR}, ORG, "member")
    assert kwargs["environment_name"] == "synthetic" and kwargs["idempotency_key"] is None and kwargs["body"] is None
    assert result["outcome"] == "started"
    assert result["steps"] == [{"playKey": "p1", "state": "started", "runStatus": "awaiting_approval"}]


# --- auto-confirm conditions ----------------------------------------------------

class _Blocks:
    def __init__(self, vendor, action="*"): self.vendor, self.action = vendor, action


def _brief(**over):
    brief = {
        "contract": {"status": "proposed", "metricKey": "won_revenue", "alternatives": [], "sourceSystem": "hubspot",
                     "target": {"period": "month"}, "baseline": {"value": 1200.0, "status": "ok"}},
        "_context": {"connected": ["hubspot"], "blocks": [],
                     "playInstallations": {"pipeline-progression": {"id": "i1", "operating_mode": "ACT WITH APPROVAL"}}},
        "plan": {"steps": [{"playKey": "pipeline-progression", "name": "Pipeline", "status": "ready"}]},
    }
    for path, value in over.items():
        node = brief
        *parents, leaf = path.split(".")
        for part in parents:
            node = node[part]
        node[leaf] = value
    return brief


@pytest.fixture(autouse=True)
def _linked(monkeypatch):
    monkeypatch.setattr(continuation, "_start_refusal", lambda *_a, **_k: None)
    monkeypatch.setattr(continuation, "_evidence_unguarded", lambda *_a, **_k: False)
    monkeypatch.setattr("app.services.capability_availability.load_blocks", lambda *_a, **_k: [])


def _blockers(brief, statement="Increase sales next month", period=None, metric_key=None, active=()):
    client = SimpleNamespace(table=lambda _t: _Rows(list(active)))
    return continuation.auto_confirm_blockers(client, ORG, ENV, brief, statement=statement,
                                              period=period, metric_key=metric_key)


def _active(env=ENV, metric="won_revenue", period="month"):
    return {"org_id": ORG, "category": composer.GOAL_CATEGORY, "status": "active", "success_metrics": {
        "contract": {"environmentId": env, "metricKey": metric, "target": {"period": period}}}}


def test_all_conditions_met_confirms():
    assert _blockers(_brief()) == []


@pytest.mark.parametrize(("over", "kwargs", "reason"), [
    ({"contract.status": "needs_metric"}, {}, "metric_not_uniquely_resolved"),
    ({"contract.alternatives": [{"metricKey": "qualified_pipeline_value"}]}, {}, "metric_not_uniquely_resolved"),
    # Finding 6: a client-named metric still has to be the only candidate.
    ({"contract.alternatives": [{"metricKey": "x"}]}, {"metric_key": "won_revenue"}, "metric_not_uniquely_resolved"),
    ({}, {"statement": "Increase sales"}, "period_not_resolved"),
    ({"_context.connected": []}, {}, "metric_source_not_readable"),
    ({"_context.blocks": [_Blocks("hubspot")]}, {}, "metric_source_not_readable"),
    # Finding 3: a per-action block on a read, or on an unclassified action, makes the source unreadable.
    ({"_context.blocks": [_Blocks("hubspot", "hubspot.deals.list")]}, {}, "metric_source_not_readable"),
    ({"_context.blocks": [_Blocks("hubspot", "hubspot.unknown.thing")]}, {}, "metric_source_not_readable"),
    ({"contract.sourceSystem": None}, {}, "metric_source_not_readable"),
    ({"_context.playInstallations": {"pipeline-progression": {"id": "i1", "operating_mode": "OBSERVE"}}}, {},
     "no_play_in_act_mode"),
    ({"_context.playInstallations": {}}, {}, "no_play_in_act_mode"),
])
def test_each_unmet_condition_keeps_the_draft(over, kwargs, reason):
    assert reason in _blockers(_brief(**over), **kwargs)


@pytest.mark.parametrize("baseline", [
    {"value": None, "status": "insufficient_data"},
    {"value": 5.0, "status": "insufficient_data"},
    {"value": None, "status": "not_defined"},
    {"value": None, "status": "no_verified_evidence", "verifiedResultCount": 0},
])
def test_a_missing_ledger_baseline_no_longer_blocks_auto_confirm(baseline):
    # Owner decision 2 with Nexus's conditions: the run reads its own evidence before any write,
    # and the objective records its basis; no ledger baseline is required.
    assert _blockers(_brief(**{"contract.baseline": baseline})) == []


def test_a_workflow_that_could_write_before_its_evidence_read_blocks_auto_confirm(monkeypatch):
    monkeypatch.setattr(continuation, "_evidence_unguarded", lambda *_a, **_k: True)
    assert "evidence_read_not_before_write" in _blockers(_brief())


def test_a_block_on_a_write_action_leaves_the_source_readable():
    assert _blockers(_brief(**{"_context.blocks": [_Blocks("hubspot", "hubspot.deals.update")]})) == []
    assert _blockers(_brief(**{"_context.blocks": [_Blocks("salesforce")]})) == []


def test_explicit_period_counts_as_resolved():
    assert _blockers(_brief(), statement="Increase sales", period="month") == []


def test_a_runnable_step_the_play_run_would_refuse_blocks_consent(monkeypatch):
    # Integration G3-2 diagnostic / Nexus 9: runnable is not startable.
    monkeypatch.setattr(continuation, "_start_refusal", lambda *_a, **_k: "play_not_startable")
    assert "play_not_startable" in _blockers(_brief())


def _no_inputs(monkeypatch, parameters=None):
    monkeypatch.setattr("app.workflows.definition_resolver.resolve_executable_definition",
                        lambda _c, _o, _w, definition, _e: definition)
    monkeypatch.setattr("app.services.vertical_workflow_helper.enrich_vertical_workflow_parameters",
                        lambda *_a, **_k: dict(parameters or {}))


def _startable_preflight(monkeypatch, definition):
    from app.routers import plays

    monkeypatch.undo()
    for name, value in {
        "connected_vendors": lambda *_: {"hubspot"}, "_observed_signals": lambda *_: set(),
        "resolve_play_readiness": lambda *_a, **_k: SimpleNamespace(act_with_approval_ready=True),
        "list_play_workflow_bindings": lambda *_: [{"workflowId": "w"}],
        "get_workflow_def": lambda *_: {"id": "w"}, "resolve_policy": lambda *_: (1, ["admin"]),
    }.items():
        monkeypatch.setattr(plays, name, value)
    monkeypatch.setattr("app.workflows.repository.get_active_workflow_version", lambda *_: {"definition": definition})
    _no_inputs(monkeypatch)
    request = {"playKey": "pipeline-progression"}
    context = {"playInstallations": {"pipeline-progression": {"id": "i1", "operating_mode": "ACT WITH APPROVAL"}}}
    return continuation._start_refusal(None, None, ORG, "synthetic", request, context)


NEEDS_DEAL = {"steps": [{"id": "update", "type": "invoke_tool",
                         "config": {"action": "hubspot.deals.update", "params": {"deal_id": "$deal_id"}}}]}


def test_a_workflow_that_needs_a_record_id_to_start_is_not_startable(monkeypatch):
    # Nexus HIGH (7669250998): an Objective run starts with no record ids, so _run_play
    # refuses with objective_inputs_required; consent must not be stored for it.
    assert _startable_preflight(monkeypatch, NEEDS_DEAL) == "play_inputs_required"


def test_a_workflow_that_reads_its_own_records_is_startable(monkeypatch):
    reads_first = {"steps": [{"id": "find", "type": "invoke_tool",
                              "config": {"action": "hubspot.deals.list", "params": {"limit": 25}}}]}
    assert _startable_preflight(monkeypatch, reads_first) is None


_READ = {"id": "find", "type": "invoke_tool",
         "config": {"action": "hubspot.deals.list", "params": {"limit": 25}, "require_records": True}}
_WRITE = {"id": "update", "type": "invoke_tool",
          "config": {"action": "hubspot.deals.update", "params": {"deal_id": "D-1", "properties": {"x": 1}}}}


@pytest.mark.parametrize(("steps", "guarded"), [
    ([_READ, _WRITE], True),
    ([_WRITE, _READ], False),                                                      # writes first
    ([{**_READ, "config": {**_READ["config"], "require_records": False}}, _WRITE], False),  # read never stops
    ([{"id": "post", "type": "slack_post_message", "config": {}}, _READ], False),  # external write first
    ([_READ], True),                                                               # nothing to write
])
def test_auto_confirm_needs_an_evidence_read_before_the_first_write(monkeypatch, steps, guarded):
    """The real Play preflight decides, on the Objective's own definition."""
    from app.routers import plays

    monkeypatch.undo()
    for name, value in {
        "connected_vendors": lambda *_: {"hubspot"}, "_observed_signals": lambda *_: set(),
        "resolve_play_readiness": lambda *_a, **_k: SimpleNamespace(act_with_approval_ready=True),
        "list_play_workflow_bindings": lambda *_: [{"workflowId": "w"}],
        "get_workflow_def": lambda *_: {"id": "w"}, "resolve_policy": lambda *_: (1, ["admin"]),
    }.items():
        monkeypatch.setattr(plays, name, value)
    monkeypatch.setattr("app.workflows.repository.get_active_workflow_version", lambda *_: {"definition": {"steps": steps}})
    _no_inputs(monkeypatch)
    assert continuation._evidence_unguarded(None, None, ORG, "synthetic", _brief()) is (not guarded)


def test_the_input_refusal_is_its_own_blocker(monkeypatch):
    monkeypatch.setattr(continuation, "_start_refusal", lambda *_a, **_k: "play_inputs_required")
    blockers = _blockers(_brief())
    assert "play_inputs_required" in blockers and "play_not_startable" not in blockers


@pytest.mark.parametrize(("refusal", "mode"), [
    ("no linked workflow", "ACT WITH APPROVAL"),
    ("act within policy", "ACT WITHIN POLICY"),
    ("not ready", "ACT WITH APPROVAL"),
    ("approvals below one", "ACT WITH APPROVAL"),
    ("no active definition", "ACT WITH APPROVAL"),
])
def test_startable_is_exactly_the_play_run_preflight(monkeypatch, refusal, mode):
    from app.routers import plays

    monkeypatch.undo()  # drop the autouse _startable stub
    ready = SimpleNamespace(act_with_approval_ready=refusal != "not ready")
    for name, value in {
        "connected_vendors": lambda *_: {"hubspot"}, "_observed_signals": lambda *_: set(),
        "resolve_play_readiness": lambda *_a, **_k: ready,
        "list_play_workflow_bindings": lambda *_: [] if refusal == "no linked workflow" else [{"workflowId": "w"}],
        "get_workflow_def": lambda *_: {"id": "w"},
        "resolve_policy": lambda *_: (0 if refusal == "approvals below one" else 1, ["admin"]),
    }.items():
        monkeypatch.setattr(plays, name, value)
    monkeypatch.setattr("app.workflows.repository.get_active_workflow_version", lambda *_: (
        None if refusal == "no active definition" else {"definition": {"steps": []}}))
    _no_inputs(monkeypatch)
    request = {"playKey": "pipeline-progression"}
    context = {"playInstallations": {"pipeline-progression": {"id": "i1", "operating_mode": mode}}}
    assert continuation._startable(None, None, ORG, "synthetic", request, context) is False
    # And the same preflight passes when nothing refuses.
    monkeypatch.setattr(plays, "resolve_play_readiness", lambda *_a, **_k: SimpleNamespace(act_with_approval_ready=True))
    monkeypatch.setattr(plays, "list_play_workflow_bindings", lambda *_: [{"workflowId": "w"}])
    monkeypatch.setattr(plays, "resolve_policy", lambda *_: (1, ["admin"]))
    monkeypatch.setattr("app.workflows.repository.get_active_workflow_version", lambda *_: {"definition": {"steps": []}})
    ok = {"playInstallations": {"pipeline-progression": {"id": "i1", "operating_mode": "ACT WITH APPROVAL"}}}
    assert continuation._startable(None, None, ORG, "synthetic", request, ok) is True


def test_a_failed_refusal_read_is_not_readable(monkeypatch):
    # Nexus 3: load_blocks swallowing an error must not read as "no refusals".
    def broken(*_a, strict=False, **_k):
        assert strict is True
        raise RuntimeError("down")
    monkeypatch.setattr("app.services.capability_availability.load_blocks", broken)
    assert "metric_source_not_readable" in _blockers(_brief())


def test_a_client_named_metric_absent_from_the_statement_is_not_intakes_resolution():
    # Nexus 6: "Improve things next month" names no metric; a metricKey from the client does not confirm.
    assert "metric_not_uniquely_resolved" in _blockers(_brief(), statement="Improve things next month",
                                                       metric_key="won_revenue")


def test_conflict_is_filtered_by_workspace_metric_and_period_in_the_query():
    assert "conflicting_active_objective" in _blockers(_brief(), active=[_active()])
    assert _blockers(_brief(), active=[_active(period="quarter"), _active(env=str(UUID(int=99))),
                                       _active(metric="qualified_pipeline_value")]) == []


def test_conflict_query_needs_no_scan_of_the_org():
    # Finding 2: the filters carry workspace, metric and period, and one row decides.
    seen = []

    class Recording(_Rows):
        def limit(self, n):
            seen.append(n)
            return self
    client = SimpleNamespace(table=lambda _t: Recording([_active()]))
    assert "conflicting_active_objective" in continuation.continuation_blockers(client, ORG, ENV, _brief())
    assert seen == [1]


# --- the route: every consent passes the continuation blockers (finding 1) -------

def _post(monkeypatch, brief, **body):
    saved, scheduled = [], []
    response = _app(monkeypatch, "member", saved, scheduled, brief=brief).post(
        "/api/goals/objectives", json={"statement": "Increase sales next month", "continuation": "unattended", **body})
    assert response.status_code == 200, response.text
    return response.json(), saved, scheduled


def _observe():
    return _brief(**{"_context.playInstallations": {
        "pipeline-progression": {"id": "i1", "operating_mode": "OBSERVE"}}})


def test_observe_mode_stays_exactly_as_today_through_the_route(monkeypatch):
    body, saved, scheduled = _post(monkeypatch, _observe())
    assert saved[0]["status"] == "draft" and saved[0]["continuation"] is None and scheduled == []
    assert "definitionConfirmed" not in saved[0]["contract"] and _APP_AUDITS == []
    assert body["continuation"] == {"state": "needs_confirmation", "reasons": ["no_play_in_act_mode"]}


def test_a_persons_confirmation_does_not_store_consent_in_observe(monkeypatch):
    body, saved, scheduled = _post(monkeypatch, _observe(), definitionConfirmed=True)
    assert saved[0]["status"] == "active" and saved[0]["continuation"] is None and scheduled == []
    assert body["continuation"] == {"state": "not_continuing", "reasons": ["no_play_in_act_mode"]}


def test_a_persons_confirmation_does_not_store_consent_over_a_conflict(monkeypatch):
    saved, scheduled = [], []
    app = _app(monkeypatch, "member", saved, scheduled, brief=_brief())
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: SimpleNamespace(table=lambda t: _Rows(
        [{"org_id": ORG, "user_id": ACTOR, "role": "member"}] if t == "organization_members" else [_active()])))
    response = app.post("/api/goals/objectives", json={
        "statement": "Increase sales next month", "continuation": "unattended", "definitionConfirmed": True})
    assert response.json()["continuation"] == {"state": "not_continuing", "reasons": ["conflicting_active_objective"]}
    assert saved[0]["continuation"] is None and scheduled == []


def test_act_mode_confirms_through_the_route_and_records_core_as_confirmer(monkeypatch):
    # Finding 4: Core is the definition confirmer; the member stays the consenting actor.
    body, saved, scheduled = _post(monkeypatch, _brief())
    record = saved[0]
    assert record["status"] == "active" and record["contract"]["definitionConfirmed"] is True
    assert record["contract"]["confirmedBy"] == continuation.CONFIRMED_BY_AUTO
    assert record["continuation"]["actorId"] == ACTOR
    assert record["continuation"]["definitionConfirmedBy"] == continuation.CONFIRMED_BY_AUTO
    (_c, org, actor, objective, consent), = _APP_AUDITS
    assert (org, actor, objective, consent["definitionConfirmedBy"]) == (ORG, ACTOR, GOAL, "auto")
    assert body["continuation"]["definitionConfirmedBy"] == "auto" and len(scheduled) == 1


def test_a_persons_confirmation_is_recorded_as_the_members(monkeypatch):
    _body, saved, _scheduled = _post(monkeypatch, _brief(), definitionConfirmed=True)
    assert saved[0]["contract"]["confirmedBy"] == continuation.CONFIRMED_BY_MEMBER
    assert saved[0]["continuation"]["definitionConfirmedBy"] == continuation.CONFIRMED_BY_MEMBER


def test_concurrent_consent_losing_the_unique_index_becomes_a_draft(monkeypatch):
    from postgrest.exceptions import APIError

    saved, scheduled = [], []
    app = _app(monkeypatch, "member", saved, scheduled, brief=_brief())
    calls = []

    def save(_client, org, brief, *, status, continuation=None):
        calls.append((status, continuation, dict(brief["contract"])))
        if continuation is not None:
            raise APIError({"code": "23505", "message":
                            f'duplicate key value violates unique constraint "{continuation_mod.CONTINUATION_UNIQUE_INDEX}"'})
        return {"objectiveId": GOAL}
    continuation_mod = continuation
    monkeypatch.setattr(composer, "save_objective", save)
    response = app.post("/api/goals/objectives", json={"statement": "Increase sales next month",
                                                       "continuation": "unattended"})
    assert response.json()["continuation"] == {"state": "needs_confirmation", "reasons": ["conflicting_active_objective"]}
    assert [c[:2] for c in calls][1] == ("draft", None) and "confirmedBy" not in calls[1][2]
    assert scheduled == [] and _APP_AUDITS == []


def test_an_unrelated_unique_violation_is_not_swallowed(monkeypatch):
    from postgrest.exceptions import APIError

    app = _app(monkeypatch, "member", [], [], brief=_brief())

    def save(*_a, **_k):
        raise APIError({"code": "23505", "message": "duplicate key value violates unique constraint goals_pkey"})
    monkeypatch.setattr(composer, "save_objective", save)
    with pytest.raises(APIError):
        app.post("/api/goals/objectives", json={"statement": "Increase sales next month", "continuation": "unattended"})


# --- continuation: one reviewer, visible refusals ---------------------------------

def _continue_with(monkeypatch, execute):
    goal = {"status": "active", "plan": {"id": "p"}, **_goal()}
    monkeypatch.setattr(composer, "load_objective", lambda *_: goal)
    monkeypatch.setattr(continuation, "member_role", lambda *_: "member")
    monkeypatch.setattr(continuation, "_environment_name", lambda *_: "synthetic")
    monkeypatch.setattr("app.services.objective_execution_scope.active_environment_id", lambda *_: ENV)
    monkeypatch.setattr(goals, "execute_objective", execute)
    monkeypatch.setattr(continuation, "_record", lambda *_a: None)


def test_event_and_schedule_use_the_same_reviewer(monkeypatch):
    # Finding 7.
    from app.services import pending_goal_recommendation as pending

    reviewers = []

    async def execute(_objective_id, **kwargs):
        reviewers.append(kwargs["reviewer"])
        return {"started": [], "steps": []}
    _continue_with(monkeypatch, execute)
    sentinel = object()
    monkeypatch.setattr(pending, "_PROCESS_REVIEWER", sentinel)
    asyncio.run(continuation.continue_objective(None, None, ORG, GOAL, trigger="event"))
    client = SimpleNamespace(table=lambda _t: _Rows([{"id": GOAL, "org_id": ORG, "category": composer.GOAL_CATEGORY,
                                                      "status": "active", **_goal()}]))
    asyncio.run(continuation.continue_due_objectives(client, None, ORG))
    assert reviewers == [sentinel, sentinel]


def test_a_refused_play_run_is_recorded_with_its_reason(monkeypatch):
    async def execute(_objective_id, **_kwargs):
        return {"started": [], "steps": [
            {"playKey": "pipeline-progression", "state": "not_started", "reason": "No workflows are linked to this Play"},
            {"playKey": "next", "state": "not_started"}]}
    _continue_with(monkeypatch, execute)
    result = asyncio.run(continuation.continue_objective(None, None, ORG, GOAL, trigger="event"))
    assert result["outcome"] == "not_started" and result["reason"] == "No workflows are linked to this Play"
    assert result["steps"][0]["reason"] == "No workflows are linked to this Play"
    assert result["definitionConfirmedBy"] == continuation.CONFIRMED_BY_MEMBER


def test_one_installed_reviewer_serves_the_request_path_too(monkeypatch):
    from app.services import pending_goal_recommendation as pending

    sentinel = object()
    monkeypatch.setattr(pending, "_PROCESS_REVIEWER", sentinel)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    assert pending.goal_recommendation_reviewer(request) is sentinel
    override = object()
    request.app.state.goal_recommendation_reviewer = override
    assert pending.goal_recommendation_reviewer(request) is override


def test_returning_the_objective_to_a_member_revokes_consent_and_records_why(monkeypatch):
    """Nexus condition 4: after an expired gate, nothing continues until a member confirms again."""
    updates, audits = [], []
    goal = {"id": GOAL, "success_metrics": {"contract": {"metricKey": "m"}, "continuation": {"actorId": ACTOR}}}
    monkeypatch.setattr(composer, "load_objective", lambda *_: goal)
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda *a: audits.append(a))

    class Table:
        def update(self, row):
            updates.append(row)
            return self

        def eq(self, *_a):
            return self

        def execute(self):
            return SimpleNamespace(data=[])

    client = SimpleNamespace(table=lambda _t: Table())
    continuation.return_objective_to_member(client, ORG, GOAL, run_id="run-1", reason="approval_gate_expired")
    assert updates[0]["success_metrics"] == {"contract": {"metricKey": "m"}}
    (_c, org, actor, action, _kind, objective, detail), = audits
    assert (org, actor, action, objective) == (ORG, ACTOR, "objective.returned_to_member", GOAL)
    assert detail == {"runId": "run-1", "reason": "approval_gate_expired", "consentRevoked": True}


# --- S2 G3-2 (#638 7678542657 / 7678553717): steps that need a caller-supplied record id ----

_MIXED = {
    "_context.playInstallations": {
        "pipeline-progression": {"id": "i1", "operating_mode": "ACT WITH APPROVAL"},
        "meeting-next-step-coach": {"id": "i2", "operating_mode": "ACT WITH APPROVAL"},
    },
    "plan.steps": [{"playKey": "pipeline-progression", "name": "Pipeline", "status": "ready"},
                   {"playKey": "meeting-next-step-coach", "name": "Coach", "status": "ready"}],
}


def _refusing(monkeypatch, needs_ids=(), refused=()):
    def refusal(*args, detail_out=None, **_k):
        key = args[4]["playKey"]
        if key in needs_ids:
            if detail_out is not None:
                detail_out.update(code="objective_inputs_required", missingInputs=["DEAL_ID"])
            return "play_inputs_required"
        return "play_not_startable" if key in refused else None
    monkeypatch.setattr(continuation, "_start_refusal", refusal)


def test_a_step_needing_a_record_id_does_not_block_the_steps_that_can_start(monkeypatch):
    _refusing(monkeypatch, needs_ids={"meeting-next-step-coach"})
    brief = _brief(**_MIXED)
    assert _blockers(brief) == []
    held = [s for s in brief["plan"]["steps"] if s.get("executionState")]
    assert [s["playKey"] for s in held] == ["meeting-next-step-coach"]
    assert held[0]["executionState"] == "needs_member_input"
    assert held[0]["executionReason"]["missingInputs"] == ["DEAL_ID"]


def test_a_plan_where_every_step_needs_a_record_id_stays_blocked(monkeypatch):
    _refusing(monkeypatch, needs_ids={"pipeline-progression", "meeting-next-step-coach"})
    assert "play_inputs_required" in _blockers(_brief(**_MIXED))


def test_any_other_refusal_still_blocks_a_mixed_plan(monkeypatch):
    _refusing(monkeypatch, needs_ids={"meeting-next-step-coach"}, refused={"pipeline-progression"})
    blockers = _blockers(_brief(**_MIXED))
    assert "play_not_startable" in blockers


def test_execute_starts_the_startable_steps_and_sets_aside_the_id_step(monkeypatch):
    import asyncio

    from app.routers import goals, plays
    from app.services import objective_execution_scope as scope

    _refusing(monkeypatch, needs_ids={"meeting-next-step-coach"})
    brief = _brief(**_MIXED)
    goal = {"id": "obj-1", "plan": {"id": "rev-1", "proposed_steps": brief["plan"]["steps"]},
            "success_metrics": {}}
    ran = []

    async def run_play(key, body, **_k):
        ran.append(key)
        return {"status": "running", "executionAuthority": "canonical_workflow_runtime",
                "playRunId": f"pr-{key}", "workflowRuns": [{"runId": f"run-{key}"}]}

    from unittest.mock import MagicMock

    monkeypatch.setattr(goals, "shared_service_client", lambda *_: MagicMock())
    monkeypatch.setattr(composer, "load_objective", lambda *_: goal)
    monkeypatch.setattr(composer, "org_context", lambda *_a, **_k: {"playInstallations": brief["_context"]["playInstallations"]})
    monkeypatch.setattr(scope, "objective_environment_id", lambda *_: ENV)
    monkeypatch.setattr(scope, "objective_claims", lambda **k: [SimpleNamespace(revision="rev-1") for _ in k["requests"]])
    monkeypatch.setattr(plays, "_run_play", run_play)
    result = asyncio.run(goals.execute_objective("obj-1", member=({"user_id": "u"}, ORG, "member"),
                                                 environment_name="e", settings=None))
    assert ran == ["pipeline-progression"] and result["started"] == ["pipeline-progression"]
    states = {s["playKey"]: s["state"] for s in result["steps"]}
    assert states == {"pipeline-progression": "started", "meeting-next-step-coach": "needs_member_input"}


def test_a_direct_start_of_a_play_needing_a_record_id_is_still_refused(monkeypatch):
    """The start refusal is unchanged: the Play run's own preflight (what _run_play applies to a direct
    start) still refuses; only the Objective plan sets the step aside."""
    assert _startable_preflight(monkeypatch, NEEDS_DEAL) == "play_inputs_required"
