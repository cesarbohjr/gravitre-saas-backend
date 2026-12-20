"""C08/C10: results-driven replanning. A revision that acted, settled its measurements and is
still below target gets a new revision that changes the approach, based on that measurement."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import objective_capability_composer as occ
from app.services import objective_outcome_receipts as oor

OBJ, REV, OTHER_REV = "obj-1", "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"


def _resource(key, status="ready"):
    return {"playKey": key, "name": key.title(), "status": status, "movesPrimary": True, "objective": "why",
            "capabilities": [], "approvals": [], "measurement": {}}


# --- recommend_plan ----------------------------------------------------------------------------

def test_a_play_without_result_is_replaced_while_an_alternative_exists():
    plan = occ.recommend_plan({}, [_resource("a"), _resource("b"), _resource("c")], without_result={"a"})
    assert [s["playKey"] for s in plan["steps"]] == ["b", "c"]
    assert plan["triedWithoutResult"] == [{"playKey": "a", "name": "A"}]


def test_with_no_alternative_the_plan_is_unchanged():
    plan = occ.recommend_plan({}, [_resource("a"), _resource("b", "blocked")], without_result={"a"})
    assert [s["playKey"] for s in plan["steps"]] == ["a"]
    assert "triedWithoutResult" not in plan


def test_no_results_means_no_change():
    plan = occ.recommend_plan({}, [_resource("a"), _resource("b")])
    assert [s["playKey"] for s in plan["steps"]] == ["a", "b"] and "triedWithoutResult" not in plan


# --- revision_results --------------------------------------------------------------------------

# Credit needs the approved measurement source on the receipt and on the decision.
_SOURCE = {"connector_id": "c-1", "environment": "synthetic", "account": "acct", "record_id": "42"}


def _receipt(run, revision=REV):
    return {"receiptId": f"rc-{run}", "runId": run, "source": dict(_SOURCE),
            "lineage": {"objectiveId": OBJ, "planRevisionId": revision}}


def _action(aid, play, run, revision=REV):
    return {"id": aid, "workflow_run_id": run, "metadata": {
        "verification_state": "ACTIONED", "objective_id": OBJ, "play_key": play,
        "governed_receipt": _receipt(run, revision)}}


def _decision(did, aid, run, state, at, *, credited=True):
    meta = {"verification_state": state, "verified_from_actioned_outcome_id": aid, "decision_key": f"{aid}|k",
            "metric_key": "deals_progressed", "delta_value": 100.0, "play_key": aid.removeprefix("act-"),
            "measurement_source": dict(_SOURCE)}
    if credited:
        meta["governed_receipt"] = _receipt(run)
    return {"id": did, "workflow_run_id": run, "measured_at": at, "metadata": meta}


@pytest.fixture
def ledger(monkeypatch):
    rows: list = []
    monkeypatch.setattr("app.plays.outcomes.list_play_business_results", lambda *a, **k: rows)
    monkeypatch.setattr(oor, "_required_decisions", lambda aid, _meta: {f"{aid}|k"})
    # The executed revision is proven from the claimed run; here the fixture states it.
    monkeypatch.setattr(occ, "_acted_revision",
                        lambda _c, _o, row: row["metadata"]["governed_receipt"]["lineage"]["planRevisionId"])
    return rows


def _goal():
    return {"id": OBJ, "status": "active", "created_at": "2026-12-01", "plan": {"id": REV}}


def test_results_name_the_plays_without_result_and_the_latest_measurement(ledger):
    ledger.extend([
        _action("act-a", "a", "run-a"), _action("act-b", "b", "run-b"),
        _action("act-x", "x", "run-x", revision=OTHER_REV),  # another revision: ignored
        _decision("m-1", "act-a", "run-a", "VERIFIED SUCCESS", "2026-12-10"),
        _decision("m-2", "act-b", "run-b", "VERIFIED FAILURE", "2026-12-11", credited=False),
    ])
    out = occ.revision_results(None, "org", _goal())
    assert out == {"revisionId": REV, "settled": True, "measurementId": "m-2", "triedPlays": ["a", "b"],
                   "withoutResult": ["b"]}


def test_an_undecided_measurement_is_not_settled(ledger):
    ledger.extend([_action("act-a", "a", "run-a"), _action("act-b", "b", "run-b"),
                   _decision("m-1", "act-a", "run-a", "VERIFIED SUCCESS", "2026-12-10")])
    assert occ.revision_results(None, "org", _goal())["settled"] is False


def test_a_revision_that_has_not_acted_has_no_results(ledger):
    ledger.append(_action("act-x", "x", "run-x", revision=OTHER_REV))
    assert occ.revision_results(None, "org", _goal()) is None


# --- replan_below_target -----------------------------------------------------------------------

@pytest.fixture
def flow(monkeypatch):
    state = SimpleNamespace(results={"revisionId": REV, "settled": True, "measurementId": "m-2",
                                     "triedPlays": ["a", "b"], "withoutResult": ["b"]},
                            progress={"current": 40.0, "target": 100.0, "remaining": 60.0, "metricKey": "won_revenue"},
                            replan={"changed": True, "changes": [{"playKey": "b", "change": "removed"}],
                                    "revisionId": "rev-2"},
                            calls=[], audits=[])
    monkeypatch.setattr(occ, "load_objective", lambda *a, **k: {**_goal(), "success_metrics": {
        "continuation": {"actorId": "user-1"}}})
    # The objective's own bound, active workspace; a scheduled replan never guesses one.
    monkeypatch.setattr(occ, "_scheduled_replan_scope", lambda *a, **k: ("synthetic", "env-1", REV))
    monkeypatch.setattr(occ, "revision_results", lambda *a, **k: state.results)
    monkeypatch.setattr(occ, "objective_progress", lambda *a, **k: state.progress)

    def replan(*a, **k):
        state.calls.append(k)
        return state.replan

    monkeypatch.setattr(occ, "replan_objective", replan)
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda *a, **k: state.audits.append(a))
    return state


def test_below_target_saves_a_changed_revision_based_on_the_measurement(flow):
    out = occ.replan_below_target(None, "org", OBJ, trigger="schedule")
    assert out["outcome"] == "replanned" and out["revisionId"] == "rev-2"
    assert out["basedOnMeasurementId"] == "m-2" and out["previousRevisionId"] == REV
    (call,) = flow.calls
    assert call["reason"] == "below_target" and call["without_result"] == {"b"}
    assert call["lineage"]["basedOnMeasurementId"] == "m-2" and call["lineage"]["trigger"] == "schedule"
    assert call["lineage"]["measured"]["remaining"] == 60.0
    assert flow.audits and flow.audits[0][3] == occ.REPLAN_AUDIT_ACTION


@pytest.mark.parametrize("change,expected", [
    ({"results": None}, "revision_not_acted"),
    ({"results": {"revisionId": REV, "settled": False}}, "measurement_pending"),
    ({"progress": {"remaining": None}}, "progress_unknown"),
    ({"progress": {"remaining": 0.0}}, "target_met"),
])
def test_no_replan_without_a_settled_known_below_target_measurement(flow, change, expected):
    for key, value in change.items():
        setattr(flow, key, value)
    assert occ.replan_below_target(None, "org", OBJ)["outcome"] == expected
    assert flow.calls == []


def test_an_unchanged_approach_is_recorded_not_saved(flow):
    flow.replan = {"changed": False, "changes": [], "revisionId": REV}
    out = occ.replan_below_target(None, "org", OBJ)
    assert out["outcome"] == "no_alternative" and "changes" not in out


# --- replan_objective lineage and the sweep ----------------------------------------------------

def test_replan_objective_saves_lineage_only_when_the_approach_changed(monkeypatch):
    saved: list = []
    goal = {**_goal(), "success_metrics": {"contract": {"statement": "s", "target": {}}},
            "plan": {"id": REV, "proposed_steps": [{"playKey": "a", "capabilityVendors": {}},
                                                    {"playKey": "b", "capabilityVendors": {}}],
                     "estimated_impact": {"revision": 1}}}
    monkeypatch.setattr(occ, "load_objective", lambda *a, **k: goal)
    monkeypatch.setattr(occ, "public_brief", lambda b: {})
    monkeypatch.setattr(occ, "_save_plan", lambda *a, **k: saved.append(k) or "rev-2")

    def planned(steps, tried=None):
        plan = {"steps": [{"playKey": p, "capabilityVendors": {}} for p in steps]}
        if tried:
            plan["triedWithoutResult"] = tried
        monkeypatch.setattr(occ, "plan_objective", lambda *a, **k: {"contract": {}, "plan": plan})

    planned(["a"], [{"playKey": "b", "name": "B"}])
    out = occ.replan_objective(None, "org", OBJ, reason="below_target", without_result={"b"},
                               lineage={"basedOnMeasurementId": "m-2"})
    assert out["changed"] is True
    lineage = saved[0]["lineage"]
    assert lineage["basedOnMeasurementId"] == "m-2" and lineage["previousRevisionId"] == REV
    assert lineage["actionsBefore"] == ["a", "b"] and lineage["actionsAfter"] == ["a"]

    saved.clear()
    planned(["a", "b"])
    assert occ.replan_objective(None, "org", OBJ, reason="below_target", lineage={"x": 1})["changed"] is False
    assert saved == []


def test_the_scheduled_sweep_replans_below_target_first(monkeypatch):
    seen: list = []

    class _Client:
        def table(self, _n):
            return self

        def select(self, *_a):
            return self

        def eq(self, *_a):
            return self

        def limit(self, *_a):
            return self

        def order(self, *_a):
            return self

        def execute(self):
            return SimpleNamespace(data=[{"id": OBJ, "org_id": "org", "status": "active"}])

    monkeypatch.setattr(occ, "replan_below_target", lambda *a, **k: seen.append(k) or {"outcome": "replanned"})
    monkeypatch.setattr(occ, "load_objective", lambda *a, **k: pytest.fail("stale check must not run"))
    out = occ.replan_due_objectives(_Client(), org_id="org")
    assert out == {"scanned": 1, "replanned": 1} and seen[0]["trigger"] == "schedule"


# --- the successor records the shortfall it answers, without gating a revision that acted ------

COUNT_CONTRACT = {"metricKey": "tickets_resolved", "unit": "count", "direction": "increase",
                  "definitionConfirmed": True, "target": {"value": 3, "period": "week"}}


def _verified_count_progress(now):
    return {"revisionId": REV, "metricKey": "tickets_resolved", "period": "week", "target": 3,
            "current": 1.0, "remaining": 2.0, "currentStatus": "verified",
            "metrics": [{"metricKey": "tickets_resolved", "status": "verified", "unit": "count", "value": 1.0,
                         "verifiedResultCount": 1, "latestVerifiedAt": now.isoformat()}]}


def test_the_below_target_successor_records_the_verified_shortfall(flow, monkeypatch):
    from datetime import UTC, datetime

    now = datetime(2026, 12, 9, 12, tzinfo=UTC)
    monkeypatch.setattr(occ, "load_objective", lambda *a, **k: {**_goal(), "success_metrics": {
        "contract": COUNT_CONTRACT, "continuation": {"actorId": "user-1"}}})
    flow.progress = _verified_count_progress(now)
    assert occ.replan_below_target(None, "org", OBJ, now=now)["outcome"] == "replanned"
    (call,) = flow.calls
    expected = occ._verified_shortfall_signal(flow.progress, direction="increase", unit="count", now=now)
    assert expected and call["shortfall_evidence"] == expected
    # Recorded evidence is not the same-signal gate: this revision acted and settled.
    assert call.get("shortfall_signal") is None


def test_unverified_progress_records_no_shortfall(flow):
    occ.replan_below_target(None, "org", OBJ)
    (call,) = flow.calls
    assert call["shortfall_evidence"] is None


def test_recorded_evidence_does_not_block_a_revision_that_acted(monkeypatch):
    saved: list = []
    goal = {**_goal(), "success_metrics": {"contract": {"statement": "s", "target": {}}},
            "plan": {"id": REV, "proposed_steps": [{"playKey": "a", "capabilityVendors": {}},
                                                    {"playKey": "b", "capabilityVendors": {}}],
                     "estimated_impact": {"revision": 2, "shortfallSignal": "same-evidence"}}}
    monkeypatch.setattr(occ, "load_objective", lambda *a, **k: goal)
    monkeypatch.setattr(occ, "public_brief", lambda b: {})
    monkeypatch.setattr(occ, "_save_plan", lambda *a, **k: saved.append(k) or "rev-3")
    monkeypatch.setattr(occ, "plan_objective", lambda *a, **k: {
        "contract": {}, "plan": {"steps": [{"playKey": "a", "capabilityVendors": {}}]}})
    out = occ.replan_objective(None, "org", OBJ, reason="below_target", without_result={"b"},
                               lineage={"basedOnMeasurementId": "m-3"}, shortfall_evidence="same-evidence")
    assert out["changed"] is True and saved[0]["shortfall_signal"] == "same-evidence"
    # The scheduled verified-shortfall path is still gated by the same identity.
    saved.clear()
    assert occ.replan_objective(None, "org", OBJ, reason="below_target", shortfall_signal="same-evidence") is None
    assert saved == []
