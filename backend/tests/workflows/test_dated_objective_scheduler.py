"""Exercise the real scheduler decision route with synthetic persistence and clocks."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

from tests.workflows.test_dated_objective_completion import example, clock
from app.services import objective_capability_composer as composer
from app.services import capability_availability, objective_execution_scope
from app.services.objective_research_lifecycle import new_dispatch_blocker

REVISION = str(UUID(int=1))
NEXT = str(UUID(int=2))


class EnvQuery:
    def select(self, *_): return self
    def eq(self, *_): return self
    def limit(self, *_): return self
    def execute(self): return SimpleNamespace(data=[{"name":"synthetic"}])


class Client:
    def table(self, name):
        assert name == "environments"
        return EnvQuery()


def tick(goal, progress, day, *, stale=False, previous_signal=None):
    goal["plan"]["id"] = REVISION
    impact = goal["plan"].setdefault("estimated_impact", {})
    impact["planned_at"] = "2025-01-01T00:00:00+00:00" if stale else clock(day).isoformat()
    if previous_signal:
        impact["shortfallSignal"] = previous_signal
    if progress is not None:
        progress["revisionId"] = REVISION
    with (
        patch.object(composer, "_scan_active_objectives", return_value=[{"org_id":goal["org_id"],"id":goal["id"]}]),
        patch.object(composer, "load_objective", return_value=goal),
        patch.object(composer, "objective_progress", return_value=progress),
        patch.object(objective_execution_scope, "objective_environment_id", return_value="workspace-a"),
        patch.object(capability_availability, "load_blocks", return_value=[]),
        patch.object(composer, "_verified_reuse_qualification", return_value=False),
        patch.object(composer, "replan_objective", return_value={"revisionId":NEXT}) as save,
    ):
        result = composer.replan_due_objectives(Client(),org_id="org-a",now=clock(day))
        return result, save.call_args.kwargs if save.called else None


def test_open_window_shortfall_saves_once_then_replay_does_not_replan():
    g,p,_=example()
    result, call=tick(g,p,"2026-04-10")
    assert result["replanned"]==1 and call["reason"]=="below_target"
    assert call["require_workspace_binding"] and call["expected_revision"]==REVISION
    assert call["shortfall_signal"]=="dated:behind:"+"a"*64
    result, call=tick(g,p,"2026-04-10",previous_signal=call["shortfall_signal"])
    assert result["replanned"]==0 and call is None


def test_closed_shortfall_records_inconclusive_verdict_not_replan():
    g,p,_=example()
    p["datedOutcome"].update(expected=30,status="missed")
    result, call=tick(g,p,"2026-05-01",stale=True)
    assert result["replanned"]==1 and call["reason"]=="dated_outcome_verdict"
    assert call["dated_verdict"]["verdict"]=="inconclusive"
    assert call["dated_verdict"]["contributionStatus"]=="missed"
    g["plan"]["estimated_impact"]["datedVerdict"]=call["dated_verdict"]
    result, call=tick(g,p,"2026-05-01",stale=True)
    assert result["replanned"]==0 and call is None


def test_closed_met_target_records_verified_success_and_replay_is_noop():
    g,p,_=example()
    p["current"]=p["datedOutcome"]["measured"]=30
    p["datedOutcome"].update(expected=30,status="met")
    result, call=tick(g,p,"2026-05-01",stale=True)
    assert result["replanned"]==1 and call["dated_verdict"]["verdict"]=="succeeded"
    assert call["dated_verdict"]["evidenceFingerprint"]=="a"*64
    g["plan"]["estimated_impact"]["datedVerdict"]=call["dated_verdict"]
    result, call=tick(g,p,"2026-05-01",stale=True)
    assert result["replanned"]==0 and call is None


def test_closed_target_does_not_restart_when_progress_temporarily_unavailable():
    g,_,_=example()
    result, call=tick(g,None,"2026-05-01",stale=True)
    assert result["replanned"]==0 and call is None
    assert new_dispatch_blocker(g,now=clock("2026-05-01"))


def test_open_met_target_blocks_scheduled_and_fresh_manual_execution():
    g,p,_=example()
    p["current"]=p["datedOutcome"]["measured"]=30
    p["datedOutcome"]["status"]="met"
    result,call=tick(g,p,"2026-04-10",stale=True)
    assert result["replanned"]==0 and call is None
    assert new_dispatch_blocker(g,now=clock("2026-04-10"),progress=p)


def test_unestablished_target_does_not_get_false_terminal_verdict():
    g,p,c=example()
    c["target"]["value"]=None
    p["target"]=None
    p["datedOutcome"].update(expected=30,status="missed")
    result,call=tick(g,p,"2026-05-01")
    assert result["replanned"]==0 and call is None
    assert new_dispatch_blocker(g,now=clock("2026-05-01"),progress=p) is None
