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

def observed(steps, duplicates=None):
    tables = {
        "workflow_steps": steps,
        "workflow_runs": [{"id":"run","org_id":"org","environment_id":"env","status":"completed","parameters":{"outcome_finalized":True}}],
        "write_invoke_idempotency": [{"id":"receipt","status":"completed","verified_record_id":"record","dispatch_committed_at":"time"}],
    }
    stages = {s: {"status":"done"} for s in ("G3-1_submit_objective","G3-2_plan_request_approval",
        "G3-3a_approver_approves_run","G3-3b_approved_run_researches_before_acting")}
    return observe_recovery(SimpleNamespace(table=lambda t: Query(tables[t])), org="org", environment="env",
        run="run",record="record",preview=[{"node_id":"create-opportunity"}],outcome={"engine_finalized":True,"status":"completed"},
        restart={},duplicates=duplicates or {"duplicate_audit_rows":0,"duplicate_credit_rows":0},arm="approve",stages=stages,
        separate=True,same_run=True,safety={"unapproved_execution":{"attempted":True,"refused":True,"recorded":True}})

class ObserverTests(unittest.TestCase):
    def test_duplicate_audit_still_fails_with_only_allowlisted_diagnostics(self):
        result=observed([row("create-opportunity",3),row("confirm-created-opportunity",4)],
                        {"duplicate_audit_rows":2,"duplicate_credit_rows":0,
                         "audit_completion_counts":{"tool.invoke.completed|create-opportunity|hubspot.deals.get":2,
                                                   "private-event|private-node|private-action":2}})
        self.assertFalse(result["checks"]["no_duplicate_audit"])
        self.assertEqual(result["duplicate_groups"][0]["action"],"hubspot.deals.get")
        self.assertEqual(result["duplicate_groups"][1]["action"],"other")
        self.assertNotIn("private",repr(result["duplicate_groups"]))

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
                proc=subprocess.run([sys.executable,"-I",str(reducer),root,"approve","sha","tree","0","0"],
                                    capture_output=True,text=True)
                self.assertEqual(proc.returncode,1)
                result=json.loads(proc.stdout)
                self.assertEqual((result["guards"]["zero_preapproval_reads"],
                                  result["guards"]["zero_preapproval_writes"]),expected)
                self.assertEqual(result["settlement_waits"],["decision_excluded"])


class SettlementTraceTests(unittest.TestCase):
    def test_competing_claim_identity_and_artifact_redaction(self):
        from diagnostic import observe_settlement_runs, reduce_settlement_snapshots, digest
        from uuid import UUID
        u = lambda i: str(UUID(int=i))
        org, env, goal, revision, actor = map(u, range(1, 6))
        origin, sibling, same_play, terminal, workflow, play, other_play = map(u, range(6, 13))
        def run(id, wf, pr, status, approval, user=actor):
            return {"id": id, "workflow_id": wf, "status": status, "approval_status": approval, "run_type": "execute",
                "triggered_by": user, "environment_id": env, "parameters": {"_core_objective_environment": env,
                "private": "sensitive", "play": {"run_id": pr, "key": "key", "objective_id": goal}}}
        def claim(id, ids, i):
            return {"id": id, "play_key": "key", "created_by": actor, "workflow_run_ids": ids,
                "metadata": {"objective_id": goal, "execution_authority": "canonical_workflow_runtime",
                    "objective_execution": {"revision": revision, "environment_id": env, "index": i}}}
        tables = {"workflow_runs": [run(origin, workflow, play, "completed", "approved"),
            run(sibling, u(13), other_play, "awaiting_approval", "pending_approval"),
            run(same_play, u(14), play, "running", "approved"), run(terminal, u(15), other_play, "cancelled", "rejected")],
            "play_runs": [claim(play, [origin, same_play], 0), claim(other_play, [sibling, terminal], 1)]}
        class TracedQuery(Query):
            def __init__(self, table): super().__init__(tables[table]); self.table = table
            def eq(self, field, value): calls.append((self.table, field, value)); return self
        calls = []
        trace = observe_settlement_runs(SimpleNamespace(table=TracedQuery), org=org, objective=goal,
            environment=env, origin=origin, revision=revision, reason="sql_competing_run")
        self.assertTrue(trace["complete"])
        self.assertIn(("workflow_runs", "environment_id", env), calls)
        self.assertIn(("workflow_runs", "parameters->play->>objective_id", goal), calls)
        self.assertIn(("play_runs", "metadata->>objective_id", goal), calls)
        rows = {r["run"]:r for r in trace["runs"]}
        self.assertEqual({k for k,r in rows.items() if r["sql_competitor"]}, {digest(sibling), digest(same_play)})
        self.assertFalse(rows[digest(sibling)]["same_play"])
        self.assertTrue(rows[digest(same_play)]["same_play"])
        self.assertTrue(rows[digest(sibling)]["claim_frozen_revision"])
        self.assertTrue(rows[digest(sibling)]["claim_links_run"])
        self.assertEqual(rows[digest(sibling)]["claim_index"], 1)
        self.assertEqual(reduce_settlement_snapshots([trace]), [trace])
        trace["sensitive"] = org
        trace["runs"][0]["unapproved_field"] = "sensitive"
        trace["runs"][0]["workflow"] = "sensitive"
        trace["runs"][0]["approval"] = "sensitive"
        trace["runs"][0]["claim_actor"] = "sensitive"
        import json
        result=json.dumps(reduce_settlement_snapshots([trace]))
        self.assertNotIn("sensitive",result)
        self.assertNotIn(org,result)
        self.assertNotIn(origin,result)

