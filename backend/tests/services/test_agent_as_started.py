"""A run that waited goes on with the agent settings it started with, and with no more access than then or now."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.operators.react_engine import resolve_permitted_tools
from app.services import agent_as_started as started, agent_guardrail_limits as limits, agent_tool_permissions as permissions, training_service
from app.services.agent_knowledge_assignment_service import AgentKnowledgeAssignmentService
from app.services.tool_registry import get_tool_registry
from tests.services.fake_supabase_db import FakeSupabaseDB

ORG, AGENT, RUN = ("00000000-0000-4000-8000-00000000000" + n for n in "123")


def _then(**changes) -> dict:
    return {"name": "Ana's helper", "purpose": "Old purpose", "role": "analyst", "model": "old-model", "systems": ["HubSpot", "Slack"],
            "config": {"system_prompt": "Old prompt"}, "capabilities": [], "guardrails": [], "voice_profile": None, "department": "sales",
            "trained_model_id": None, "tool_permissions": [{"connector_type": "hubspot", "scopes": ["hubspot:*"]}], "knowledge": [], **changes}


def _now(**changes) -> dict:
    return {"id": AGENT, "org_id": ORG, "status": "active", **{k: v for k, v in _then().items() if k not in ("tool_permissions", "knowledge")}, **changes}


def _saved(then: dict | None = None, instructions: list | None = None) -> dict:
    return {"agents": {AGENT: then or _then()}, "instructions": instructions or []}


def test_instructions_and_model_are_the_ones_it_started_with():
    agent = started.as_started(_now(name="New", purpose="New purpose", model="new-model", department="hr",
                                    config={"system_prompt": "New prompt", "knowledge_packs": ["new"]}), _saved())
    assert (agent["name"], agent["purpose"], agent["model"], agent["department"]) == ("Ana's helper", "Old purpose", "old-model", "sales")
    assert agent["config"]["system_prompt"] == "Old prompt" and "knowledge_packs" not in agent["config"]
    assert agent["status"] == "active"  # Whether it may still work is asked now.


@pytest.mark.parametrize("now, then, allowed", [
    ({"systems": ["HubSpot", "Slack", "Gmail"]}, {}, {"hubspot", "slack", "platform"}),  # Added since: not gained.
    ({"systems": ["HubSpot"]}, {}, {"hubspot", "platform"}),  # Taken away since: gone.
    ({"systems": []}, {}, {"hubspot", "slack", "platform"}),  # Opened to everything since: not gained.
    ({"systems": ["HubSpot"]}, {"systems": []}, {"hubspot", "platform"}),  # Everything then, one app now.
    ({"config": {"permitted_tools": ["hubspot_create_deal"]}}, {}, {"hubspot_create_deal"}),
    ({"config": {"tools": ["hubspot"]}}, {"config": {"tools": ["hubspot_create_deal"]}}, {"hubspot_create_deal"}),
])
def test_tools_are_what_it_had_then_and_still_has(now, then, allowed):
    assert set(resolve_permitted_tools(started.as_started(_now(**now), _saved(_then(**then))))) == allowed


def test_tools_with_nothing_in_common_allow_nothing():
    agent = started.as_started(_now(config={"tools": ["gmail"]}), _saved(_then(config={"tools": ["slack"]})))
    allowed = resolve_permitted_tools(agent)
    assert allowed and not get_tool_registry().get_tools_for_agent(allowed, ["gmail", "slack", "hubspot"])


def test_an_agent_the_run_has_no_record_of_stops_the_step():
    with pytest.raises(started.AgentSettingsUnknown, match="Start the workflow again"):
        started.as_started({**_now(), "id": RUN}, _saved())


def _call(monkeypatch, now: list[dict], then: list[dict], action: str = "hubspot.contacts.list", kind: str = "hubspot") -> None:
    monkeypatch.setattr(permissions, "list_agent_tool_permissions", lambda *_: now)
    agent = started.as_started(_now(), _saved(_then(tool_permissions=then)))
    with started.working_as_started(agent):
        permissions.assert_agent_tool_permission(SimpleNamespace(client=None, org_id=ORG, agent_id=AGENT), action, None, kind)


def test_a_tool_call_needs_permission_then_and_now(monkeypatch):
    hubspot = [{"connector_type": "hubspot", "scopes": ["hubspot:*"]}]
    _call(monkeypatch, hubspot, hubspot)
    for now, then in ((hubspot, []), ([], hubspot), (hubspot, [{"connector_type": "slack", "scopes": ["slack:*"]}])):
        with pytest.raises(permissions.ToolPermissionDeniedError):
            _call(monkeypatch, now, then)
    monkeypatch.setattr(permissions, "list_agent_tool_permissions", lambda *_: hubspot)
    permissions.assert_agent_tool_permission(SimpleNamespace(client=None, org_id=ORG, agent_id=AGENT), "hubspot.contacts.list", None, "hubspot")  # Outside the step.


def test_another_agent_or_workspace_isnt_held_to_this_ones_record():
    with started.working_as_started(started.as_started(_now(), _saved())):
        assert started.permissions_at_start(ORG, AGENT) and started.permissions_at_start(ORG, RUN) is None and started.permissions_at_start(RUN, AGENT) is None
    assert started.permissions_at_start(ORG, AGENT) is None


@pytest.mark.parametrize("now, then", [({"guardrails": []}, {"guardrails": ["env-restrict"]}), ({"guardrails": ["env-restrict"]}, {"guardrails": []})])
def test_a_limit_lifted_or_added_since_still_holds(monkeypatch, now, then):
    monkeypatch.setattr(limits, "load_agent_limits", lambda *_: limits.resolve_agent_limits(_now(**now)))
    seen = []
    monkeypatch.setattr(limits, "check_agent_limits", lambda found, **_: seen.append(found))
    agent = started.as_started(_now(**now), _saved(_then(**then)))
    assert agent["guardrails"] == ["env-restrict"]
    with started.working_as_started(agent):
        limits.enforce_agent_guardrail_limits(SimpleNamespace(client=None, org_id=ORG, agent_id=AGENT), "hubspot.contacts.update")
    assert seen[0].live_read_only


def test_the_lower_hourly_limit_wins():
    both = limits._stricter(limits.AgentLimits(50), limits.AgentLimits(20)), limits._stricter(limits.AgentLimits(), limits.AgentLimits(20))
    assert [found.max_actions_per_hour for found in both] == [20, 20]


def _line(n: int, content: str, kind: str = "guidance", **more) -> dict:
    return {"id": str(n), "name": f"N{n}", "content": content, "kind": kind, "agent_id": None, "department": None, **more}


def test_guidance_is_as_it_was_and_guardrails_only_add_up(monkeypatch):
    then = [_line(1, "Old guidance"), _line(2, "Removed guardrail", "guardrail"), _line(3, "For hr", department="hr"), _line(4, "Edited", "guardrail")]
    monkeypatch.setattr(training_service, "_select_instructions", lambda *a, **k: [
        _line(1, "New guidance"), _line(5, "Brand new"), _line(6, "New guardrail", "guardrail"), _line(4, "Edited since", "guardrail")])
    agent = started.as_started(_now(), _saved(instructions=then))
    said = training_service.load_active_instruction_texts(None, ORG, agent_id=AGENT, department="sales", started_with=agent)
    assert said == ["[Guardrail] N2: Removed guardrail", "[Guardrail] N4: Edited", "[Guardrail] N6: New guardrail", "[Guardrail] N4: Edited since", "N1: Old guidance"]
    assert "N1: New guidance" in training_service.load_active_instruction_texts(SimpleNamespace(), ORG, agent_id=AGENT)  # Everyone else gets today's.


def test_assigned_knowledge_is_as_it_was_less_what_was_unassigned(monkeypatch):
    row = lambda n: {"id": n, "agent_id": AGENT, "source_type": "folder", "source_id": n, "label": n}
    service = AgentKnowledgeAssignmentService.__new__(AgentKnowledgeAssignmentService)
    agent = started.as_started(_now(), _saved(_then(knowledge=[row("a"), row("b")])))
    for now, kept in (([row("b"), row("new")], ["b"]), ([row("new")], ["a", "b"])):
        monkeypatch.setattr(AgentKnowledgeAssignmentService, "_load_db_assignments", lambda *_, now=now: now)
        assert [r["id"] for r in service.assignments_as_started(None, ORG, agent)] == kept


class _Db:
    """Answers one table read per call, in order."""

    def __init__(self, *answers) -> None:
        self.answers, self.copied = list(answers), []

    def table(self, _name):
        return self

    select = eq = limit = lambda self, *a, **k: self

    def execute(self):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(data=answer)

    def rpc(self, name, arguments):
        self.copied.append((name, arguments["p_run"]))
        return SimpleNamespace(execute=lambda: None)


def test_a_run_from_before_copies_gets_one_the_first_time():
    db = _Db([], [{"id": RUN, "definition_snapshot": {}}], [_saved()])
    assert started.settings_at_start(db, ORG, RUN) == _saved() and db.copied == [("copy_workflow_run_agents", RUN)]


def test_without_the_database_change_it_works_as_before_and_any_other_fault_stops_it():
    missing = RuntimeError("relation \"public.workflow_run_agents\" does not exist")
    assert started.settings_at_start(_Db(missing), ORG, RUN) is None
    with pytest.raises(RuntimeError, match="timed out"):
        started.settings_at_start(_Db(RuntimeError("timed out")), ORG, RUN)
    agent = _now()
    assert started.as_started(agent, None) is agent


@pytest.mark.parametrize(("then", "now"), [("hubspot_deals_update", "hubspot_deals_update_stage"), ("email_send", "email_send_template"), ("notion_search", "notion_search_files")])
def test_a_tool_whose_name_starts_like_one_it_had_isnt_gained(then, now):
    registry = get_tool_registry()
    for a, b in ((then, now), (now, then)):
        agent = started.as_started(_now(config={"tools": [b]}), _saved(_then(config={"tools": [a]})))
        assert registry.get_spec(a) and not registry._permitted(registry.get_spec(b), resolve_permitted_tools(agent))


def test_an_app_and_one_of_its_tools_meet_on_the_tool():
    agent = started.as_started(_now(config={"tools": ["google_analytics_reports_run"]}), _saved(_then(config={"tools": ["google_analytics"]})))
    assert resolve_permitted_tools(agent) == ["google_analytics_reports_run"]


def test_a_pack_taken_away_is_gone_even_when_nothing_else_is_assigned():
    had = [{"id": "p", "source_type": "knowledge_pack"}, {"id": "f", "source_type": "folder"}]
    assert [row["id"] for row in started.knowledge_at_start({"knowledge": had}, [])] == ["f"]


# ---- Through the step itself

HELPER, OFF = "00000000-0000-4000-8000-00000000000a", "00000000-0000-4000-8000-00000000000b"
SLACK = {"connector_type": "slack", "scopes": ["slack:*"]}


def _world(**tables) -> FakeSupabaseDB:
    """Two agents that had HubSpot when the run started. Since then both were rewritten and given Slack."""
    grants = [{"org_id": ORG, "agent_id": a, **row} for a in (AGENT, HELPER) for row in (_then()["tool_permissions"][0], SLACK)]
    rows = [{**_now(purpose="New purpose", model="new"), "id": a} for a in (AGENT, HELPER)]
    copy = {"run_id": RUN, "org_id": ORG, "agents": {AGENT: _then(), HELPER: _then(purpose="Helper's old")}, "instructions": [_line(1, "Old guidance")]}
    db = FakeSupabaseDB(range_filters=True)
    db.tables.update({"agents": rows, "agent_tool_permissions": grants, "workflow_run_agents": [copy],
                           "custom_instructions": [{**_line(1, "New guidance"), "org_id": ORG, "is_active": True}], **tables})
    return db


def _may(db, agent: str, app: str) -> bool:
    try:
        permissions.assert_agent_tool_permission(SimpleNamespace(client=db, org_id=ORG, agent_id=agent), f"{app}.messages.list", None, app)
    except permissions.ToolPermissionDeniedError:
        return False
    return True


@pytest.fixture
def step(monkeypatch):
    """Runs a real agent step. Only the model's own work is replaced: it says what the agent was and what it may do."""
    from app.operators import agent_intelligence
    from app.services import handoff_service as hs

    def run(db, *, hands_on=None, **metadata):
        seen = run.worked = []

        class Brain:
            async def execute_task(self, *, agent, client, **_k):
                seen.append((agent["purpose"], agent["model"], _may(db, agent["id"], "hubspot"), _may(db, agent["id"], "slack")))
                if hands_on and len(seen) == 1:
                    await hs.run_agent_task(None, org_id=ORG, agent=hs.get_agent(db, ORG, hands_on), task="more")
                return SimpleNamespace(to_handoff_dict=lambda: {"status": "completed", "summary": "done"})

        monkeypatch.setattr(agent_intelligence, "get_agent_intelligence", Brain)
        monkeypatch.setattr(hs, "get_supabase_client", lambda _s: db)
        monkeypatch.setattr(hs, "create_handoff", lambda *_a, **_k: {"id": "h"})
        monkeypatch.setattr(hs, "complete_handoff", lambda *_a, **_k: None)
        asyncio.run(hs.execute_agent_step_with_handoff(None, org_id=ORG, user_id="u", run_id=RUN, step_id="s", step_def={"metadata": {"agent_id": AGENT, "task": "t", **metadata}},
                                                       parameters={}, step_outputs={}, client=db))
        return seen

    return run


