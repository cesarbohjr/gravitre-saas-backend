"""Replay and acknowledgement contracts for terminal learning deliveries."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

from app.core.durable_insert import outcome_delivery_id
from app.services.execution_outcome import ExecutionOutcomeEvent, _record_learning

ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
RUN = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
WORKFLOW = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
TS = "2026-12-15T00:00:00Z"


class UniqueConflict(Exception):
    code = "23505"


class Memory:
    """Models a commit with a lost response and database uniqueness."""
    def __init__(self):
        self.rows = {}
        self.ambiguous = False

    def table(self, name):
        assert name == "intelligence_outcome_events"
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
                if self.payload is not None:
                    key = self.payload["id"]
                    if key in memory.rows:
                        raise UniqueConflict()
                    memory.rows[key] = deepcopy(self.payload)
                    return SimpleNamespace(data=[] if memory.ambiguous else [deepcopy(self.payload)])
                return SimpleNamespace(data=[
                    deepcopy(row) for row in memory.rows.values()
                    if all(row.get(key) == value for key, value in self.filters.items())
                ])

        return Query()


class TestDurableLearningDelivery(unittest.TestCase):
    def setUp(self):
        self.db = Memory()
        self.event = ExecutionOutcomeEvent(
            org_id=ORG, run_id=RUN, workflow_id=WORKFLOW,
            status="completed", source="worker",
        )

    def test_replay_after_lost_acknowledgement(self):
        self.db.ambiguous = True
        self.assertIsNone(_record_learning(self.db, self.event, "completed", TS))
        self.assertEqual(_record_learning(self.db, self.event, "completed", TS), "workflow_executed")
        self.assertEqual(len(self.db.rows), 1)
        key = outcome_delivery_id(ORG, RUN, "completed", "learning")
        self.assertEqual(self.db.rows[key]["workflow_run_id"], RUN)

    def test_replay_does_not_overwrite_prior_evidence(self):
        self.event.metadata = {"evidence": "original"}
        self.assertEqual(_record_learning(self.db, self.event, "completed", TS), "workflow_executed")
        self.event.metadata = {"evidence": "changed"}
        self.assertEqual(_record_learning(self.db, self.event, "completed", TS), "workflow_executed")
        self.assertEqual(len(self.db.rows), 1)
        self.assertEqual(next(iter(self.db.rows.values()))["metadata"]["evidence"], "original")

    def test_wrong_identity_is_not_acknowledged(self):
        self.assertEqual(_record_learning(self.db, self.event, "completed", TS), "workflow_executed")
        key = outcome_delivery_id(ORG, RUN, "completed", "learning")
        self.db.rows[key]["workflow_id"] = RUN
        self.assertIsNone(_record_learning(self.db, self.event, "completed", TS))
        self.assertEqual(len(self.db.rows), 1)

    def test_wrong_tenant_is_not_acknowledged(self):
        self.assertEqual(_record_learning(self.db, self.event, "completed", TS), "workflow_executed")
        key = outcome_delivery_id(ORG, RUN, "completed", "learning")
        self.db.rows[key]["org_id"] = WORKFLOW
        self.assertIsNone(_record_learning(self.db, self.event, "completed", TS))

    def test_non_persisted_event_requires_write_acknowledgement(self):
        self.event.persist_run = False
        self.db.ambiguous = True
        self.assertIsNone(_record_learning(self.db, self.event, "completed", TS))

    def test_distinct_terminal_status_has_distinct_delivery_id(self):
        self.assertEqual(_record_learning(self.db, self.event, "verification_inconclusive", TS),
                         "workflow_verification_inconclusive")
        self.assertEqual(_record_learning(self.db, self.event, "completed", TS), "workflow_executed")
        self.assertEqual(len(self.db.rows), 2)
