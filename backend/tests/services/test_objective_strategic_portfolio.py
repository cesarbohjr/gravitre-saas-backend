from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.services import objective_capability_composer as composer
from app.services import objective_strategic_portfolio as portfolio


def uid(n):
    return str(UUID(int=n))


class Store:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    def table(self, table):
        assert table == "goals"
        store = self

        class Query:
            filters = ()
            cursor = None
            bound = 1000

            def select(self, *_): return self
            def eq(self, key, value):
                self.filters += ((key, value),)
                return self
            def gt(self, key, value):
                assert key == "id"
                self.cursor = value
                return self
            def order(self, key):
                assert key == "id"
                return self
            def limit(self, n):
                self.bound = n
                return self
            def execute(self):
                store.queries.append(self.filters)
                def field(row, key):
                    if key == "success_metrics->contract->>environmentId":
                        return row["success_metrics"]["contract"]["environmentId"]
                    return row.get(key)
                rows = [r for r in store.rows if all(field(r, k) == v for k, v in self.filters)
                        and (not self.cursor or r["id"] > self.cursor)]
                return SimpleNamespace(data=sorted(rows, key=lambda r: r["id"])[:self.bound])
        return Query()


def goal(n, *, org="org", workspace="env", direction="increase", target=10, period="month"):
    return {"id": uid(n), "org_id": org, "category": "objective", "status": "active",
            "success_metrics": {"contract": {"environmentId": workspace, "metricKey": "sales",
                "unit": "count", "direction": direction, "target": {"value": target, "period": period},
                "definition": "Verified sale", "sourceSystem": "crm", "verificationRecipe": "receipt",
                "definitionConfirmed": True}}, "plan": {"id": uid(n+100),
                "estimated_impact": {"environmentId": workspace, "planned_at": "2026-12-15",
                    "verifiedProgress": {"current": 4, "remaining": max(0, target-4 if direction == "increase" else 4-target),
                                         "currentStatus": "verified"}},
                "proposed_steps": [{"playKey": "crm", "status": "ready", "movesPrimary": True}],
                "approval_gates": [{"approval": "always"}]}}


@pytest.fixture
def scoped(monkeypatch):
    monkeypatch.setattr(portfolio, "active_environment_id", lambda *_: "env")
    monkeypatch.setattr(portfolio, "objective_environment_id",
                        lambda _c, _o, _n, g: g["plan"]["estimated_impact"]["environmentId"])
    monkeypatch.setattr(portfolio, "load_objective",
                        lambda client, org, key: next((deepcopy(r) for r in client.rows if r["id"] == key and r["org_id"] == org), None))


def test_portfolio_scopes_pages_conflicts_and_coordination(scoped):
    db = Store([goal(1), goal(2, direction="decrease", target=8), goal(3, period="week"),
                goal(4, org="other"), goal(5, workspace="other")])
    first = portfolio.strategic_portfolio(db, "org", "synthetic", limit=2)
    assert first["nextCursor"] == uid(2)
    assert [r["objectiveId"] for r in first["objectives"]] == [uid(1), uid(2)]
    assert first["alignmentConflicts"][0]["reason"] == "incompatible_target_bounds"
    assert first["coordinationCandidates"] == [{"playKey": "crm", "objectiveIds": [uid(1), uid(2)]}]
    assert first["objectives"][0]["requiresApproval"]
    assert first["objectives"][1]["nextReview"] == "target_met_at_last_planning"
    assert first["decisionAuthority"] == "review_only"
    next_page = portfolio.strategic_portfolio(db, "org", "synthetic", after=first["nextCursor"], limit=2)
    assert [r["objectiveId"] for r in next_page["objectives"]] == [uid(3)]
    assert next_page["nextCursor"] is None and next_page["alignmentConflicts"] == []


def test_unknown_progress_and_wrong_revision_scope(scoped):
    unknown, foreign, promoted = goal(1), goal(2), goal(3)
    unknown["plan"]["estimated_impact"]["verifiedProgress"]["currentStatus"] = "unknown"
    foreign["plan"]["estimated_impact"]["environmentId"] = "other"
    promoted["success_metrics"]["promotion"] = {"revisionId": uid(1)}
    result = portfolio.strategic_portfolio(Store([unknown, foreign, promoted]), "org", "synthetic")
    assert [r["objectiveId"] for r in result["objectives"]] == [uid(1), uid(3)]
    assert result["objectives"][0]["planningObservation"] is None
    assert result["objectives"][0]["nextReview"] == "measure_current_progress"
    assert result["objectives"][1]["readyPrimaryPlays"] == []
    assert not result["coordinationCandidates"]


