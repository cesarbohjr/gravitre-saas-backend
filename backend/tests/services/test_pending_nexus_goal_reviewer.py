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
