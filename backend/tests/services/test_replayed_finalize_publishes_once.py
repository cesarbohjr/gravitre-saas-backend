"""C04 b3/b4: a replayed terminal delivery adds no second ACTIONED row and no second activity row.

The ACTIONED bridge and the inbox notification use stable delivery ids
(``outcome_delivery_id``), so a replay collides on the primary key and is read
back as already delivered; the activity projection runs only for a newly
created notification. Unlike ``test_durable_outcome_delivery``, this test keeps
the real activity projection and counts ``activity_events`` rows.
"""

from uuid import uuid4

from app.core.durable_insert import outcome_delivery_id
from tests.services.test_durable_outcome_delivery import ACTOR, ORG, RUN, Memory


class _MemoryWithIds(Memory):
    """``activity_events`` rows get a server-side id, as the table default does."""

    def table(self, name):
        query = super().table(name)
        insert = query.insert

        def with_id(row):
            return (
                insert({"id": str(uuid4()), **row}) if "id" not in row else insert(row)
            )

        query.insert = with_id
        return query


def _emit(db, emitter):
    return emitter.emit_notification(
        db,
        org_id=ORG,
        user_id=ACTOR,
        event_type="run_completed",
        title="Done",
        body="Sent",
        delivery_id=outcome_delivery_id(ORG, RUN, "completed", "notification"),
        entity_ref={
            "entity_type": "connector",
            "entity_id": "hubspot",
            "result_url": "/connectors",
        },
        channel_hints={"bell": False, "email": False},
    )


def test_replayed_notification_projects_one_activity_row(monkeypatch):
    from app.services import notification_emitter as emitter
    from app.services import notification_preference_service as prefs

    monkeypatch.setattr(prefs, "channel_enabled", lambda *_: False)
    monkeypatch.setattr(prefs, "held_by_quiet_hours", lambda *_: False)
    db = _MemoryWithIds()
    first, second = _emit(db, emitter), _emit(db, emitter)
    assert first == second == outcome_delivery_id(ORG, RUN, "completed", "notification")
    assert len(db.rows["notifications"]) == 1
    activity = list(db.rows["activity_events"].values())
    assert len(activity) == 1
    assert (activity[0]["source"], activity[0]["metadata"]["notification_id"]) == (
        "connector_write",
        first,
    )


def test_replayed_actioned_bridge_for_a_non_objective_write_keeps_one_row():
    from app.plays.outcomes import (
        BusinessResultStatus,
        PlayBusinessResult,
        record_play_business_result,
    )

    db = Memory()
    result = PlayBusinessResult(
        org_id=ORG,
        play_key="sales",
        play_version="1",
        outcome_type="action_execution",
        status=BusinessResultStatus.ACTIONED,
        workflow_run_id=RUN,
        entity_id="deal-1",
        entity_type="deal",
        action_tools=("hubspot.deals.update",),
    )
    # No governed receipt (not an Objective write): the identity is the write's position.
    delivery = outcome_delivery_id(ORG, RUN, "actioned", "hubspot.deals.update:0")
    for _ in range(3):
        record_play_business_result(db, result, delivery_id=delivery)
    assert len(db.rows["intelligence_outcome_events"]) == 1


def test_replayed_bridge_through_the_real_writer_keeps_one_row_per_receiptless_write():
    """Drive ``_record_play_actioned_result`` itself (Nexus review of b3): two writes
    with no governed receipt, replayed, still give exactly two ACTIONED rows."""
    from app.services.execution_outcome import (
        ExecutionOutcomeEvent,
        _record_play_actioned_result,
    )

    db = Memory()
    db.rows["workflow_runs"] = {
        RUN: {
            "id": RUN,
            "org_id": ORG,
            "parameters": {"play": {"key": "sales", "version": "1"}},
        }
    }
    event = ExecutionOutcomeEvent(
        org_id=ORG,
        status="completed",
        source="api",
        run_id=RUN,
        metadata={
            "connector_output_refs": [
                {
                    "success": True,
                    "invoke_action": "hubspot.deals.update",
                    "entity_id": "deal-1",
                },
                {
                    "success": True,
                    "invoke_action": "hubspot.contacts.create",
                    "entity_id": "contact-1",
                },
            ]
        },
    )
    ts = "2026-12-19T10:00:00+00:00"
    assert _record_play_actioned_result(db, event, "completed", ts) is True
    first = dict(db.rows["intelligence_outcome_events"])
    assert len(first) == 2
    assert _record_play_actioned_result(db, event, "completed", ts) is True
    assert db.rows["intelligence_outcome_events"] == first
    assert set(first) == {
        outcome_delivery_id(ORG, RUN, "actioned", "hubspot.deals.update:0"),
        outcome_delivery_id(ORG, RUN, "actioned", "hubspot.contacts.create:1"),
    }
