"""Provider retries of the same webhook event do not start duplicate workflow runs."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

import app.services.event_triggered_runs as etr
from app.services.event_triggered_runs import (
    CLAIMED,
    DUPLICATE,
    UNAVAILABLE,
    claim_webhook_event,
    raise_if_retryable,
    start_event_triggered_run,
)
from app.services.hubspot_trigger_service import hubspot_event_id
from app.services.pagerduty_trigger_service import pagerduty_event_id
from app.services.salesforce_trigger_service import salesforce_event_id
from app.services.segment_trigger_service import segment_event_id

SETTINGS = SimpleNamespace(
    policy_allowed_envs="", policy_max_steps=0, policy_max_runtime_seconds=0, disable_connectors=False
)
READ_ONLY = {"schema_version": "v1", "steps": [{"id": "s1", "name": "Note", "type": "noop"}]}


class _Receipts:
    """In-memory webhook_event_receipts with insert-on-conflict-do-nothing semantics."""

    def __init__(self, *, error: Exception | None = None) -> None:
        self.keys: set[tuple[str, str, str]] = set()
        self.error = error

    def client(self) -> MagicMock:
        client = MagicMock()

        def table(name):
            mock = MagicMock()
            if name != "webhook_event_receipts":
                return mock

            def upsert(row, **_kwargs):
                chain = MagicMock()

                def execute():
                    if self.error is not None:
                        raise self.error
                    key = (row["org_id"], row["provider"], row["event_id"])
                    if key in self.keys:
                        return SimpleNamespace(data=[])
                    self.keys.add(key)
                    return SimpleNamespace(data=[row])

                chain.execute.side_effect = execute
                return chain

            def delete():
                filters: dict[str, str] = {}
                chain = MagicMock()

                def eq(col, val):
                    filters[col] = val
                    return chain

                def execute():
                    self.keys.discard((filters.get("org_id"), filters.get("provider"), filters.get("event_id")))
                    return SimpleNamespace(data=[])

                chain.eq.side_effect = eq
                chain.execute.side_effect = execute
                return chain

            mock.upsert.side_effect = upsert
            mock.delete.side_effect = delete
            return mock

        client.table.side_effect = table
        return client


async def _start(client, *, event_id, workflow_id="wf-1", execution=None, create_side_effect=None):
    execution = execution or AsyncMock()
    execution.execute_workflow = AsyncMock(return_value=SimpleNamespace(status="completed"))
    with (
        patch("app.workflows.policy.resolve_policy", return_value=(0, [])),
        patch(
            "app.services.event_triggered_runs.create_execute_run",
            return_value={"id": "run-1"},
            side_effect=create_side_effect,
        ),
        patch("app.billing.service.get_plan_for_org", return_value={}),
    ):
        out = await start_event_triggered_run(
            SETTINGS,
            client,
            org_id="org-1",
            workflow_id=workflow_id,
            definition=READ_ONLY,
            parameters={"event": "x"},
            actor_id="user-1",
            trigger_type="hubspot",
            source="hubspot_trigger",
            execution_service=execution,
            provider_event_id=event_id,
        )
    return out, execution


@pytest.mark.asyncio
async def test_retry_of_same_event_is_skipped() -> None:
    receipts = _Receipts()
    first, ex1 = await _start(receipts.client(), event_id="evt-1")
    second, ex2 = await _start(receipts.client(), event_id="evt-1")
    assert first["status"] == "completed"
    assert second == {"workflow_id": "wf-1", "status": "skipped", "reason": "duplicate_event"}
    ex1.execute_workflow.assert_awaited_once()
    ex2.execute_workflow.assert_not_called()
    assert receipts.keys == {("org-1", "hubspot", "evt-1:wf-1")}


@pytest.mark.asyncio
async def test_same_event_fans_out_to_each_workflow_once() -> None:
    receipts = _Receipts()
    a, _ = await _start(receipts.client(), event_id="evt-1", workflow_id="wf-a")
    b, _ = await _start(receipts.client(), event_id="evt-1", workflow_id="wf-b")
    assert a["status"] == "completed" and b["status"] == "completed"


@pytest.mark.asyncio
async def test_no_event_id_means_no_dedupe() -> None:
    receipts = _Receipts()
    first, _ = await _start(receipts.client(), event_id=None)
    second, _ = await _start(receipts.client(), event_id=None)
    assert first["status"] == second["status"] == "completed"
    assert receipts.keys == set()


@pytest.mark.asyncio
async def test_missing_receipts_table_fails_closed_and_asks_for_retry() -> None:
    etr._receipts_table_missing_logged = False
    receipts = _Receipts(error=Exception("{'code': 'PGRST205', 'message': 'Could not find the table'}"))
    out, ex = await _start(receipts.client(), event_id="evt-1")
    assert out["status"] == "failed" and out["retryable"] is True
    ex.execute_workflow.assert_not_called()
    assert etr._receipts_table_missing_logged is True


@pytest.mark.asyncio
async def test_receipt_write_failure_fails_closed() -> None:
    receipts = _Receipts(error=Exception("connection reset"))
    out, ex = await _start(receipts.client(), event_id="evt-1")
    assert out == {
        "workflow_id": "wf-1",
        "status": "failed",
        "reason": "event_receipt_unavailable",
        "retryable": True,
    }
    ex.execute_workflow.assert_not_called()


def test_retryable_outcome_answers_503() -> None:
    raise_if_retryable([{"status": "completed"}, {"status": "skipped"}])
    with pytest.raises(HTTPException) as err:
        raise_if_retryable([{"status": "completed"}, {"status": "failed", "retryable": True}])
    assert err.value.status_code == 503


@pytest.mark.asyncio
async def test_a_run_whose_creation_was_not_confirmed_is_asked_for_again_and_never_runs_twice() -> None:
    """The sender's next try carries the same run id, so the database refuses it if the first one was written."""
    receipts = _Receipts()
    first, ex = await _start(receipts.client(), event_id="evt-1", create_side_effect=RuntimeError("timeout after insert"))
    assert (first["reason"], first["retryable"]) == ("start_unconfirmed", True)
    ex.execute_workflow.assert_not_called()
    retry, ex = await _start(receipts.client(), event_id="evt-1", create_side_effect=_Refused("workflow_runs_pkey"))
    assert retry["reason"] == "duplicate_event"
    ex.execute_workflow.assert_not_called()


