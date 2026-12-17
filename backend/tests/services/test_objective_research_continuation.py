"""Confirmed objective continuation keeps the same target, actor, scope and revision."""
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from fastapi import BackgroundTasks, HTTPException
from app.routers import goals
from app.services import objective_capability_composer as composer, objective_continuation as continuation
from app.services import objective_execution_scope as scope, objective_research_continuation as research
from app.services import objective_research_lifecycle as lifecycle
from app.services.objective_research_confirmation import ResearchConfirmationBlocked

ORG, ENV, ACTOR, GOAL, PARENT, REV, OTHER = (str(UUID(int=i)) for i in range(1,8))
FINGERPRINT = "a"*64
NOW = datetime(2026,12,16,tzinfo=timezone.utc)
SETTINGS = NS(app_env="test", supabase_url="http://127.0.0.1:54321",
    objective_source_research_qualification_enabled=True, objective_source_research_org_id=ORG,
    objective_source_research_environment_id=ENV, objective_initial_continuation_enabled=True)


def confirmed():
    target={"value":100.5,"requested":100.5,"currency":"USD","period":"month",
            "window":{"kind":"dated","timezone":"UTC","start":"2027-01-01","end":"2027-01-31"}}
    receipt={"actorId":ACTOR,"environmentId":ENV,"parentRevisionId":PARENT,"revisionId":REV,
             "evidenceFingerprint":FINGERPRINT,"target":target,"executionAuthorized":False}
    contract={"target":target,"targetConfirmation":receipt,"confirmedBy":ACTOR,"definitionConfirmed":True,
              "environmentId":ENV,"metricKey":"won_revenue","unit":"currency","direction":"increase",
              "definitionSource":"platform","constraints":{}}
    return deepcopy({"id":GOAL,"org_id":ORG,"status":"draft","success_metrics":{"contract":contract},
        "plan":{"id":REV,"proposed_steps":[{"playKey":"crm","status":"ready"}],
                "estimated_impact":{"revision":2,"environmentId":ENV,"targetConfirmation":receipt}}})


def consent():
    return continuation.consent_record(ACTOR,ENV,now=NOW) | {
        "revisionId":REV,"targetEvidenceFingerprint":FINGERPRINT,"executionAuthorized":False}


@pytest.fixture
def setup(monkeypatch):
    goal=confirmed()
    client=MagicMock()
    role=MagicMock(return_value="admin")
    preflight=MagicMock(return_value=[])
    monkeypatch.setattr(composer,"load_objective",lambda *_: goal)
    monkeypatch.setattr(scope,"objective_environment_id",lambda *_: ENV)
    monkeypatch.setattr(continuation,"current_execution_role",role)
    monkeypatch.setattr(composer,"objective_progress",lambda *_, **_kw: {})
    monkeypatch.setattr(lifecycle,"new_dispatch_blocker",lambda *_a,**_k: None)
    monkeypatch.setattr(composer,"org_context",lambda *_a,**_k: {"playInstallations":{}})
    monkeypatch.setattr(continuation,"continuation_blockers",preflight)
    monkeypatch.setattr(continuation,"_evidence_unguarded",lambda *_a,**_k: False)
    client.rpc.return_value.execute.return_value.data={
        "status":"consented","objectiveId":GOAL,"revisionId":REV,"continuation":consent(),"executionAuthorized":False}
    def invoke(**change):
        args=dict(org=ORG,workspace=ENV,environment="synthetic",actor=ACTOR,objective=GOAL,
                  revision=REV,selection=FINGERPRINT,now=NOW)
        return research.enable_confirmed_continuation(client,SETTINGS,**(args|change))
    return goal,client,role,preflight,invoke


def test_same_saved_confirmation_and_consent_no_mutation(setup):
    goal,client,_,preflight,invoke=setup
    original=deepcopy(goal)
    result=invoke()
    assert result["objectiveId"]==GOAL and result["revisionId"]==REV
    assert result["executionAuthorized"] is False
    name, args=client.rpc.call_args.args
    assert name=="enable_confirmed_objective_continuation"
    assert args["p_expected"]==REV and args["p_expected_metrics"]==original["success_metrics"]
    assert args["p_fingerprint"]==FINGERPRINT and "p_plan" not in args
    assert goal==original
    assert preflight.call_args.args[3]["plan"]["steps"]==goal["plan"]["proposed_steps"]


