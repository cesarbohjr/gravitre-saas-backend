"""Audit/inbox delivery contracts for the canonical outcome writer."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from app.core.durable_insert import outcome_delivery_id
from app.services import notification_emitter as emitter
from app.services import notification_preference_service as prefs
from app.services.execution_outcome import (
    ExecutionOutcomeEvent, _emit_notification, _write_audit,
)
from app.workflows import audit

ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
RUN = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
ACTOR = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


class UniqueConflict(Exception):
    code = "23505"


class Memory:
    def __init__(self):
        self.rows = {}
        self.unavailable = set()
        self.lost_ack = set()

    def table(self, name):
        memory = self

        class Query:
            def __init__(self):
                self.payload = None
                self.filters = {}

            def insert(self, row):
                self.payload = deepcopy(row)
                return self

            def select(self, *_):
                return self

            def eq(self, key, value):
                self.filters[key] = value
                return self

            def limit(self, *_):
                return self

            def execute(self):
                rows = memory.rows.setdefault(name, {})
                if self.payload is not None:
                    if name in memory.unavailable:
                        raise RuntimeError("storage unavailable")
                    row = self.payload
                    row.setdefault("id", str(uuid4()))
                    if row["id"] in rows:
                        raise UniqueConflict()
                    rows[row["id"]] = deepcopy(row)
                    data = [] if name in memory.lost_ack else [deepcopy(row)]
                    return SimpleNamespace(data=data)
                return SimpleNamespace(data=[
                    deepcopy(row) for row in rows.values()
                    if all(row.get(key) == value for key, value in self.filters.items())
                ])

        return Query()


class TestDurableOutcomeChannels(unittest.TestCase):
    def setUp(self):
        self.db = Memory()
        self.event = ExecutionOutcomeEvent(
            org_id=ORG, actor_id=ACTOR, run_id=RUN, status="completed", source="worker",
            channel_hints={"bell": True, "email": True},
        )
        self.addCleanup(patch.stopall)
        patch.object(audit, "_get_org_pii_mode", return_value="standard").start()
        self.export = patch.object(audit, "_schedule_siem_dispatch").start()
        patch.object(prefs, "channel_enabled", return_value=True).start()
        patch.object(prefs, "held_by_quiet_hours", return_value=False).start()
        self.optional = [patch.object(emitter, name).start() for name in (
            "_send_email_if_configured", "_send_slack_dm_if_configured",
            "_publish_live_notification", "_record_connector_activity",
        )]
        patch.object(emitter, "_still_belongs", return_value=True).start()

    def test_replayed_audit_is_single_dual_write(self):
        for _ in range(2):
            self.assertEqual(_write_audit(self.db, self.event, "completed"),
                             "workflow.execute.completed")
        key = outcome_delivery_id(ORG, RUN, "completed", "audit")
        self.assertEqual(set(self.db.rows["audit_events"]), {key})
        self.assertEqual(set(self.db.rows["audit_logs"]), {key})
        self.export.assert_called_once()

    def test_partial_audit_storage_failure_retries_only_missing_effect(self):
        self.db.unavailable.add("audit_events")
        self.assertIsNone(_write_audit(self.db, self.event, "completed"))
        self.assertEqual(len(self.db.rows["audit_logs"]), 1)
        self.db.unavailable.clear()
        self.assertEqual(_write_audit(self.db, self.event, "completed"),
                         "workflow.execute.completed")
        self.assertEqual(len(self.db.rows["audit_events"]), 1)
        self.assertEqual(len(self.db.rows["audit_logs"]), 1)
        self.export.assert_called_once()

    def test_lost_audit_acknowledgement_never_inserts_second_row(self):
        self.db.lost_ack.add("audit_logs")
        self.assertIsNone(_write_audit(self.db, self.event, "completed"))
        self.assertEqual(_write_audit(self.db, self.event, "completed"),
                         "workflow.execute.completed")
        self.assertEqual(len(self.db.rows["audit_logs"]), 1)
        self.assertEqual(len(self.db.rows["audit_events"]), 1)
        self.export.assert_not_called()

    def test_audit_wrong_actor_is_not_acknowledged(self):
        self.assertTrue(_write_audit(self.db, self.event, "completed"))
        key = outcome_delivery_id(ORG, RUN, "completed", "audit")
        self.db.rows["audit_logs"][key]["actor_id"] = RUN
        self.assertIsNone(_write_audit(self.db, self.event, "completed"))

    def test_speculative_audit_is_not_acknowledged_before_adoption(self):
        with patch("app.services.speculative_execution.defer_if_speculative",
                   return_value=True) as defer:
            self.assertIsNone(_write_audit(self.db, self.event, "completed"))
        self.assertEqual(defer.call_args.kwargs["delivery_id"],
                         outcome_delivery_id(ORG, RUN, "completed", "audit"))
        self.assertFalse(self.db.rows)

    def test_inbox_replay_preserves_read_state_and_optional_channels(self):
        self.assertEqual(_emit_notification(self.db, self.event, "completed"), "run_completed")
        key = outcome_delivery_id(ORG, RUN, "completed", "notification")
        self.db.rows["notifications"][key]["is_read"] = True
        self.assertEqual(_emit_notification(self.db, self.event, "completed"), "run_completed")
        self.assertEqual(len(self.db.rows["notifications"]), 1)
        self.assertTrue(self.db.rows["notifications"][key]["is_read"])
        for callback in self.optional:
            callback.assert_called_once()

    def test_inbox_lost_acknowledgement_recovers_without_optional_replay(self):
        self.db.lost_ack.add("notifications")
        self.assertIsNone(_emit_notification(self.db, self.event, "completed"))
        self.assertEqual(_emit_notification(self.db, self.event, "completed"), "run_completed")
        self.assertEqual(len(self.db.rows["notifications"]), 1)
        for callback in self.optional:
            callback.assert_not_called()

    def test_inbox_wrong_user_or_tenant_is_not_acknowledged(self):
        self.assertTrue(_emit_notification(self.db, self.event, "completed"))
        key = outcome_delivery_id(ORG, RUN, "completed", "notification")
        row = self.db.rows["notifications"][key]
        row["user_id"] = RUN
        self.assertIsNone(_emit_notification(self.db, self.event, "completed"))
        row["user_id"] = ACTOR
        row["org_id"] = RUN
        self.assertIsNone(_emit_notification(self.db, self.event, "completed"))
        self.assertEqual(len(self.db.rows["notifications"]), 1)
        for callback in self.optional:
            callback.assert_called_once()

    def test_inbox_failed_write_is_not_acknowledged(self):
        self.db.unavailable.add("notifications")
        self.assertIsNone(_emit_notification(self.db, self.event, "completed"))
        for callback in self.optional:
            callback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