def test_the_step_and_the_agent_it_hands_to_work_as_they_were(step):
    assert step(_world(), next_agent_id=HELPER) == [("Old purpose", "old-model", True, False), ("Helper's old", "old-model", True, False)]


def test_a_task_an_agent_hands_to_itself_stays_as_it_was(step):
    assert step(_world(), hands_on=AGENT) == [("Old purpose", "old-model", True, False)] * 2


def test_it_cant_hand_a_task_to_an_agent_the_run_has_no_record_of(step):
    db = _world()
    db.tables["agents"].append({**_now(), "id": OFF})
    with pytest.raises(started.AgentSettingsUnknown):
        step(db, hands_on=OFF)


def test_a_run_whose_copy_was_never_made_isnt_worked_on_with_todays_settings(step):
    with pytest.raises(started.AgentSettingsUnknown):
        step(_world(workflow_run_agents=[], workflow_runs=[{"id": RUN, "org_id": ORG, "definition_snapshot": {}}]))


@pytest.mark.parametrize("who", [AGENT, HELPER])
def test_an_agent_switched_off_since_doesnt_work_in_either_place(step, who):
    db = _world()
    next(a for a in db.tables["agents"] if a["id"] == who)["status"] = "paused"
    with pytest.raises(ValueError, match="not active"):
        step(db, next_agent_id=HELPER)
    assert step.worked == []  # Nothing is left half done.


