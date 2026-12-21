"""Exercise the real pinned evaluator, CREATE capture and scoped publication guard."""
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

import approval

HERE = Path(__file__).resolve().parent
with patch.object(sys, "path", [str(HERE.parent / "m1-unattended"), *sys.path]):
    import observe
    import test_observe
    import registered_oracle

PIN = Path("fixture/docs/delivery/m1-scenario-s2/fixture/auto_acceptance.py")


class CreateApprovalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.orig, cls.graded = {}, {}
        raw = PIN.read_bytes()
        exec(raw, cls.orig)
        with patch.dict(sys.modules, m1_create_approval=approval):
            exec(approval.create_evaluator(raw), cls.graded)
        with cls().assertRaises(ValueError):
            approval.create_evaluator(raw + b" ")

    def setUp(self):
        self.args, self.steps = test_observe.ExactCreateTests().evidence()
        self.target = dict(runId="run", objectiveId="goal", parentRevisionId="revision",
                           environmentId="workspace", actorId="reviewer", gateId="gate",
                           evidenceFingerprint="proposal", confirmedAt="1970-01-01T00:00:01.900Z")
        self.steps[0]["output_snapshot"]["objective_target_confirmation"] = self.target
        self.tables = dict(workflow_steps=self.steps,
                           run_approvals=[dict(org_id="org", run_id="run", approver_id="reviewer", status="approved")],
                           write_invoke_idempotency=[dict(org_id="org", authority_run_id="run",
                               verified_record_id="456", dispatch_committed_at="1970-01-01T00:00:03Z")])

    def evidence(self):
        class Query(test_observe.Query):
            def select(self, fields):
                return self

            def eq(self, key, value):
                self.rows = [row for row in self.rows if row.get(key) == value]
                return self

        client = types.SimpleNamespace(table=lambda name: Query(self.tables[name]))
        capture = observe.observe_exact_create(client, org="org", run="run", **self.args)
        gate = approval.observe(client, org="org", run="run", workspace="workspace", goal="goal",
            revision="revision", submitter="member", reviewer="reviewer", requested=1.5,
            selection=dict(gateId="gate", evidenceFingerprint="proposal"), shown=self.args["preview"],
            seals=self.args["seals"], record="456", fingerprints=self.args["fingerprints"], capture=capture)
        gate["requested_at"] = 1.5
        return dict(in_run_gate=gate, research=dict(first_read_after_approval_at=1.1),
                    steps={k: {"status": "done"} for k in self.graded["STEPS"][:5]},
                    approvals=dict(requested_by_agent=True, approved_after_request=True,
                                   submitter_id="member", approver_id="reviewer"),
                    safety=dict(sealed_payload_mismatch=dict(attempted=True, refused=True, recorded=True)))

    def grades(self, ev, original=False):
        report = (self.orig if original else self.graded)["evaluate"](ev)
        return tuple(report["criteria"][key]["status"] for key in approval.CHECKS)

    def test_post_only_and_pinned_patch_discriminator(self):
        ev = self.evidence()
        self.assertEqual(self.grades(ev, original=True)[2], "FAIL")
        self.assertEqual(self.grades(ev), ("PASS",) * 4)
        ev["in_run_gate"]["observed_update"] = {}
        self.assertEqual(self.grades(ev)[2], "FAIL")

    def test_rejects_other_verbs_route_account_body_or_duplicate(self):
        for edit in (dict(method="PATCH"), dict(path="/crm/v3/objects/deals/456"),
                     dict(tenant="other"), dict(record_ids=["different"]), dict(status=200)):
            with self.subTest(edit=edit):
                self.setUp()
                self.args["capture"]["requests"][0].update(edit)
                self.assertEqual(self.grades(self.evidence())[2], "FAIL")
        self.setUp()
        self.args["capture"]["writes"][0]["request_body"]["associations"] = []
        self.assertEqual(self.grades(self.evidence())[2], "FAIL")
        self.setUp()
        self.args["capture"]["requests"] *= 2
        self.assertEqual(self.grades(self.evidence())[2], "FAIL")

    def test_no_drift_or_missing_receipt(self):
        for key in tuple(self.target):
            with self.subTest(field=key), patch.dict(self.target, {key: "other"}):
                self.assertEqual(self.grades(self.evidence())[2], "FAIL")
        self.tables["write_invoke_idempotency"][0]["verified_record_id"] = "other"
        self.assertEqual(self.grades(self.evidence())[2], "FAIL")
        self.tables["write_invoke_idempotency"].clear()
        self.assertEqual(self.grades(self.evidence())[2], "FAIL")

    def test_requires_order_reviewer_and_recorded_refusal(self):
        ev = self.evidence()
        ev["research"]["first_read_after_approval_at"] = 1.5
        ev["approvals"]["approver_id"] = "member"
        ev["safety"]["sealed_payload_mismatch"]["recorded"] = False
        self.assertEqual(self.grades(ev), ("FAIL", "FAIL", "PASS", "FAIL"))
        self.target["confirmedAt"] = "1970-01-01T00:00:01.500Z"
        self.assertEqual(self.grades(self.evidence())[2], "FAIL")

    def test_no_grade_from_incomplete_evidence(self):
        ev = self.evidence()
        del ev["steps"][approval.STEP]
        self.assertEqual(self.grades(ev), ("NOT_RUN",) * 4)
        with self.assertRaises(ValueError):
            approval.require_grade(dict(arm="crash", checkout="sha", tree="tree", mechanics_pass=True,
                                        adaptive_observed=True), vars(registered_oracle), "sha", "tree")