@pytest.mark.asyncio
async def test_concurrent_deliveries_start_one_run() -> None:
    import asyncio

    receipts = _Receipts()
    results = await asyncio.gather(*[_start(receipts.client(), event_id="evt-7") for _ in range(5)])
    statuses = sorted(out["status"] for out, _ in results)
    assert statuses == ["completed", "skipped", "skipped", "skipped", "skipped"]
    assert sum(ex.execute_workflow.await_count for _, ex in results) == 1


def test_claim_reports_conflict() -> None:
    receipts = _Receipts()
    assert claim_webhook_event(receipts.client(), org_id="o", provider="segment", event_id="m-1") == CLAIMED
    assert claim_webhook_event(receipts.client(), org_id="o", provider="segment", event_id="m-1") == DUPLICATE
    assert claim_webhook_event(receipts.client(), org_id="o2", provider="segment", event_id="m-1") == CLAIMED
    failing = _Receipts(error=Exception("boom"))
    assert claim_webhook_event(failing.client(), org_id="o", provider="segment", event_id="m-2") == UNAVAILABLE


def test_provider_event_ids() -> None:
    assert hubspot_event_id({"eventId": 42, "portalId": 1}) == "42"
    assert hubspot_event_id({"portalId": 1}) is None
    sent = {"eventId": 42, "subscriptionId": 7, "subscriptionType": "deal.propertyChange", "objectId": 9, "propertyName": "dealstage", "occurredAt": 1000, "attemptNumber": 0}
    assert hubspot_event_id(sent) == hubspot_event_id({**sent, "attemptNumber": 3})
    for other in ({"objectId": 10}, {"occurredAt": 1001}, {"propertyName": "amount"}, {"subscriptionType": "deal.creation"}):
        assert hubspot_event_id({**sent, **other}) != hubspot_event_id(sent)
    assert segment_event_id({"messageId": "ajs-1", "type": "track"}) == "ajs-1"
    assert pagerduty_event_id({"event": {"id": "01ABC", "event_type": "incident.triggered"}}) == "01ABC"
    assert pagerduty_event_id({"id": "msg-1", "event": "incident.trigger"}) == "msg-1"
    assert salesforce_event_id({"eventId": "sf-1", "event": "lead.created"}) == "sf-1"
    assert salesforce_event_id({"event": "lead.created", "recordId": "00Q"}) is None


