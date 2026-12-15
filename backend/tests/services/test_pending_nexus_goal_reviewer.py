import asyncio
from types import SimpleNamespace as N
from unittest.mock import AsyncMock
import pytest
from app.services import nexus_pending_review as module

@pytest.mark.parametrize("scenario", ["no_attestor","no_decision","wrong_workspace","no_shortlist","one_choice","valid"])
def test_review_composition_keeps_the_authority_boundary(monkeypatch, scenario):
    target=N(org_id="org",environment="test",environment_id="env")
    scope=N(org_id=target.org_id,environment=target.environment)
    decision=None if scenario=="no_decision" else N(scope=scope,environment_id="other" if scenario=="wrong_workspace" else "env")
    options = (1,) if scenario=="one_choice" else (1,2)
    decide=AsyncMock(return_value=decision)
    shortlist=AsyncMock(return_value=None if scenario=="no_shortlist" else (options,1))
    invoked=AsyncMock(return_value="attested")
    called=[]
    def binder(*a,**k):
        called.append((a,k))
        return invoked
    monkeypatch.setattr(module,"bind_pending_review",binder)
    f=module.build_pending_goal_reviewer(resolve_decision=decide,resolve_shortlist=shortlist,
                                         reviewer=object(),router=object(),
                                         attestor_client=None if scenario=="no_attestor" else object())
    if scenario=="no_attestor":
        assert f is None and decide.await_count==0 and shortlist.await_count==0
    else:
        result=asyncio.run(f(target))
        assert (result=="attested") is (scenario=="valid")
        assert shortlist.await_count==int(scenario not in {"no_decision","wrong_workspace"})
    assert len(called)==invoked.await_count==int(scenario=="valid")


def test_handoff_registers_only_reviewed_same_step_recommendation(monkeypatch):
    from app.services.nexus_planner_decision import DecisionScope, PlannerDecision
    from app.services.pending_goal_recommendation import PendingGoalStep, receive_pending_recommendation
    from unittest.mock import Mock

    target=PendingGoalStep("org","requester","test","env","goal","revision","play",
                           "workflow","version","hash","run","step-row","step-key","crm.write")
    scope=DecisionScope("org","test","model-selector","policy","sales:objective","llm:standard")
    decision=PlannerDecision("decision","env",scope,"expected-model")
    selected=N(org_id="org",action_key="crm.write",recommendation_id="original")
    other=N(org_id="org",action_key="crm.other",recommendation_id="other")
    decide=AsyncMock(return_value=decision)
    shortlist=AsyncMock(return_value=((selected,other),selected))
    reviewer=N(review_scoped_recommendation=AsyncMock(return_value="moderated-call"))
    client=Mock()
    monkeypatch.setattr(module,"resolve_provider_for_model",lambda model:"expected-provider")
    advisory=module.build_pending_goal_reviewer(resolve_decision=decide,resolve_shortlist=shortlist,
                                             reviewer=reviewer,router=object(),attestor_client=object())
    asyncio.run(receive_pending_recommendation(client,advisory,target))
    name,args=client.rpc.call_args.args
    assert client.rpc.call_count==1 and name=="register_nexus_observed_handoff"
    assert (args["p_run_id"],args["p_step_row_id"],args["p_action_key"],args["p_environment_id"]) == (
        "run","step-row","crm.write","env")
    assert (args["p_recommendation_id"],args["p_decision_id"],args["p_model_call_id"]) == (
        "original","decision","moderated-call")
    client.reset_mock()
    reviewer.review_scoped_recommendation.return_value=None
    asyncio.run(receive_pending_recommendation(client,advisory,target))
    client.rpc.assert_not_called()