def test_a_council_sits_as_it_was_without_those_switched_off():
    from app.services.council_workflow_service import load_council_agents

    db = _world()
    db.tables["workflow_run_agents"][0]["agents"][AGENT]["config"] = {"council_weight": 3}
    db.tables["agents"][1]["status"] = "paused"
    assert [(a["id"], a["weight"]) for a in load_council_agents(db, ORG, [AGENT, HELPER], RUN)] == [(AGENT, 3.0)]


def test_the_council_step_itself_sits_as_it_was_and_never_with_others_instead(monkeypatch):
    from app.services import council_workflow_service as council

    db, sat = _world(), []

    class Council:
        async def start_council(self, **asked):
            sat.append([a["weight"] for a in asked["agents"]])
            raise LookupError("far enough")

    db.tables["workflow_run_agents"][0]["agents"][AGENT]["config"] = {"council_weight": 3}
    monkeypatch.setattr(council, "should_escalate_to_council", lambda *_a, **_k: True)
    ask = lambda: asyncio.run(council.execute_council_step(None, client=db, org_id=ORG, user_id="u", run_id=RUN, workflow_id="w", step_id="s", config={"agent_ids": [AGENT]}, parameters={}, step_outputs={}, council_service=Council()))  # noqa: E731
    with pytest.raises(LookupError):
        ask()
    db.tables["agents"][0]["status"] = "paused"
    with pytest.raises(ValueError, match="None of this council"):
        ask()
    assert sat == [[3.0]]