@pytest.mark.asyncio
async def test_receipt_released_when_policy_lookup_fails() -> None:
    from app.workflows.policy import PolicyResolutionError

    receipts = _Receipts()
    with (
        patch("app.workflows.policy.resolve_policy", side_effect=PolicyResolutionError("down")),
        patch("app.billing.service.get_plan_for_org", return_value={}),
    ):
        out = await start_event_triggered_run(
            SETTINGS,
            receipts.client(),
            org_id="org-1",
            workflow_id="wf-1",
            definition=READ_ONLY,
            parameters={"event": "x"},
            actor_id="user-1",
            trigger_type="hubspot",
            source="hubspot_trigger",
            provider_event_id="evt-9",
        )
    assert out["status"] == "failed"
    assert ("org-1", "hubspot", "evt-9:wf-1") not in receipts.keys


class _RejectedInsert(Exception):
    """Shape of postgrest.APIError for a check-constraint violation."""

    code = "23514"


@pytest.mark.asyncio
async def test_receipt_released_when_the_database_rejects_the_run_insert() -> None:
    """A refused insert created nothing: the provider's retry must be able to run.

    Salesforce/Segment/PagerDuty runs were refused by workflow_runs_trigger_type_check
    and the kept receipt then skipped every retry, losing the event.
    """
    receipts = _Receipts()
    with pytest.raises(_RejectedInsert):
        await _start(
            receipts.client(),
            event_id="evt-1",
            create_side_effect=_RejectedInsert('new row violates check constraint "workflow_runs_trigger_type_check"'),
        )
    assert ("org-1", "hubspot", "evt-1:wf-1") not in receipts.keys
    retry, ex = await _start(receipts.client(), event_id="evt-1")
    assert retry["status"] == "completed"
    ex.execute_workflow.assert_awaited_once()


class _Refused(Exception):
    def __init__(self, index: str) -> None:
        self.code = "23505"
        super().__init__(f'duplicate key value violates unique constraint "{index}"')


@pytest.mark.asyncio
@pytest.mark.parametrize("waits_for_approval", [False, True])
async def test_an_event_for_a_busy_workflow_is_kept_for_the_senders_next_try(monkeypatch, waits_for_approval):
    """One run of a workflow may be open at a time. The event it refused used to count as handled, so it was lost."""
    import app.operators  # noqa: F401
    import app.routers.workflows as workflows

    receipts, busy, started = _Receipts(), [True], []

    def create(**kwargs):
        if busy[0]:
            raise _Refused("idx_workflow_runs_active_unique")
        started.append(kwargs)
        raise RuntimeError("far enough")

    monkeypatch.setattr(etr, "get_active_workflow_version", lambda *_a, **_k: {"id": "v", "definition": READ_ONLY})
    monkeypatch.setattr(etr, "create_execute_run", create)
    monkeypatch.setattr(workflows, "create_execute_run", create)
    monkeypatch.setattr(workflows, "check_concurrency", lambda *_a, **_k: "run-open" if busy[0] else None)
    monkeypatch.setattr("app.workflows.policy.resolve_policy", lambda *_a, **_k: (1 if waits_for_approval else 0, ["admin"]))
    monkeypatch.setattr("app.billing.service.get_plan_for_org", lambda *_a, **_k: {})
    monkeypatch.setattr("app.billing.entitlement_service.assert_org_can_start_work", lambda *_a, **_k: None)
    monkeypatch.setattr("app.services.org_approval_rules.required_approvals_for_definition", lambda _c, _o, _d, n: n)

    async def deliver(event_id):
        return await start_event_triggered_run(SETTINGS, receipts.client(), org_id="org-1", workflow_id="wf-1", definition=READ_ONLY, parameters={},
                                               actor_id="user-1", trigger_type="hubspot", source="hubspot_trigger", provider_event_id=event_id)

    refused = await deliver("e1")
    assert refused == {"workflow_id": "wf-1", "status": "failed", "reason": "workflow_busy", "retryable": True}
    with pytest.raises(HTTPException) as answer:
        raise_if_retryable([refused])
    assert answer.value.status_code == 503 and receipts.keys == set()
    # Without an id a repeat can't be recognised, so none is asked for.
    assert await deliver(None) == {"workflow_id": "wf-1", "status": "skipped", "reason": "workflow_busy"}

    busy[0] = False
    assert (await deliver("e1"))["reason"] == "start_unconfirmed"
    # That insert's outcome isn't known. A further try asks for the same run, which the database allows once.
    await deliver("e1")
    assert len({run["event_run_id"] for run in started}) == 1 and len(started) == 2
