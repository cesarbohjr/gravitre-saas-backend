from dataclasses import replace
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.services import objective_capability_binding as binding

ORG, ENV, ACTOR, GOAL, REV, CONN, OTHER = [str(UUID(int=i)) for i in range(1, 8)]
STAMP = "2026-12-07T00:00:00+00:00"
SCOPE = binding.BindingScope(ORG, "stage", ENV, ACTOR, GOAL, REV, "some-canonical-play")
INPUT = binding.FreshserviceTicketInput(CONN, 22, 4)


@pytest.fixture
def scenario(monkeypatch):
    actor = {"org_id": ORG, "user_id": ACTOR, "role": "admin"}
    env = {"id": ENV, "org_id": ORG, "name": "stage", "created_at": STAMP}
    plan = {"id": REV, "estimated_impact": {"environmentId": ENV}, "proposed_steps": [{
        "playKey": SCOPE.play_key, "capabilityActions": {"status": "freshservice.tickets.update_status"},
        "capabilityVendors": {"status": "freshservice"},
    }]}
    goal = {"id": GOAL, "org_id": ORG, "plan": plan,
            "success_metrics": {"contract": {"environmentId": ENV}}}
    connector = {"id": CONN, "org_id": ORG, "environment": "stage", "type": "custom",
                 "vendor": "freshservice", "status": "connected", "created_at": STAMP, "updated_at": STAMP,
                 "config": {"auth_provider": "managed", "freshservice_workspace_id": 7, "freshservice_client_id": 9}}
    ticket = {"id": 22, "workspace_id": 7, "client_id": 9, "status": 2, "due_by": "2026-12-08T04:00:00.1234567890-08:00", "description": "private canary"}
    state = SimpleNamespace(actor=actor, env=env, connector=connector, ticket=ticket,
                            readers=[], goal=goal, after=lambda: None)

    class Table:
        def __init__(self, key):
            self.key = key

        def __getattr__(self, _):
            return lambda *args: self

        def execute(self):
            return SimpleNamespace(data=[state.actor if self.key == "organization_members" else state.env])

    monkeypatch.setattr(binding, "load_objective", lambda *_: state.goal)
    monkeypatch.setattr(binding, "get_connector", lambda *_a, **_kw: state.connector)

    def provider(ctx, params):
        assert (ctx.org_id, ctx.environment_name, ctx.actor_id, ctx.connector_id) == (ORG, "stage", ACTOR, CONN)
        assert params == {"connector_id": CONN, "ticket_id": 22}
        state.readers.append(params)
        state.after()
        return SimpleNamespace(success=True, connector_id=CONN, data={"ticket": state.ticket})
    monkeypatch.setattr(binding, "_freshservice_tickets_get", provider)
    state.client = SimpleNamespace(table=Table)
    return state


def test_exact_confirmed_inputs_create_metadata_only_approval_candidate(scenario):
    candidate = binding.bind_freshservice_ticket_input(scenario.client, object(), scope=SCOPE, selected=INPUT)
    assert len(scenario.readers) == 1
    assert candidate.reviewed_arguments() == {"connector_id": CONN, "ticket_id": 22, "status": 4}
    seal = candidate.seal()
    assert seal["scope"]["revision_id"] == REV
    assert seal["provider_client_id"] == 9 and seal["observed_status"] == 2
    assert seal["due_by"] == "2026-12-08T12:00:00.123456789Z"
    assert "private canary" not in repr(seal)
    assert seal["digest"] != replace(candidate, target_status=3).seal()["digest"]


@pytest.mark.parametrize("field,value", [("id", 23), ("workspace_id", 8), ("client_id", 10),
                                         ("client_id", None), ("status", 4), ("status", True)])
def test_provider_cannot_attest_conflicting_ticket_or_client(scenario, field, value):
    scenario.ticket[field] = value
    with pytest.raises(binding.CapabilityBindingRequired):
        binding.bind_freshservice_ticket_input(scenario.client, object(), scope=SCOPE, selected=INPUT)


@pytest.mark.parametrize("cut", ["stale_plan", "foreign_connector", "old_connector", "no_status", "actor_not_admin"])
def test_invalid_authority_or_intent_never_reaches_provider(scenario, cut):
    selection = INPUT
    if cut == "stale_plan":
        scenario.goal["plan"]["id"] = OTHER
    elif cut == "foreign_connector":
        scenario.connector["org_id"] = OTHER
    elif cut == "old_connector":
        scenario.connector["created_at"] = "2026-01-01T00:00:00+00:00"
    elif cut == "no_status":
        selection = replace(INPUT, target_status=True)
    else:
        scenario.actor["role"] = "member"
    with pytest.raises(binding.CapabilityBindingRequired):
        binding.bind_freshservice_ticket_input(scenario.client, object(), scope=SCOPE, selected=selection)
    assert scenario.readers == []


@pytest.mark.parametrize("cut", ["revoked", "reconnected", "environment_replaced"])
def test_authority_changes_during_read_withhold_binding(scenario, cut):
    def change():
        if cut == "revoked":
            scenario.actor["role"] = "viewer"
        elif cut == "reconnected":
            scenario.connector["updated_at"] = "2026-12-07T00:00:01+00:00"
        else:
            scenario.env["id"] = OTHER
    scenario.after = change
    with pytest.raises(binding.CapabilityBindingRequired):
        binding.bind_freshservice_ticket_input(scenario.client, object(), scope=SCOPE, selected=INPUT)
    assert len(scenario.readers) == 1


@pytest.mark.parametrize("case", ["verified", "missing", "stale", "wrong_workspace", "viewer"])
def test_objective_input_preview_has_no_dispatch_or_persistence(monkeypatch, scenario, case):
    from fastapi import HTTPException
    from app.routers import goals
    from app.services import objective_capability_composer

    monkeypatch.setattr(goals, "shared_service_client", lambda *_: scenario.client)
    monkeypatch.setattr(objective_capability_composer, "load_objective", lambda *_: scenario.goal)
    if case == "wrong_workspace":
        scenario.goal["success_metrics"]["contract"]["environmentId"] = OTHER
    role = "viewer" if case == "viewer" else "admin"
    body = goals.ObjectiveInputPreviewRequest(
        revisionId=OTHER if case == "stale" else REV, playKey=SCOPE.play_key,
        action="freshservice.tickets.update_status", connectorId=CONN, ticketId=22,
        targetStatus=None if case == "missing" else 4,
    )
    if case in {"viewer", "wrong_workspace"}:
        with pytest.raises(HTTPException) as refused:
            goals.preview_objective_inputs(GOAL, body, ({"user_id": ACTOR}, ORG, role), "stage", object())
        assert refused.value.status_code == (403 if case == "viewer" else 404)
    else:
        result = goals.preview_objective_inputs(GOAL, body, ({"user_id": ACTOR}, ORG, role), "stage", object())
        assert result["dispatchable"] is False
        assert result["status"] == ("ready_for_review" if case == "verified" else "clarification_required")
        if case == "verified":
            assert result["review"] == {
                "action": "freshservice.tickets.update_status", "connectorId": CONN, "ticketId": 22,
                "observedStatus": 2, "targetStatus": 4,
            }
            assert "private canary" not in repr(result)
        elif case == "missing":
            assert result["missingInputs"] == ["targetStatus"]
    assert len(scenario.readers) == int(case == "verified")
