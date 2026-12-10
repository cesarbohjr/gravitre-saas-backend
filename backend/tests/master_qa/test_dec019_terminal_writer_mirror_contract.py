"""DEC-019 bounded single-writer and projection-mirror regression contracts.

Offline unit boundary only; real SQL transaction/trigger and independently
observed read models remain mandatory before DEC-019 certification.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.workflows import repository


def _client():
    client = MagicMock()
    client.table.return_value.update.return_value.eq.return_value.execute.return_value = SimpleNamespace(data=[{"id": "run-1"}])
    return client


def test_update_run_uses_one_repository_writer_and_one_mirror():
    client = _client()
    with patch.object(repository, "mirror_legacy_run_to_contract") as mirror:
        repository.update_run(client, "run-1", "completed", completed_at="2026-12-03T00:00:00Z")
    client.table.assert_called_once_with("workflow_runs")
    client.table.return_value.update.assert_called_once_with({
        "status": "completed", "completed_at": "2026-12-03T00:00:00Z",
    })
    client.table.return_value.update.return_value.eq.assert_called_once_with("id", "run-1")
    mirror.assert_called_once_with(client, "run-1")


def test_failed_legacy_update_does_not_mirror_or_claim_success():
    client = _client()
    client.table.return_value.update.return_value.eq.return_value.execute.side_effect = RuntimeError("write rejected")
    with patch.object(repository, "mirror_legacy_run_to_contract") as mirror:
        with pytest.raises(RuntimeError, match="write rejected"):
            repository.update_run(client, "run-1", "completed")
    mirror.assert_not_called()


def test_mirror_failure_is_not_silently_accepted():
    client = _client()
    with patch.object(repository, "mirror_legacy_run_to_contract", side_effect=RuntimeError("mirror unavailable")):
        with pytest.raises(RuntimeError, match="mirror unavailable"):
            repository.update_run(client, "run-1", "completed")


@pytest.mark.parametrize("ack", [
    {"accepted": False, "status": "failed"},
    {"accepted": True, "status": "completed", "parameters": {}},
])
def test_atomic_outcome_does_not_invoke_legacy_mirror_after_rpc(ack):
    client = MagicMock()
    client.rpc.return_value.execute.return_value.data = ack
    with patch.object(repository, "mirror_legacy_run_to_contract") as mirror:
        result = repository.persist_run_outcome(
            client, "run-1", org_id="org-1", status="completed",
            parameters={}, completed_at="2026-12-03T00:00:00Z",
            error_message=None, approval_status=None,
            completion_proven=True, actor_id=None,
        )
    assert result == ack
    mirror.assert_not_called()
    client.rpc.assert_called_once()
    assert client.rpc.call_args.args[0] == "persist_workflow_run_outcome"


def test_atomic_outcome_rejects_missing_or_contradictory_ack():
    client = MagicMock()
    client.rpc.return_value.execute.return_value.data = {"accepted": True, "status": "failed", "parameters": {}}
    with pytest.raises(RuntimeError, match="atomic outcome proof"):
        repository.persist_run_outcome(
            client, "run-1", org_id="org-1", status="completed",
            parameters={}, completed_at="2026-12-03T00:00:00Z",
            error_message=None, approval_status=None,
            completion_proven=True, actor_id=None,
        )