@pytest.mark.parametrize("override",[{"actor":OTHER},{"workspace":OTHER},{"revision":PARENT},
    {"selection":"b"*64},{"environment":"production"}])
def test_stale_or_wrong_scope_never_persists(setup,override):
    _,client,_,_,invoke=setup
    with pytest.raises(ResearchConfirmationBlocked):
        invoke(**override)
    client.rpc.assert_not_called()


def test_refuse_changed_receipt_role_or_eligibility(setup,monkeypatch):
    goal,client,role,preflight,invoke=setup
    preflight.return_value=["no_play_in_act_mode"]
    with pytest.raises(ResearchConfirmationBlocked,match="not_ready"):
        invoke()
    preflight.return_value=[]
    monkeypatch.setattr(continuation,"_evidence_unguarded",lambda *_a,**_k: True)
    with pytest.raises(ResearchConfirmationBlocked,match="evidence_read_not_before_write"):
        invoke()
    monkeypatch.setattr(continuation,"_evidence_unguarded",lambda *_a,**_k: False)
    # The real preflight returns a fresh list on every invocation. The mock
    # previously reused a list mutated by the previous evidence-read refusal.
    preflight.return_value=[]
    role.side_effect=["admin","viewer"]
    with pytest.raises(ResearchConfirmationBlocked,match="scope_changed"):
        invoke()
    role.side_effect=None
    role.return_value="admin"
    goal["plan"]["estimated_impact"]["targetConfirmation"]["target"]={"value":777}
    with pytest.raises(ResearchConfirmationBlocked,match="revision_unavailable"):
        invoke()
    client.rpc.assert_not_called()


def test_replay_is_same_consent_and_fails_closed_on_tampered_receipt(setup):
    goal,client,_,preflight,invoke=setup
    goal["status"]="active"
    goal["success_metrics"]["continuation"]=consent()
    client.rpc.return_value.execute.return_value.data["status"]="replayed"
    assert invoke()["status"]=="replayed"
    preflight.assert_not_called()
    client.rpc.return_value.execute.return_value.data["continuation"]["revisionId"]=PARENT
    with pytest.raises(ResearchConfirmationBlocked,match="conflict"):
        invoke()
    goal["success_metrics"]["continuation"]["actorId"]=OTHER
    with pytest.raises(ResearchConfirmationBlocked,match="changed"):
        invoke()


def test_route_requires_explicit_opt_in_and_queues_canonical_start(monkeypatch):
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        goals.ResearchContinuationRequest(revisionId=REV,evidenceFingerprint=FINGERPRINT,confirmed=False,continuation="unattended")
    body=goals.ResearchContinuationRequest(revisionId=REV,evidenceFingerprint=FINGERPRINT,confirmed=True,continuation="unattended")
    fake_client=object()
    monkeypatch.setattr(goals,"shared_service_client",lambda *_: fake_client)
    result={"status":"consented","objectiveId":GOAL,"revisionId":REV,"executionAuthorized":False,"continuation":consent()}
    enable=MagicMock(return_value=result)
    monkeypatch.setattr(research,"enable_confirmed_continuation",enable)
    background=BackgroundTasks()
    reviewer=object()
    with pytest.raises(HTTPException) as exc:
        goals.enable_research_objective_continuation(GOAL,body,({"user_id":ACTOR},ORG,"viewer"),"synthetic",SETTINGS,background,reviewer)
    assert exc.value.status_code==403 and not background.tasks
    assert goals.enable_research_objective_continuation(GOAL,body,({"user_id":ACTOR},ORG,"admin"),
        "synthetic",SETTINGS,background,reviewer)==result
    assert len(background.tasks)==1
    assert background.tasks[0].func is goals._start_initial_continuation
    assert background.tasks[0].args==(fake_client,SETTINGS,ORG,"synthetic",GOAL,REV,ACTOR,reviewer)
    assert enable.call_args.kwargs["selection"]==FINGERPRINT


