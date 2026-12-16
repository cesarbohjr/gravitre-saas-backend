"""A goal's first measurement never retroactively invents a baseline."""
import pytest

from app.services import objective_baseline as ob


@pytest.mark.parametrize(("baseline", "basis"), [
    ({"value": 1200.0, "status": "verified"}, ob.BASIS_LEDGER_VALUE),
    ({"value": 0, "status": "verified"}, ob.BASIS_LEDGER_VALUE),          # a verified zero is a value
    ({"value": None, "status": "no_verified_evidence", "verifiedResultCount": 0}, ob.BASIS_NONE_YET),
    ({"value": 5.0, "status": "insufficient_data"}, ob.BASIS_NONE_YET),   # not verified, so not a basis
    ({"value": True, "status": "verified"}, ob.BASIS_NONE_YET),
    (None, ob.BASIS_NONE_YET),
])
def test_the_basis_is_a_verified_ledger_value_or_none_yet(baseline, basis):
    assert ob.baseline_basis(baseline) == basis


def test_progress_on_a_ledger_basis_is_the_change_from_the_recorded_value():
    base = {"value": 100.0, "status": "verified", "basis": ob.BASIS_LEDGER_VALUE}
    assert ob.progress_on_basis(base, 130.0, "increase")["change"] == 30.0
    assert ob.progress_on_basis(base, 80.0, "decrease")["change"] == 20.0
    assert ob.progress_on_basis(base, None, "increase")["change"] is None


def test_progress_with_no_baseline_yet_invents_no_number():
    base = {"value": None, "status": "no_verified_evidence", "verifiedResultCount": 0, "basis": ob.BASIS_NONE_YET}
    measured = ob.progress_on_basis(base, 3.0, "increase")
    assert measured["basis"] == ob.BASIS_NONE_YET and measured["change"] is None
    assert "0 verified results at confirm" in measured["measuredAs"]


def test_the_recorded_basis_is_kept_even_if_the_ledger_later_has_a_value():
    # The verdict uses the basis recorded at confirm, not one recomputed later.
    base = {"value": 40.0, "status": "verified", "basis": ob.BASIS_NONE_YET}
    measured = ob.progress_on_basis(base, 50.0, "increase")
    assert measured["basis"] == ob.BASIS_NONE_YET and measured["change"] is None
    # A contract stored before ``basis`` existed is read from its value.
    assert ob.progress_on_basis({"value": 10.0, "status": "verified"}, 12.0, "increase")["change"] == 2.0


def test_the_contract_baseline_records_its_basis(monkeypatch):
    from app.services import objective_capability_composer as composer

    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics", lambda *_a, **_k: {
        "metrics": [{"value": None, "status": "no_verified_evidence", "reason": "r", "verifiedResultCount": 0}]})
    assert composer._baseline(None, "org", "won_revenue", "month")["basis"] == ob.BASIS_NONE_YET
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics", lambda *_a, **_k: {
        "metrics": [{"value": 900.0, "status": "verified", "reason": None, "verifiedResultCount": 4}]})
    assert composer._baseline(None, "org", "won_revenue", "month")["basis"] == ob.BASIS_LEDGER_VALUE


def test_workspace_relative_target_does_not_use_org_or_foreign_baseline(monkeypatch):
    from app.services import objective_capability_composer as composer
    from app.services import objective_execution_scope as scope

    observed = []
    monkeypatch.setattr(scope, "active_environment_id", lambda *_: "workspace")
    def metric(_client, _org, **kwargs):
        observed.append(kwargs)
        return {"metrics": [{"value": 40, "status": "verified", "verifiedResultCount": 4}]}
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics", metric)
    baseline = composer._baseline(None, "org", "qualified_leads", "month", environment_name="synthetic")
    assert baseline["value"] == 40 and baseline["environmentId"] == "workspace"
    assert observed == [{"range_key": "30d", "metric_keys": ["qualified_leads"],
                         "environment_id": "workspace", "environment_name": "synthetic"}]
    monkeypatch.setattr(scope, "active_environment_id", lambda *_: None)
    assert composer._baseline(None, "org", "qualified_leads", "month", environment_name="synthetic")["value"] is None
    assert len(observed) == 1
    assert composer._baseline(None, "org", "qualified_leads", "month", environment_name="synthetic",
                              constraints={"geography": ["Canada"]})["status"] == "scope_not_verified"
    assert len(observed) == 1


