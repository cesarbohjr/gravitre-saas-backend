"""The legacy production reader must not receive newly protected effects."""
from unittest.mock import Mock

import pytest

from app.services import play_outcome_measurement as measurement


@pytest.mark.parametrize("marker", [
    {"nexus_core_receipt_id": "receipt", "nexus_environment_id": "environment"},
    {"nexus_environment_id": None},
    {"core_run_environment_id": "environment"},
])
def test_background_scan_never_borrows_production_scope(monkeypatch, marker):
    row = {"id": "guarded", "org_id": "fixture-org", "metadata": marker}
    build = Mock()
    process = Mock()
    monkeypatch.setattr(measurement, "_actioned_rows", lambda *_args, **_kwargs: [row])
    monkeypatch.setattr(measurement, "tool_reader", build)
    monkeypatch.setattr(measurement, "measure_actioned_row", process)
    summary = measurement.measure_pending_play_results(object(), org_id="fixture-org")
    assert summary["verified"] == 0
    assert summary["pending"] == 1
    assert summary["exceptions"][0]["kind"] == "scoped_reader_required"
    build.assert_not_called()
    process.assert_not_called()


def test_unscoped_webhook_read_cannot_follow_a_trusted_receipt(monkeypatch):
    row = {"id": "guarded", "org_id": "fixture-org", "metadata": {"nexus_core_receipt_id": "receipt"}}
    build = Mock()
    process = Mock()
    monkeypatch.setattr(measurement, "_actioned_rows", lambda *_args, **_kwargs: [row])
    monkeypatch.setattr(measurement, "tool_reader", build)
    monkeypatch.setattr(measurement, "measure_actioned_row", process)
    assert measurement.measure_record_now(
        object(), "fixture-org", system="hubspot", record_type="contact", record_id="fixture-contact",
    ) == 0
    build.assert_not_called()
    process.assert_not_called()


def test_injected_disposable_reader_still_works_and_legacy_reader_is_reused(monkeypatch):
    protected = {"id": "guarded", "org_id": "fixture-org", "metadata": {"nexus_core_receipt_id": "receipt"}}
    legacy = {"id": "legacy", "org_id": "fixture-org", "metadata": {}}
    legacy_reader, fixture_reader = Mock(), Mock()
    build = Mock(return_value=legacy_reader)
    process = Mock(side_effect=lambda *_args, **_kwargs: measurement.MeasurementSummary(verified=1))
    monkeypatch.setattr(measurement, "_actioned_rows", lambda *_args, **_kwargs: [protected, legacy, legacy])
    monkeypatch.setattr(measurement, "tool_reader", build)
    monkeypatch.setattr(measurement, "measure_actioned_row", process)
    fixture = object()
    actual = measurement.measure_pending_play_results(fixture, org_id="fixture-org")
    assert actual["verified"] == 2 and actual["pending"] == 1
    build.assert_called_once_with(fixture, "fixture-org", None)
    assert [c.kwargs["reader"] for c in process.call_args_list] == [legacy_reader, legacy_reader]
    build.reset_mock()
    process.reset_mock()
    assert measurement.measure_pending_play_results(fixture, reader=fixture_reader)["verified"] == 3
    assert [c.kwargs["reader"] for c in process.call_args_list] == [fixture_reader, fixture_reader, fixture_reader]
    build.assert_not_called()