def test_workspace_replacement_refuses_read(scoped, monkeypatch):
    workspaces = iter(["env", "replacement"])
    monkeypatch.setattr(portfolio, "active_environment_id", lambda *_: next(workspaces))
    with pytest.raises(portfolio.PortfolioUnavailable):
        portfolio.strategic_portfolio(Store([goal(1)]), "org", "synthetic")


def test_rotation_reaches_later_goals_and_wraps(monkeypatch):
    monkeypatch.setattr(composer, "_replan_scan_cursors", composer.OrderedDict())
    db = Store([goal(n) for n in (5, 1, 3, 2, 4)] + [goal(8, org="other")])
    read = lambda: [r["id"] for r in composer._scan_active_objectives(db, "org", 2)]
    assert read() == [uid(1), uid(2)]
    assert read() == [uid(3), uid(4)]
    assert read() == [uid(5)]
    assert read() == [uid(1), uid(2)]
    assert composer._scan_active_objectives(db, "other", 2)[0]["id"] == uid(8)
    assert read() == [uid(3), uid(4)]


def test_comparison_uses_actual_order_and_never_forecasts():
    steps = [{"playKey": key, "status": status, "movesPrimary": True,
              "approvals": [{"approval": "always"}],
              "strategyEvidence": {"decidedSamples": count, "winRate": rate, "stale": stale}}
             for key, status, count, rate, stale in [
                 ("ready", "ready", 5, 1.0, False), ("small", "ready", 4, 0.9, False),
                 ("stale", "degraded", 20, 1.0, True)]]
    plan = {"steps": steps, "unlocks": [{"playKey": "blocked"}]}
    result = composer.strategy_comparison(plan)
    assert result["forecast"] is None and result["decisionAuthority"] == "recommendation_only"
    strong, small, stale = result["candidates"]
    assert strong["historicalInterval95"][0] < 1 and strong["observedWinRate"] == 1
    assert strong["requiresApproval"]
    assert small["observedWinRate"] is None and small["evidenceState"] == "insufficient"
    assert stale["observedWinRate"] is None and stale["evidenceState"] == "stale"
    assert result["blockedAlternatives"] == ["blocked"]
    fields = composer.objective_plan_fields({"plan": {"steps": [
        {**s, "capabilityVendors": {}} for s in steps], "unlocks": plan["unlocks"]}}, revision=1, reason="test")
    assert fields["estimated_impact"]["strategyComparison"] == result


def test_alignment_does_not_compare_different_audiences_periods_or_unknown_definitions(scoped):
    one, two, three, four = goal(1), goal(2, direction="decrease", target=8), goal(3, direction="decrease", target=8, period="week"), goal(4, direction="decrease", target=8)
    two["success_metrics"]["contract"]["constraints"] = {"geography": "Canada"}
    four["success_metrics"]["contract"]["definitionConfirmed"] = False
    result = portfolio.strategic_portfolio(Store([one, two, three, four]), "org", "synthetic")
    assert result["alignmentConflicts"] == []


def test_route_uses_authenticated_org_and_rejects_invalid_cursor(monkeypatch, scoped):
    from fastapi import HTTPException
    from app.routers import goals

    db = Store([goal(1), goal(2, org="other")])
    monkeypatch.setattr(goals, "shared_service_client", lambda *_: db)
    result = goals.get_strategic_portfolio(({}, "org", "member"), "synthetic", None)
    assert [r["objectiveId"] for r in result["objectives"]] == [uid(1)]
    with pytest.raises(HTTPException) as denied:
        goals.get_strategic_portfolio(({}, "org", "member"), "synthetic", None, after="not-a-uuid")
    assert denied.value.status_code == 422


def test_shared_provider_scenario_and_prepared_input_hold(scoped):
    one, two, three = goal(1), goal(2), goal(3)
    for item in (one, two):
        item["plan"]["estimated_impact"]["scenarioIntelligence"] = {
            "providerOutages": [{"provider": "crm", "allPrimaryPathsLost": True}], "untestedProviders": []}
    three["plan"]["estimated_impact"]["bindingDispatchable"] = False
    result = portfolio.strategic_portfolio(Store([one, two, three]), "org", "synthetic")
    assert result["sharedCriticalProviderScenarios"] == [{"provider": "crm", "objectiveIds": [uid(1), uid(2)]}]
    held = result["objectives"][2]
    assert held["confirmedInputsHeld"] and held["nextReview"] == "review_confirmed_execution_inputs"
    assert held["readyPrimaryPlays"] == []
