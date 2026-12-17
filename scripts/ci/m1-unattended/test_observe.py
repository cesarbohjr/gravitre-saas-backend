"""Qualification observer regression, including legacy default order_index."""
import unittest
from types import SimpleNamespace
from observe import observe_recovery, target_gate_selector

def row(step, index, status="completed"):
    return {"step_id": step, "step_index": index, "order_index": 0, "status": status}

class Query:
    def __init__(self, rows): self.rows = rows
    def select(self, fields):
        cols = fields.split(",")
        self.rows = [{k:r.get(k) for k in cols} for r in self.rows]
        return self
    def eq(self, *args): return self
    def limit(self, count): self.rows = self.rows[:count]; return self
    def execute(self): return SimpleNamespace(data=self.rows)

def observed(steps):
    tables = {
        "workflow_steps": steps,
        "workflow_runs": [{"id":"run","org_id":"org","environment_id":"env","status":"completed","parameters":{"outcome_finalized":True}}],
        "write_invoke_idempotency": [{"id":"receipt","status":"completed","verified_record_id":"record","dispatch_committed_at":"time"}],
    }
    stages = {s: {"status":"done"} for s in ("G3-1_submit_objective","G3-2_plan_request_approval",
        "G3-3a_approver_approves_run","G3-3b_approved_run_researches_before_acting")}
    return observe_recovery(SimpleNamespace(table=lambda t: Query(tables[t])), org="org", environment="env",
        run="run",record="record",preview=[{"node_id":"create-opportunity"}],outcome={"engine_finalized":True,"status":"completed"},
        restart={},duplicates={"duplicate_audit_rows":0,"duplicate_credit_rows":0},arm="approve",stages=stages,
        separate=True,same_run=True,safety={"unapproved_execution":{"attempted":True,"refused":True,"recorded":True}})

class ObserverTests(unittest.TestCase):
    def test_current_runtime_sequence_despite_legacy_zero(self):
        self.assertTrue(observed([row("create-opportunity",3), row("confirm-created-opportunity",4)])["passed"])
    def test_missing_confirm_fails(self):
        self.assertFalse(observed([row("create-opportunity",3), row("other",4)])["checks"]["post_write_steps_completed"])
    def test_confirm_before_write_fails(self):
        self.assertFalse(observed([row("confirm-created-opportunity",2), row("create-opportunity",3)])["checks"]["post_write_steps_completed"])
    def test_incomplete_confirm_fails(self):
        self.assertFalse(observed([row("create-opportunity",3), row("confirm-created-opportunity",4,"pending")])["checks"]["post_write_steps_completed"])
    def test_bad_index_fails_closed(self):
        self.assertFalse(observed([row("create-opportunity",3), row("confirm-created-opportunity",None)])["checks"]["post_write_steps_completed"])
    def test_duplicate_readback_fails(self):
        self.assertFalse(observed([row("create-opportunity",3), row("confirm-created-opportunity",4),row("confirm-created-opportunity",5)])["passed"])
    def test_failed_later_step_fails(self):
        self.assertFalse(observed([row("create-opportunity",3), row("confirm-created-opportunity",4),row("later",5,"failed")])["passed"])
class TargetGateTests(unittest.TestCase):
    def setUp(self):
        self.packet={"status":"proposal","gateId":"review","currency":"USD","evidenceFingerprint":"a"*64,
                     "target":{"value":"100.50","start":"2027-01-01","endExclusive":"2027-02-01"}}
    def test_deduplicates_same_display_only(self):
        detail={"run":{"parameters":{"approval_context":{"objective_target_confirmation":self.packet}}},
                "also":{"objective_target_confirmation":self.packet}}
        self.assertEqual(target_gate_selector(detail,"100.5"),{"gateId":"review","evidenceFingerprint":"a"*64})
    def test_wrong_amount_and_unknown_and_ambiguous_fail(self):
        for detail in ({"objective_target_confirmation":self.packet | {"currency":"CAD"}},
                       {"objective_target_confirmation":{"status":"unknown"}},
                       {"objective_target_confirmation":self.packet,"other":{"objective_target_confirmation":self.packet | {"gateId":"different"}}}):
            with self.assertRaises(RuntimeError): target_gate_selector(detail,"100.5")
        with self.assertRaises(RuntimeError): target_gate_selector({"objective_target_confirmation":self.packet},"99")
if __name__ == "__main__": unittest.main()


class ReducerTests(unittest.TestCase):
    def test_strict_preapproval_counts_and_allowlisted_diagnostics(self):
        import json, pathlib, subprocess, sys, tempfile
        reducer=pathlib.Path(__file__).with_name("reduce.py")
        for reads,writes,expected in [(0,0,(True,True)),(1,0,(False,True)),(0,1,(True,False)),
                                      (False,0,(False,True)),(0,None,(True,False))]:
            with self.subTest(reads=reads,writes=writes), tempfile.TemporaryDirectory() as root:
                data={"research":{"reads_before_request":reads,"writes_before_request":writes},
                      "positive_arm":{"measurement":{"settlement_waits":["decision_excluded","private payload"]}}}
                pathlib.Path(root,"case-P-approve.json").write_text(json.dumps(data))
                proc=subprocess.run([sys.executable,str(reducer),root,"approve","sha","tree","0","0"],
                                    capture_output=True,text=True)
                self.assertEqual(proc.returncode,1)
                result=json.loads(proc.stdout)
                self.assertEqual((result["guards"]["zero_preapproval_reads"],
                                  result["guards"]["zero_preapproval_writes"]),expected)
                self.assertEqual(result["settlement_waits"],["decision_excluded"])
