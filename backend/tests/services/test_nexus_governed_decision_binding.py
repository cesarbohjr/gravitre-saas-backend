from dataclasses import replace
from unittest import TestCase

from app.services.nexus_governed_decision_binding import (
    Actioned,
    Attribution,
    Boundary,
    Decision,
    Eligibility,
    Receipt,
    Scope,
    SourceRecord,
    Step,
    VerifiedResult,
    resolve_attribution,
)


class TestGovernedDecisionBinding(TestCase):
    def setUp(self):
        self.boundary = Boundary("org-1", "sandbox")
        self.scope = Scope(self.boundary, "model-selector", "v2", "sales:objective_review")
        self.source = SourceRecord("connector-1", "deal", "deal-1")
        step_1 = Step("run-1", "plan-1", 3, "step-1")
        step_2 = replace(step_1, step_id="step-2")
        self.events = [
            Actioned(self.boundary, "event-1", "receipt-1", step_1, "action-1", "update", self.source),
            Actioned(self.boundary, "event-2", "receipt-2", step_2, "action-2", "update", self.source),
        ]
        self.receipts = [
            Receipt(self.boundary, "receipt-1", step_1, "action-1", "update", self.source, "decision-1", 1, 1, "finalized", True),
            Receipt(self.boundary, "receipt-2", step_2, "action-2", "update", self.source, "decision-2", 2, 2, "finalized", True),
        ]
        eligible = frozenset({"llm:fast", "llm:standard"})
        self.decisions = [
            Decision(self.scope, "decision-1", step_1, "llm:standard", eligible),
            Decision(self.scope, "decision-2", step_2, "llm:fast", eligible),
        ]
        self.result = VerifiedResult(self.boundary, "result-1", "event-2", "run-1", self.source, True, "success")
        self.eligibility = Eligibility(self.scope, eligible, True, True)

    def resolve(self, result=None, **overrides):
        records = dict(actioned=self.events, receipts=self.receipts, decisions=self.decisions, eligibility=self.eligibility)
        return resolve_attribution(self.result if result is None else result, **(records | overrides))

    def test_two_legitimate_writes_to_same_entity_credit_only_the_exact_step(self):
        expected = Attribution(self.scope, "decision-2", "receipt-2", "result-1", "llm:fast", "success")
        self.assertEqual(self.resolve(), expected)
        self.assertEqual(self.resolve(receipts=reversed(self.receipts)), expected)
        self.assertEqual(self.resolve(), expected)  # Stable identity, not a persistence dedup claim.
        failed = replace(self.result, verdict="failure")
        self.assertEqual(self.resolve(failed), replace(expected, verdict="failure"))

    def test_no_fallback_to_another_write_or_plan_revision(self):
        event = self.events[1]
        for change in (
            dict(receipt_id="receipt-1"),
            dict(logical_action_id="action-1"),
            dict(action_key="create"),
            dict(authority=replace(event.authority, revision=4)),
        ):
            with self.subTest(change=change):
                self.assertIsNone(self.resolve(actioned=[self.events[0], replace(event, **change)]))

    def test_requires_finalized_verified_receipt_at_exact_dispatch_generation(self):
        receipt = self.receipts[1]
        for change in (
            dict(status="uncertain"), dict(status="failed"), dict(verified_write=False),
            dict(dispatched_generation=0), dict(finalized_generation=1),
            dict(dispatched_generation=True, finalized_generation=True),
            dict(decision_id="decision-1"),
        ):
            with self.subTest(change=change):
                self.assertIsNone(self.resolve(receipts=[self.receipts[0], replace(receipt, **change)]))
        for change in (dict(independently_verified=False), dict(verdict="accepted"), dict(evidence_id="")):
            with self.subTest(change=change):
                self.assertIsNone(self.resolve(replace(self.result, **change)))

    def test_exact_boundary_consumer_version_and_segment_no_broadening(self):
        for scope in (
            replace(self.scope, boundary=Boundary("org-2", "sandbox")),
            replace(self.scope, boundary=Boundary("org-1", "production")),
            replace(self.scope, consumer="route-selector"),
            replace(self.scope, policy_version="v3"),
            replace(self.scope, segment_key="sales"),
            replace(self.scope, segment_key="sales:renewal"),
            replace(self.scope, segment_key="sales:objective_review "),
        ):
            with self.subTest(scope=scope):
                self.assertIsNone(self.resolve(eligibility=replace(self.eligibility, scope=scope)))

    def test_requires_same_source_record_and_current_consent_and_eligibility(self):
        for field, value in (("record_type", "ticket"), ("connector_id", "other"), ("record_id", "deal-2")):
            with self.subTest(field=field):
                self.assertIsNone(self.resolve(replace(self.result, source=replace(self.source, **{field: value}))))
        for change in (
            dict(consent=False), dict(lifecycle_eligible=False), dict(permitted_keys=frozenset({"llm:standard"})),
        ):
            with self.subTest(change=change):
                self.assertIsNone(self.resolve(eligibility=replace(self.eligibility, **change)))
        self.assertIsNone(self.resolve(decisions=[replace(self.decisions[1], eligible_keys=frozenset())]))

    def test_missing_and_ambiguous_references_fail_closed(self):
        for key, rows in (("actioned", self.events), ("receipts", self.receipts), ("decisions", self.decisions)):
            with self.subTest(key=key):
                self.assertIsNone(self.resolve(**{key: rows[:1]}))
                self.assertIsNone(self.resolve(**{key: [*rows, rows[1]]}))

    def test_boundaries_on_intermediate_records_cannot_be_skipped(self):
        for key, rows in (("actioned", self.events), ("receipts", self.receipts)):
            for boundary in (Boundary("org-1", "production"), Boundary("org-2", "sandbox")):
                with self.subTest(key=key, boundary=boundary):
                    self.assertIsNone(self.resolve(**{key: [replace(rows[1], boundary=boundary)]}))