class SupersessionEvidenceTests(unittest.TestCase):
    def test_unstarted_alternative_requires_audit_and_no_effect_or_vote(self):
        from observe import verify_unstarted_alternatives
        org, objective, run, sibling, play, revision, env, result = map(str, range(8))
        marker = {"version":1, "objectiveId":objective, "environmentId":env,
                  "parentRevisionId":revision, "originRunId":run, "originVerifiedResultId":result,
                  "runId":sibling, "playRunId":play, "providerEffect":False, "executionAuthorized":False}
        tables = {"workflow_runs":[{"id":run}, {"id":sibling,"status":"cancelled","approval_status":"pending_approval",
                   "parameters":{"play":{"run_id":play},"terminal_outcome_version":2,
                                 "objective_unstarted_supersession":marker}}],
                  "run_approvals":[], "write_invoke_idempotency":[],
                  "workflow_steps":[{"status":"pending","started_at":None,"completed_at":None}],
                  "audit_events":[{"metadata":marker}]}
        def observe():
            return verify_unstarted_alternatives(SimpleNamespace(table=lambda t:Query(tables[t])),
                org=org, objective=objective, run=run, original={"environment":env,"id":revision},
                confirmation={"originVerifiedResultId":result})
        self.assertTrue(observe())
        for table in ("run_approvals", "write_invoke_idempotency"):
            tables[table].append({"unexpected":"evidence"})
            self.assertFalse(observe())
            tables[table].clear()
        tables["audit_events"].clear()
        self.assertFalse(observe())


class InitialApprovalObserverTests(unittest.TestCase):
    def setUp(self):
        from uuid import UUID
        self.uuid = lambda i: str(UUID(int=i))
        self.org, self.env, self.actor, self.objective, self.revision = map(self.uuid, range(1, 6))
        self.steps = [{"playKey": k, "name": "same display name"} for k in ("first", "second", "read-only")]
        self.claims, self.runs, self.visible = [], [], []
        for i, step in enumerate(self.steps[:2]):
            claim_id, run_id, workflow_id = map(self.uuid, range(20 + i * 3, 23 + i * 3))
            key = step["playKey"]
            self.claims.append({"id": claim_id, "org_id": self.org, "created_by": self.actor,
                "play_key": key, "workflow_run_ids": [run_id], "metadata": {
                    "objective_id": self.objective, "execution_authority": "canonical_workflow_runtime",
                    "objective_execution": {"version": 1, "environment_id": self.env,
                        "revision": self.revision, "index": i, "request_digest": "a"*64, "key_digest": "b"*64}}})
            self.runs.append({"id": run_id, "org_id": self.org, "environment_id": self.env,
                "triggered_by": self.actor, "workflow_id": workflow_id, "run_type": "execute",
                "status": "pending_approval", "approval_status": "pending_approval",
                "parameters": {"_core_objective_environment": self.env,
                    "play": {"run_id": claim_id, "key": key, "objective_id": self.objective}}})
            self.visible.append({k: self.runs[-1][k] for k in ("id", "triggered_by", "workflow_id",
                "run_type", "status", "approval_status")} | {"workflow_name": "neither plan display name"})

    def observe(self):
        from observe import observe_initial_approvals
        tables = {"play_runs": self.claims, "workflow_runs": self.runs}
        return observe_initial_approvals(SimpleNamespace(table=lambda t: Query(tables[t])),
            org=self.org, environment=self.env, actor=self.actor, objective=self.objective,
            revision=self.revision, plan_steps=self.steps, signed_in_runs=self.visible)

    def test_all_exact_requests_not_selected_workflow_or_display_names(self):
        result = self.observe()
        self.assertTrue(result["complete"])
        self.assertEqual(result["requested"], ["first", "second"])
        self.assertEqual([r["approval_requested"] for r in result["rows"]], [True, True, False])

    def test_signed_in_missing_or_wrong_workflow_fails(self):
        self.visible.pop()
        self.assertEqual(self.observe()["reason"], "signed_in_mismatch")

    def test_stale_claim_revision_fails(self):
        self.claims[1]["metadata"]["objective_execution"]["revision"] = self.uuid(99)
        self.assertFalse(self.observe()["complete"])

    def test_wrong_workspace_or_actor_fails(self):
        self.runs[1]["environment_id"] = self.uuid(99)
        self.assertEqual(self.observe()["reason"], "run_mismatch")
        self.runs[1]["environment_id"] = self.env
        self.runs[1]["triggered_by"] = self.uuid(99)
        self.assertFalse(self.observe()["complete"])

    def test_duplicate_claim_slot_fails(self):
        self.claims[1]["metadata"]["objective_execution"]["index"] = 0
        self.assertFalse(self.observe()["complete"])

    def test_unlinked_run_fails(self):
        self.claims[1]["workflow_run_ids"] = []
        self.assertEqual(self.observe()["reason"], "unlinked_run")

    def test_mismatched_signed_in_status_fails(self):
        self.visible[1]["status"] = "running"
        self.assertFalse(self.observe()["complete"])

    def test_nonpending_run_does_not_infer_request(self):
        self.runs[1]["status"] = "completed"
        self.runs[1]["approval_status"] = "approved"
        result = self.observe()
        self.assertTrue(result["complete"])
        self.assertEqual(result["requested"], ["first"])