def test_replaced_workspace_and_nonfinite_baseline_are_not_progress(monkeypatch):
    from app.services import objective_capability_composer as composer
    from app.services import objective_execution_scope as scope

    ids = iter(["workspace", "replacement"])
    monkeypatch.setattr(scope, "active_environment_id", lambda *_: next(ids))
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics", lambda *_a, **_k: {
        "metrics": [{"value": 40, "status": "verified", "verifiedResultCount": 4}]})
    assert composer._baseline(None, "org", "qualified_leads", "month", environment_name="synthetic")["value"] is None
    assert ob.baseline_basis({"value": float("inf"), "status": "verified"}) == ob.BASIS_NONE_YET
    assert ob.progress_on_basis({"value": 40, "status": "verified"}, float("nan"), "increase")["change"] is None


def test_real_ledger_workspace_baseline_ignores_other_workspace_and_unbound_results():
    from datetime import datetime, timezone
    from uuid import UUID
    from app.outcome_packs.memory_store import MemoryStore
    from app.services import objective_capability_composer as composer

    org, good, foreign = (str(UUID(int=i)) for i in (1, 2, 3))
    store = MemoryStore()
    store.table("environments").insert({"id": good, "org_id": org, "name": "synthetic", "is_active": True}).execute()
    now = datetime.now(timezone.utc).isoformat()
    for i, (workspace, delta) in enumerate(((good, 4), (foreign, 99), (None, 100)), start=10):
        run_id = str(UUID(int=i))
        store.table("workflow_runs").insert({"id": run_id, "org_id": org, "environment": "synthetic",
            "parameters": {"_core_objective_environment": workspace, "play": {"key": "lead-play"}}}).execute()
        store.table("intelligence_outcome_events").insert({"org_id": org, "outcome_event": "play_business_result",
            "workflow_run_id": run_id, "created_at": now, "measured_at": now,
            "metadata": {"verification_state": "VERIFIED SUCCESS", "source_of_record_verified": True, "metric_key": "qualified_leads",
                         "play_key": "lead-play", "counted_in_total": True, "claim_key": str(i),
                         "delta_value": delta, "unit": "count"}}).execute()
    baseline = composer._baseline(store, org, "qualified_leads", "month", environment_name="synthetic")
    assert baseline["value"] == 4 and baseline["environmentId"] == good
    assert baseline["verifiedResultCount"] == 1
    store.table("intelligence_outcome_events").insert({"org_id": org, "outcome_event": "play_business_result",
        "workflow_run_id": str(UUID(int=10)), "created_at": now, "measured_at": "2099-01-01T00:00:00Z",
        "metadata": {"verification_state": "VERIFIED SUCCESS", "source_of_record_verified": True, "metric_key": "qualified_leads",
                     "play_key": "lead-play", "counted_in_total": True, "claim_key": "future",
                     "delta_value": 7, "unit": "count"}}).execute()
    assert composer._baseline(store, org, "qualified_leads", "month", environment_name="synthetic")["value"] is None


def test_scoped_metric_refuses_unproven_counted_result_instead_of_partial_value():
    from datetime import datetime, timezone
    from app.services.business_metrics_service import _aggregate
    now = datetime.now(timezone.utc)
    meta = {"counted_in_total": True, "delta_value": 4, "source_of_record_verified": True}
    good = {"measured_at": now.isoformat(), "metadata": meta}
    assert _aggregate({"unit": "count"}, [good], window=(None, now))["value"] == 4
    bad = {**good, "metadata": {**meta, "source_of_record_verified": False}}
    assert _aggregate({"unit": "count"}, [good, bad], window=(None, now))["value"] is None