def test_the_prompt_and_the_assigned_knowledge_are_from_then(monkeypatch):
    from app.operators.agent_intelligence import AgentIntelligence

    folder = {"id": "a", "org_id": ORG, "agent_id": AGENT, "source_type": "folder", "source_id": "a", "label": "a"}
    db = _world(agent_knowledge_assignments=[folder, {**folder, "id": "new"}])
    brain = AgentIntelligence.__new__(AgentIntelligence)
    brain.settings = SimpleNamespace()
    monkeypatch.setattr("app.workflows.repository.get_supabase_client", lambda *_a: db)
    agent = started.as_started(db.tables["agents"][0], _saved(_then(knowledge=[folder]), [_line(1, "Old guidance")]))
    monkeypatch.setattr(training_service, "_select_instructions", lambda *_a, **_k: [_line(1, "New guidance")])
    prompt = brain._build_system_prompt("agent_chat", agent, [], {"org_id": ORG, "name": "Acme"})
    assert "Old guidance" in prompt and "New guidance" not in prompt
    assert [row["id"] for row in asyncio.run(brain._load_knowledge_assignments(db, ORG, agent))] == ["a"]


def test_a_native_grant_given_since_doesnt_count(monkeypatch):
    from app.services.native_runtime import control

    grant = [{"connector_type": "platform", "scopes": ["platform:native:execute"], "org_id": ORG, "agent_id": AGENT}]
    monkeypatch.setattr(control, "require_member_and_agent", lambda _ctx: None)
    monkeypatch.setattr(control, "list_agent_tool_permissions", lambda *_: grant)
    ctx = SimpleNamespace(client=None, org_id=ORG, agent_id=AGENT)
    with started.working_as_started(started.as_started(_now(), _saved(_then(tool_permissions=grant)))):
        control.require_access(ctx, "execute")
    with started.working_as_started(started.as_started(_now(), _saved())), pytest.raises(permissions.ToolPermissionDeniedError, match="started before"):
        control.require_access(ctx, "execute")


