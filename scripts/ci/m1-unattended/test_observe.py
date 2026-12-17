"""Qualification observer regression, including legacy default order_index."""
import unittest
from types import SimpleNamespace
from observe import observe_recovery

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
if __name__ == "__main__": unittest.main()