@pytest.mark.asyncio
async def test_internal_selected_revision_reaches_canonical_approval_only(monkeypatch):
    from app.routers import plays
    goal=confirmed()
    goal["status"]="active"
    goal["success_metrics"]["continuation"]=consent()
    monkeypatch.setattr(goals,"shared_service_client",lambda *_: object())
    monkeypatch.setattr(composer,"load_objective",lambda *_: goal)
    monkeypatch.setattr(scope,"objective_environment_id",lambda *_: ENV)
    monkeypatch.setattr(continuation,"current_execution_role",lambda *_: "admin")
    monkeypatch.setattr(lifecycle,"new_dispatch_blocker",lambda *_a,**_k: None)
    monkeypatch.setattr(composer,"objective_progress",lambda *_, **_kw: {})
    monkeypatch.setattr(composer,"org_context",lambda *_a,**_k: {"playInstallations":{}})
    monkeypatch.setattr(composer,"execution_requests",lambda *_:[{
        "playKey":"crm","state":"runnable","installationId":OTHER,"capabilityVendors":{}}])
    monkeypatch.setattr(continuation,"mark_member_input_steps",lambda *_:[])
    monkeypatch.setattr(scope,"objective_claims",lambda **_: [object()])
    calls=[]
    async def canonical(key,body,**kwargs):
        calls.append((key,body,kwargs))
        return {"status":"awaiting_approval","playRunId":"existing","objectiveReplay":True}
    monkeypatch.setattr(plays,"_run_play",canonical)
    args=(GOAL,({"user_id":ACTOR},ORG,"admin"),"synthetic",SETTINGS,None,None,None)
    assert (await goals._execute_objective(*args,initial_continuation_revision=REV))["started"]==[]
    assert len(calls)==1 and calls[0][2]["continuation"] is True
    assert calls[0][1].objective_id==GOAL
    goal["success_metrics"]["continuation"]["revisionId"]=PARENT
    with pytest.raises(HTTPException) as exc:
        await goals._execute_objective(*args,initial_continuation_revision=REV)
    assert exc.value.status_code==409 and len(calls)==1


def test_front_continuation_control_is_actor_workspace_revision_bound_and_read_only(setup):
    from app.services.objective_research_front_controls import front_research_control
    goal,client,role,_,_=setup
    progress={"objectiveId":GOAL,"revisionId":REV}
    args=dict(org=ORG,environment="synthetic",actor=ACTOR,objective=GOAL,progress=progress,now=NOW)
    control=front_research_control(client,SETTINGS,**args)
    assert control["kind"]=="enable_continuation"
    assert control["executionAuthorized"] is False and control["evidenceFingerprint"]==FINGERPRINT
    assert control["revisionId"]==REV
    assert front_research_control(client,SETTINGS,**(args|{"actor":OTHER})) is None
    assert front_research_control(client,SETTINGS,**(args|{"progress":progress|{"revisionId":PARENT}})) is None
    role.return_value="viewer"
    assert front_research_control(client,SETTINGS,**args) is None
    client.rpc.assert_not_called()


def test_front_target_control_displays_exact_saved_proposal_without_dispatch(setup):
    from app.services.objective_research_front_controls import front_research_control
    goal,client,_,_,_=setup
    contract=goal["success_metrics"]["contract"]
    contract.pop("targetConfirmation"); contract.pop("confirmedBy"); contract["definitionConfirmed"]=False
    contract.update(sourceSystem="hubspot",verificationRecipe="crm-deal-progress",targetConfirmationRequired=True)
    contract["target"].update(value=None,requested=None, currency=None)
    goal["plan"]["estimated_impact"].pop("targetConfirmation")
    proposal={"status":"proposal","metricKey":"won_revenue","currency":"USD","sourceSystem":"hubspot",
        "measurementRecipe":"crm-deal-progress","environmentId":ENV,"evidenceFingerprint":FINGERPRINT,
        "baseline":{"endExclusive":"2026-12-16"},"target":{"value":"100.5","start":"2027-01-01","endExclusive":"2027-02-01"},
        "requiresConfirmation":True,"executionAuthorized":False,"notAForecast":True}
    goal["plan"]["estimated_impact"]["targetResearch"]=proposal
    args=dict(org=ORG,environment="synthetic",actor=ACTOR,objective=GOAL,progress={"objectiveId":GOAL,"revisionId":REV},now=NOW)
    control=front_research_control(client,SETTINGS,**args)
    assert control["kind"]=="confirm_target" and control["target"]["value"]==100.5
    assert control["executionAuthorized"] is False
    proposal["baseline"]["endExclusive"]="2026-12-15"
    assert front_research_control(client,SETTINGS,**args) is None
    client.rpc.assert_not_called()
