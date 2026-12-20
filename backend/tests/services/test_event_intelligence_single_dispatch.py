"""One connector write runs its event handler once.

The advisor-signal sink (``BusinessSignalsEngine.record_connector_signal``) used to
dispatch the same (connector, event_type) back into ``handle_connector_event``, so
every handled write rescheduled itself forever (and deal-stage and ticket events
re-ran the suggestion scan on every pass). The real engine and service are wired
together here; only the suggestion scan and the Supabase client are stubbed.
"""
from __future__ import annotations

import asyncio

import pytest

from app.services import business_signals_engine as bse
from app.services import event_intelligence_service as eis

EVENTS = [
    ("hubspot", "deal.stage_changed", "_handle_deal_stage_change"),
    ("stripe", "subscription.updated", "_handle_subscription_update"),
    ("zendesk", "ticket.created", "_handle_support_ticket_created"),
    ("salesforce", "opportunity.stage_changed", "_handle_generic_crm_signal"),
    ("github", "issue.opened", "_handle_generic_dev_signal"),
    ("jira", "issue.updated", "_handle_generic_dev_signal"),
]


@pytest.mark.parametrize("connector,event_type,handler", EVENTS, ids=[e[1] for e in EVENTS])
def test_one_connector_write_runs_its_handler_once(monkeypatch, connector, event_type, handler):
    calls: list[str] = []
    scans: list[str] = []
    original = getattr(eis.EventIntelligenceService, handler)

    async def counted(self, org_id, entity_id, payload):
        calls.append(handler)
        await original(self, org_id, entity_id, payload)

    class _Suggestions:
        async def detect_suggestions_for_org(self, org_id):
            scans.append(org_id)

    monkeypatch.setattr(eis.EventIntelligenceService, handler, counted)
    monkeypatch.setattr("app.services.optimization_suggestion_service.get_optimization_suggestion_service",
                        lambda *_a, **_k: _Suggestions())
    monkeypatch.setattr(bse, "get_supabase_client", lambda *_a, **_k: None, raising=False)
    monkeypatch.setattr(eis, "get_supabase_client", lambda *_a, **_k: None, raising=False)

    async def drive():
        service = eis.get_event_intelligence_service()
        payload = {"connector": connector, "event_type": event_type}
        await service.handle_connector_event("org-1", connector, event_type, "entity-1", payload)
        for _ in range(50):  # long enough for any re-dispatch to show up
            await asyncio.sleep(0)
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for task in pending:
            task.cancel()
        return len(pending)

    pending = asyncio.run(drive())
    assert calls == [handler]
    assert pending == 0
    if event_type in {"deal.stage_changed", "ticket.created"}:
        assert scans == ["org-1"]