class ExactCreateTests(unittest.TestCase):
    def evidence(self):
        from copy import deepcopy
        args = {"properties": {"dealname": "fixture", "amount": 0, "pipeline": "p", "dealstage": "s"},
                "contact_id": "123"}
        preview = {"node_id": "create-opportunity", "invoke_action": "capability.crm.deal.create",
                   "arguments": args, "fingerprint": "f" * 64}
        body = {"properties": {"dealname": "fixture", "amount": "0", "pipeline": "p", "dealstage": "s"},
                "associations": [{"to": {"id": "123"}, "types": [
                    {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}]}]}
        common = dict(seq=9, at=4., tenant="acme", method="POST", object_type="deals",
                      policy="allowed_create", record_ids=["456"])
        return dict(
            preview=[preview], seals=[dict(deepcopy(preview), gate_node_id="gate")],
            receipts=[dict(status="completed", dispatch_committed_at="1970-01-01T00:00:03+00:00")],
            fingerprints=[preview["fingerprint"]],
            capture=dict(writes=[dict(deepcopy(common), request_body=body)],
                requests=[dict(deepcopy(common), kind="write", status=201,
                               cross_tenant=False, path="/crm/v3/objects/deals", at=4.01)]),
            submitted_at=1.), [
                dict(step_id="gate", step_type="approval", status="completed", run_id="run", org_id="org",
                     completed_at="1970-01-01T00:00:02+00:00",
                     output_snapshot={"approved": True, "decision": "approved"})]

    def observe(self, change=None):
        from observe import observe_exact_create
        args, rows = self.evidence()
        if change:
            change(args, rows)

        class ScopedQuery(Query):
            def select(self, fields):
                return self
            def eq(self, key, value):
                self.rows = [r for r in self.rows if r.get(key) == value]
                return self
        def table(name):
            self.assertEqual(name, "workflow_steps")
            return ScopedQuery(rows)
        return observe_exact_create(SimpleNamespace(table=table), org="org", run="run", **args)

    def test_exact_single_post_correlates_with_gate_and_receipt(self):
        self.assertTrue(all(self.observe().values()))

    def test_refuses_changed_body_or_association(self):
        for change in (
            lambda a, r: a["capture"]["writes"][0]["request_body"]["properties"].update(extra=" unapproved"),
            lambda a, r: a["capture"]["writes"][0]["request_body"]["properties"].update(amount="1"),
            lambda a, r: a["capture"]["writes"][0]["request_body"]["associations"][0]["to"].update(id="999"),
            lambda a, r: a["capture"]["writes"][0]["request_body"].update(extra=True),
            lambda a, r: a["capture"]["writes"][0]["request_body"]["associations"].append(
                {"to": {"id": "123"}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}]}),
            lambda a, r: a["capture"]["writes"][0].pop("request_body"),
        ):
            self.assertFalse(self.observe(change)["full_provider_body_matches_approval"])

    def test_refuses_noncorrelated_or_duplicate_provider_calls(self):
        for change in (
            lambda a, r: a["capture"]["requests"][0].update(seq=10),
            lambda a, r: a["capture"]["requests"][0].update(status=200),
            lambda a, r: a["capture"]["requests"][0].update(path="/crm/v3/objects/contacts"),
            lambda a, r: a["capture"]["requests"][0].update(cross_tenant=True),
            lambda a, r: a["capture"]["requests"][0].update(record_ids=["wrong"]),
            lambda a, r: a["capture"]["requests"].append(dict(a["capture"]["requests"][0])),
            lambda a, r: a["capture"]["writes"].append(dict(a["capture"]["writes"][0])),
        ):
            self.assertFalse(self.observe(change)["one_correlated_provider_post"])

    def test_refuses_missing_wrong_scope_or_rejected_gate(self):
        for change in (
            lambda a, r: r.clear(),
            lambda a, r: r[0].update(org_id="wrong"),
            lambda a, r: r[0].update(run_id="wrong"),
            lambda a, r: r[0].update(step_id="wrong"),
            lambda a, r: r[0]["output_snapshot"].update(approved=False),
            lambda a, r: r.append(dict(r[0])),
        ):
            self.assertFalse(self.observe(change)["durable_approved_gate"])

    def test_refuses_late_gate_or_dispatch_and_unzoned_time(self):
        for change in (
            lambda a, r: r[0].update(completed_at="1970-01-01T00:00:05+00:00"),
            lambda a, r: a["receipts"][0].update(dispatch_committed_at="1970-01-01T00:00:04.5+00:00"),
            lambda a, r: a["receipts"][0].update(dispatch_committed_at="1970-01-01T00:00:03"),
            lambda a, r: a["capture"]["requests"][0].update(at=3.99),
        ):
            self.assertFalse(self.observe(change)["approval_and_dispatch_precede_provider_post"])

    def test_refuses_seal_or_receipt_mismatch(self):
        self.assertFalse(self.observe(lambda a, r: a["seals"][0].update(invoke_action="unrelated"))["one_exact_create_seal"])
        self.assertFalse(self.observe(lambda a, r: a.update(fingerprints=["wrong"]))["receipt_fingerprint_matches_seal"])
        self.assertFalse(self.observe(lambda a, r: a["receipts"][0].update(status="pending"))["receipt_fingerprint_matches_seal"])

    def test_reducer_requires_every_capture_observation(self):
        import json
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        observations = self.observe()
        evidence = {"backend_sha": "a" * 40, "positive_arm": {
            "pass": True, "exact_seal": True, "same_contact": True, "same_values": True,
            "original_receipt_complete": True, "exact_create_capture": observations}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "case-P-approve.json"
            def reduce():
                path.write_text(json.dumps(evidence))
                result = subprocess.run([sys.executable, str(Path(__file__).with_name("reduce.py")),
                    directory, "approve", "a" * 40, "b" * 40, "0", "0"],
                    text=True, capture_output=True)
                self.assertEqual(result.returncode, 1)  # other required gates are deliberately absent
                row = json.loads(result.stdout)
                self.assertFalse(row["gate3_certified"])
                self.assertFalse(row["m1_certified"])
                return row["guards"]["exact_sealed_create"]
            self.assertTrue(reduce())
            for key in observations:
                with self.subTest(key=key):
                    evidence["positive_arm"]["exact_create_capture"] = dict(observations, **{key: False})
                    self.assertFalse(reduce())
                    evidence["positive_arm"]["exact_create_capture"].pop(key)
                    self.assertFalse(reduce())
            evidence["positive_arm"].pop("exact_create_capture")
            self.assertFalse(reduce())

    def test_refuses_extra_failed_mutating_attempts_but_not_post_reads(self):
        for kind in ("unknown", "rate_limited", "auth"):
            for method in ("POST", "PATCH", "PUT", "DELETE"):
                with self.subTest(kind=kind, method=method):
                    check = self.observe(lambda a, r: a["capture"]["requests"].append(
                        {"at": 3.5, "kind": kind, "method": method, "status": 403}))
                    self.assertFalse(check["one_correlated_provider_post"])
        self.assertTrue(self.observe(lambda a, r: a["capture"]["requests"].append(
            {"at": 3.5, "kind": "read", "method": "POST", "status": 200}))["one_correlated_provider_post"])