def test_a_department_it_moved_to_since_gives_it_nothing():
    from app.rag.department import resolve_department_id_for_agent

    db = _world(departments=[{"id": "d-sales", "org_id": ORG, "name": "sales"}, {"id": "d-hr", "org_id": ORG, "name": "hr"}])
    with started.working_as_started(started.as_started(_now(), _saved())):
        assert resolve_department_id_for_agent(db, ORG, AGENT)[0] == "d-sales"
        db.tables["agents"][0]["department"] = "hr"
        assert resolve_department_id_for_agent(db, ORG, AGENT)[0] is None
    assert resolve_department_id_for_agent(db, ORG, AGENT)[0] == "d-hr"


def _identity(trust: str, **more) -> dict:
    return {"org_id": ORG, "agent_id": AGENT, "trust_level": trust, **more}


AUTO = _identity("autonomous", approval_rule_overrides={"write": "auto_run"})
RAISED = {"id": "g1", "org_id": ORG, "grantee_agent_id": AGENT, "revoked_at": None, "expires_at": "2999-01-01T00:00:00+00:00",
          "delegated_permissions": {"elevated_trust_level": "autonomous", "extra_action_kinds": ["write"]}}


@pytest.mark.parametrize(("then", "now", "writes"), [
    (_identity("read_only"), _identity("write_with_approval"), False), (_identity("write_with_approval"), _identity("read_only"), False),
    (_identity("autonomous", allowed_action_kinds=["read"]), _identity("autonomous"), False),
    (_identity("autonomous", max_actions_per_day=0), _identity("autonomous"), False),
    (_identity("write_with_approval"), AUTO, True), (None, AUTO, True)])
def test_what_it_was_trusted_with_is_the_stricter_of_then_and_now(then, now, writes):
    from app.services import agent_identity_service as identity

    db = _world(agent_identity_records=[now])
    with started.working_as_started(started.as_started(_now(), _saved(_then(identity=then)))):
        ask = lambda: identity.enforce_agent_identity_before_tool(db, ORG, AGENT, tool_name="hubspot_create_deal", invoke_action="hubspot.deals.create", action_kind="write")  # noqa: E731
        if writes:
            ask()
        else:
            with pytest.raises((identity.AgentIdentityDeniedError, identity.AgentSpendLimitExceededError)):
                ask()


@pytest.mark.parametrize(("then", "asks"), [(_identity("write_with_approval"), True), (None, True), (AUTO, False)])
def test_a_run_that_had_to_ask_still_asks(monkeypatch, then, asks):
    from app.services import hitl_policy_service, org_approval_rules, react_write_gate, write_governance

    monkeypatch.setattr(react_write_gate, "tool_requires_user_write_approval", lambda *_a, **_k: (True, "hubspot.notes.create", "hubspot", "Note"))
    monkeypatch.setattr(hitl_policy_service, "get_hitl_policy_service", lambda _s: SimpleNamespace(resolve=lambda *_a, **_k: None))
    monkeypatch.setattr(org_approval_rules, "load_approval_rules", lambda *_a, **_k: None)
    monkeypatch.setattr(write_governance, "requires_write_approval_always", lambda *_a, **_k: False)
    db = _world(agent_identity_records=[AUTO])
    need = lambda: react_write_gate.resolve_user_write_approval_required(db, ORG, "u", "hubspot_create_note", None, agent_id=AGENT, settings=SimpleNamespace())[0]  # noqa: E731
    assert need() is False
    with started.working_as_started(started.as_started(_now(), _saved(_then(identity=then)))):
        assert need() is asks


@pytest.mark.parametrize(("then", "now", "trust"), [([RAISED], [RAISED], "autonomous"), ([], [RAISED], "read_only"), ([RAISED], [], "read_only"),
                                                    ([RAISED], [{**RAISED, "revoked_at": "2026-12-31"}], "read_only")])
def test_trust_lent_since_or_taken_back_since_doesnt_count(then, now, trust):
    from app.services.agent_identity_service import identities_to_satisfy

    db = _world(agent_identity_records=[_identity("read_only")], agent_delegation_grants=now)
    with started.working_as_started(started.as_started(_now(), _saved(_then(identity=_identity("read_only"), delegations=then)))):
        assert identities_to_satisfy(db, ORG, AGENT)[1].trust_level == trust
