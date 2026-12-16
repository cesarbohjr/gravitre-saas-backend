"""Terminal delivery retry semantics; storage and external channels are controlled."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.services import execution_outcome as outcome
from app.workflows import repository


class Store:
    def __init__(self):
        self.row = {"status": "running", "parameters": {}}

    def table(self, name):
        assert name == "workflow_runs"
        return self

    def select(self, *_):
        return self

    def eq(self, *_):
        return self

    def limit(self, *_):
        return self

    def execute(self):
        return SimpleNamespace(data=[deepcopy(self.row)])

    def rpc(self, name, args):
        from tests.services.outcome_rpc_fake import outcome_rpc
        return outcome_rpc(self.row, name, args)


@pytest.fixture
def delivery(monkeypatch):
    store = Store()
    calls = {name: 0 for name in ("audit", "notification", "learning")}
    failed = set()

    monkeypatch.setattr(outcome, "_resolve_workflow_id", lambda *_: "workflow-test")

    def handler(name):
        def invoke(*_):
            calls[name] += 1
            if name in failed:
                raise RuntimeError("delivery unavailable")
            return name
        return invoke

    for function, name in (("_write_audit", "audit"), ("_emit_notification", "notification"),
                            ("_record_learning", "learning")):
        monkeypatch.setattr(outcome, function, handler(name))

    def finalize(status="completed", metadata=None):
        return outcome.finalize_execution_outcome(
            store, org_id="org-test", status=status, source="api", actor_id="actor-test",
            run_id="run-test", workflow_id="workflow-test",
            verified_output=outcome.VerifiedOutputRef(summary="Isolated result"),
            metadata=metadata or {},
        )
    return store, calls, failed, finalize


@pytest.mark.parametrize("failed_channel", ["audit", "notification", "learning"])
def test_restart_retries_only_missing_durable_channel(delivery, failed_channel):
    store, calls, failed, finalize = delivery
    failed.add(failed_channel)
    first = finalize()
    assert first.fanout.get("idempotent_skip") is not True
    assert store.row["parameters"]["outcome_finalized"] is False
    assert store.row["parameters"]["outcome_fanout"]["complete"] is False
    failed.clear()
    second = finalize()
    assert all(second.fanout[key] for key in outcome._DURABLE_FANOUT_CHANNELS)
    assert store.row["parameters"]["outcome_finalized"] is True
    assert calls == {name: 2 if name == failed_channel else 1 for name in calls}
    assert finalize().fanout["idempotent_skip"] is True
    assert calls == {name: 2 if name == failed_channel else 1 for name in calls}


def test_verification_is_persisted_before_terminal_status(monkeypatch, delivery):
    store, _, _, finalize = delivery
    seen = []

    persist = repository.persist_run_outcome
    def update(c, rid, **kw):
        assert kw["parameters"]["verified_output"]["summary"] == "Isolated result"
        assert not store.row["parameters"].get("notification_emitted")
        assert not store.row["parameters"].get("outcome_finalized")
        seen.append(kw["status"])
        return persist(c, rid, **kw)

    monkeypatch.setattr(repository, "persist_run_outcome", update)
    finalize()
    assert seen == ["completed"]


def test_rollup_completion_proof_is_durable_alongside_verified_output(delivery):
    store, _, _, finalize = delivery
    proof = {"status": "completed", "unverified": 0, "verified": 2}
    assert finalize(metadata={"outcome_rollup": proof, "requires_outcome_verification": True}).status == "completed"
    assert store.row["parameters"]["outcome_rollup"] == proof
    assert store.row["parameters"]["requires_outcome_verification"] is True


def test_checkpoint_failure_is_not_a_delivery_acknowledgement(monkeypatch, delivery):
    store, _, _, finalize = delivery
    merge = repository.checkpoint_outcome_fanout

    def fail_receipt(c, rid, **kwargs):
        raise RuntimeError("receipt store unavailable")

    monkeypatch.setattr(repository, "checkpoint_outcome_fanout", fail_receipt)
    result = finalize()
    assert result.fanout["fanout_checkpoint_persisted"] is False
    assert not store.row["parameters"].get("outcome_finalized")
    event = outcome.ExecutionOutcomeEvent(org_id="org-test", status="completed", source="api", run_id="run-test")
    assert outcome._run_already_finalized(store, event) is False


@pytest.mark.parametrize("stored", ["cancelled", "failed", "partial_success"])
def test_late_success_does_not_replace_persisted_terminal_truth(delivery, stored):
    store, calls, _, finalize = delivery
    store.row["status"] = stored
    result = finalize()
    assert result.status == stored
    assert result.fanout["terminal_conflict"] is True
    assert store.row["status"] == stored
    assert calls == {name: 0 for name in calls}


def test_legacy_skip_does_not_invent_per_channel_delivery_proof(delivery):
    store, _, _, finalize = delivery
    store.row = {"status": "completed", "parameters": {"outcome_finalized": True}}
    result = finalize()
    assert result.fanout["idempotent_skip"] is True
    assert result.fanout["audit_written"] is False
    assert result.fanout["learning_recorded"] is False


@pytest.mark.parametrize("stored", ["verification_inconclusive", "flagged_for_review"])
def test_uncertain_outcome_needs_attributable_proof_before_success(delivery, stored):
    store, calls, _, finalize = delivery
    store.row["status"] = stored
    assert finalize().status == stored
    assert calls == {name: 0 for name in calls}
    result = finalize(metadata={"verification": {"verified": True, "method": "isolated_readback"}})
    assert result.status == "completed"
    assert store.row["status"] == "completed"
    assert store.row["parameters"]["outcome_finalized"] is True


@pytest.mark.parametrize("ack", [False, None, "not-a-storage-ack"])
def test_audit_channel_does_not_acknowledge_an_unstored_event(monkeypatch, ack):
    monkeypatch.setattr(repository, "emit_execute_completed", lambda *args, **kwargs: ack)
    event = outcome.ExecutionOutcomeEvent(org_id="org-test", status="completed", source="api",
                                          actor_id="actor-test", run_id="run-test")
    assert outcome._write_audit(Store(), event, "completed") is None


@pytest.mark.parametrize("notification_id", [None, "", "notification-test"])
def test_notification_channel_requires_a_durable_row_identity(monkeypatch, notification_id):
    from app.services import notification_emitter
    monkeypatch.setattr(notification_emitter, "emit_notification", lambda *args, **kwargs: notification_id)
    event = outcome.ExecutionOutcomeEvent(org_id="org-test", status="completed", source="api",
                                          actor_id="actor-test", run_id="run-test")
    result = outcome._emit_notification(Store(), event, "completed")
    assert result == ("run_completed" if notification_id else None)


@pytest.mark.parametrize("rows", [None, [], [{"id": outcome.outcome_delivery_id("org-test", "run-test", "completed", "learning")}], [{"id": "wrong-row"}]])
def test_learning_channel_requires_insert_acknowledgement(rows):
    client = SimpleNamespace(table=lambda name: SimpleNamespace(insert=lambda payload:
                             SimpleNamespace(execute=lambda: SimpleNamespace(data=rows))))
    event = outcome.ExecutionOutcomeEvent(org_id="org-test", status="completed", source="api", run_id="run-test")
    assert outcome._record_learning(client, event, "completed", "2026-01-01T00:00:00Z") == (
        "workflow_executed" if rows and rows[0]["id"] == outcome.outcome_delivery_id("org-test", "run-test", "completed", "learning") else None)


@pytest.mark.parametrize("failed_tables", [set(), {"audit_events"}, {"audit_logs"}, {"audit_events", "audit_logs"}])
def test_audit_writer_acknowledges_canonical_logs_independently_of_optional_stream(monkeypatch, failed_tables):
    from app.workflows import audit
    monkeypatch.setattr(audit, "_get_org_pii_mode", lambda *_: "standard")
    monkeypatch.setattr(audit, "_schedule_siem_dispatch", lambda *_: None)
    def table(name):
        def execute():
            if name in failed_tables:
                raise RuntimeError("storage unavailable")
            return SimpleNamespace(data=[{"id": "audit-test"}])
        return SimpleNamespace(insert=lambda row: SimpleNamespace(execute=execute))
    client = SimpleNamespace(table=table)
    assert audit.write_audit_event(
        client, "org-test", "11111111-1111-4111-8111-111111111111", "workflow.execute.completed",
        "workflow_run", "22222222-2222-4222-8222-222222222222",
    ) is ("audit_logs" not in failed_tables)


def test_optional_siem_scheduler_failure_does_not_undo_canonical_audit_ack(monkeypatch):
    from app.workflows import audit
    monkeypatch.setattr(audit, "_get_org_pii_mode", lambda *_: "standard")
    def unavailable(*_):
        raise RuntimeError("export worker unavailable")
    monkeypatch.setattr(audit, "_schedule_siem_dispatch", unavailable)
    client = SimpleNamespace(table=lambda name: SimpleNamespace(insert=lambda row:
                             SimpleNamespace(execute=lambda: SimpleNamespace(data=[{"id": "audit-test"}]))))
    assert audit.write_audit_event(client, "org-test", "actor-test", "workflow.execute.completed",
                                   "workflow_run", "run-test") is True


def test_speculative_audit_is_not_acknowledged_before_adoption(monkeypatch):
    from app.workflows import audit
    from app.services import speculative_execution
    monkeypatch.setattr(speculative_execution, "defer_if_speculative", lambda *args, **kwargs: True)
    def forbidden(*_):
        raise AssertionError("unadopted speculative audit reached storage")
    assert audit.write_audit_event(SimpleNamespace(table=forbidden), "org-test", "actor-test",
                                  "workflow.execute.completed", "workflow_run", "run-test") is False


def test_atomic_conflict_after_preread_suppresses_all_channels(monkeypatch, delivery):
    store, calls, _, finalize = delivery
    persist = repository.persist_run_outcome
    def cancellation_wins(client, run_id, **kwargs):
        store.row["status"] = "cancelled"
        return persist(client, run_id, **kwargs)
    monkeypatch.setattr(repository, "persist_run_outcome", cancellation_wins)
    result = finalize()
    assert result.status == "cancelled"
    assert result.fanout["terminal_conflict"] is True
    assert calls == {name: 0 for name in calls}
    assert store.row["parameters"] == {}


def test_persistence_failure_suppresses_terminal_fanout(monkeypatch, delivery):
    store, calls, _, finalize = delivery
    def unavailable(*args, **kwargs):
        raise RuntimeError("transaction unavailable")
    monkeypatch.setattr(outcome, "_persist_run", unavailable)
    result = finalize()
    assert result.status == "verification_inconclusive"
    assert result.fanout["persistence_failed"] is True
    assert not result.fanout["run_persisted"]
    assert calls == {name: 0 for name in calls}
    assert store.row["status"] == "running"


def test_same_status_retry_uses_committed_proof_and_actor(delivery):
    store, _, _, _ = delivery
    first = outcome.ExecutionOutcomeEvent(org_id="org-test", status="completed", source="api",
        run_id="run-test", actor_id="original", verified_output=outcome.VerifiedOutputRef(summary="first"))
    second = outcome.ExecutionOutcomeEvent(org_id="org-test", status="completed", source="api",
        run_id="run-test", actor_id="different", verified_output=outcome.VerifiedOutputRef(summary="late"))
    outcome._persist_run(store, first, "completed", "2026-11-16T00:00:00Z")
    outcome._persist_run(store, second, "completed", "2026-11-16T00:00:01Z")
    assert second.verified_output.summary == "first"
    assert second.actor_id == "original"
    assert store.row["parameters"]["verified_output"]["summary"] == "first"


def test_stale_checkpoint_preserves_acknowledgements_and_completion(delivery):
    store, _, _, finalize = delivery
    finalize()
    event = outcome.ExecutionOutcomeEvent(org_id="org-test", status="completed", source="api",
        run_id="run-test", actor_id="actor-test")
    stale = {key: key == "run_persisted" for key in outcome._DURABLE_FANOUT_CHANNELS}
    assert outcome._checkpoint_fanout(store, event, stale)
    assert all(stale[key] for key in outcome._DURABLE_FANOUT_CHANNELS)
    assert store.row["parameters"]["outcome_finalized"] is True


def test_checkpoint_status_conflict_never_changes_receipt(delivery):
    store, _, _, finalize = delivery
    finalize()
    before = deepcopy(store.row)
    event = outcome.ExecutionOutcomeEvent(org_id="org-test", status="failed", source="api", run_id="run-test")
    assert not outcome._checkpoint_fanout(store, event, {key: True for key in outcome._DURABLE_FANOUT_CHANNELS})
    assert store.row == before


def test_work_object_is_not_attributed_before_canonical_commit(monkeypatch, delivery):
    store, calls, _, finalize = delivery
    from app.services import work_object_service as work_objects

    observed = []
    monkeypatch.setattr(work_objects, "record_execution_work_object",
                        lambda *_a, **_k: observed.append(store.row["status"]))
    assert finalize().status == "completed"
    assert observed == ["completed"]
    assert all(calls.values())

    store.row = {"status": "running", "parameters": {}}
    observed.clear()

    def fail(*_a, **_k):
        raise RuntimeError("canonical write unavailable")

    monkeypatch.setattr(outcome, "_persist_run", fail)
    assert finalize().fanout["persistence_failed"]
    assert not observed


def test_play_failure_holds_completion_until_bridge_ack(monkeypatch, delivery):
    store, calls, _, finalize = delivery
    store.row["parameters"]["play"] = {"key": "sales-growth", "objective_id": "objective-1"}
    attempts = []

    def bridge(*_args):
        attempts.append(True)
        return len(attempts) == 2

    monkeypatch.setattr(outcome, "_record_play_actioned_result", bridge)
    meta = {"invoke_action": "hubspot.contacts.create", "verification": {"verified": True, "method": "readback"}}
    assert not finalize(metadata=meta).fanout["play_actioned_recorded"]
    assert not store.row["parameters"]["outcome_finalized"]
    assert finalize(metadata=meta).fanout["play_actioned_recorded"]
    assert store.row["parameters"]["outcome_finalized"]
    assert calls == {"audit": 1, "notification": 1, "learning": 1}
    assert finalize(metadata=meta).fanout["idempotent_skip"]
    assert len(attempts) == 2


def test_generic_retry_does_not_bypass_elected_notification(monkeypatch, delivery):
    store, calls, _, finalize = delivery
    store.row["parameters"]["verification_owns_terminal"] = True
    result = finalize()
    assert not result.fanout["notification_emitted"]
    assert calls == {"audit": 1, "notification": 0, "learning": 1}
    assert store.row["parameters"]["outcome_fanout"]["finalize_requested"]
    assert not store.row["parameters"]["outcome_finalized"]
    # The existing elected-delivery SQL calls this checkpoint when the inbox
    # insert commits; this fixture simulates only that acknowledgement.
    event = outcome.ExecutionOutcomeEvent(org_id="org-test", status="completed", source="api",
                                          actor_id="actor-test", run_id="run-test")
    receipt = {key: key in {"run_persisted", "notification_emitted"} for key in outcome._DURABLE_FANOUT_CHANNELS}
    assert outcome._checkpoint_fanout(store, event, receipt)
    assert store.row["parameters"]["outcome_finalized"]
    assert finalize().fanout["idempotent_skip"]
    assert calls["notification"] == 0


def test_existing_chat_election_requires_exact_actor_and_run():
    from unittest.mock import MagicMock
    client = MagicMock()
    query = client.table.return_value.select.return_value
    for _ in range(5):
        query = query.eq.return_value
    query.limit.return_value.execute.return_value.data = [
        {"payload": {"actor_id": "actor-test", "status": "completed"}}
    ]
    event = outcome.ExecutionOutcomeEvent(org_id="org-test", run_id="run-test", status="completed",
        source="assistant_chat", actor_id="actor-test",
        metadata={"conversation_id": "conv-test", "invoke_action": "hubspot.contacts.create"})
    committed = {"outcome_actor_id": "actor-test", "verification_owns_terminal": True,
        "conversation_id": "conv-test", "invoke_action": "hubspot.contacts.create", "verification": {"verified": True, "method": "isolated_readback"}}
    assert outcome._existing_chat_election(client, event, committed)
    assert not outcome._existing_chat_election(client, event, {**committed, "outcome_actor_id": "other"})
    assert not outcome._existing_chat_election(client, event, {**committed, "conversation_id": "other"})
    query.limit.return_value.execute.return_value.data = []
    assert not outcome._existing_chat_election(client, event, committed)


@pytest.mark.parametrize("failed_channel", ["audit", "notification", "learning"])
def test_scheduler_recovery_resumes_missing_channel_without_callback(delivery, failed_channel):
    from app.services.outcome_receipt_recovery import recover_outcome_receipt
    store, calls, failed, finalize = delivery
    store.row.update(id="run-test", org_id="org-test", workflow_id="workflow-test",
                     completed_at="2026-12-15T00:00:00Z")
    failed.add(failed_channel)
    finalize()
    failed.clear()
    assert recover_outcome_receipt(store, org_id="org-test", run_id="run-test") == "complete"
    assert calls == {name: 2 if name == failed_channel else 1 for name in calls}
    assert recover_outcome_receipt(store, org_id="org-test", run_id="run-test") == "complete"
    assert calls == {name: 2 if name == failed_channel else 1 for name in calls}
    assert recover_outcome_receipt(store, org_id="other-org", run_id="run-test") == "skipped"


def test_scheduler_does_not_take_elected_chat_notification(delivery):
    from app.services.outcome_receipt_recovery import recover_outcome_receipt
    store, calls, _, finalize = delivery
    store.row.update(id="run-test", org_id="org-test", completed_at="2026-12-15T00:00:00Z")
    store.row["parameters"]["verification_owns_terminal"] = True
    finalize()
    assert recover_outcome_receipt(store, org_id="org-test", run_id="run-test") == "pending"
    assert calls["notification"] == 0
    assert not store.row["parameters"]["outcome_finalized"]


def test_scheduler_recovery_never_touches_legacy_or_unproven_completion(delivery):
    from app.services.outcome_receipt_recovery import recover_outcome_receipt
    store, calls, _, _ = delivery
    store.row.update(id="run-test", org_id="org-test", completed_at="2026-12-15T00:00:00Z", status="completed")
    assert recover_outcome_receipt(store, org_id="org-test", run_id="run-test") == "skipped"
    store.row["parameters"].update(terminal_outcome_version=2, outcome_fanout_version=1,
        outcome_fanout={"status": "completed"}, requires_outcome_verification=True)
    assert recover_outcome_receipt(store, org_id="org-test", run_id="run-test") == "blocked"
    assert not any(calls.values())


def test_receipt_sweep_rotates_past_blocked_rows(monkeypatch):
    from app.services import outcome_receipt_recovery as recovery
    from unittest.mock import MagicMock
    client = MagicMock()
    query = client.table.return_value.select.return_value.contains.return_value.in_.return_value.lt.return_value.order.return_value
    query.limit.return_value.execute.return_value.data = [{"id": "a", "org_id": "org"}]
    query.gt.return_value.limit.return_value.execute.return_value.data = [{"id": "b", "org_id": "org"}]
    recover = MagicMock(side_effect=["blocked", "complete"])
    monkeypatch.setattr(recovery, "recover_outcome_receipt", recover)
    sweep = recovery.OutcomeReceiptRecovery(client, batch_size=1)
    assert sweep.run_once()["blocked"] == 1
    assert sweep.run_once()["complete"] == 1
    query.gt.assert_called_once_with("id", "a")
    assert recover.call_args.kwargs == {"org_id": "org", "run_id": "b"}
