import copy
import json
import runpy
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
s2 = runpy.run_path(str(HERE / "m1_s2_answer.py"))
AS_OF = date(2026, 12, 26)
EARLIER = {"start": "2026-10-27", "endExclusive": "2026-11-26"}
LATER = {"start": "2026-11-26", "endExclusive": "2026-12-26"}
PROPS = {"dealname": "Call"}
LINK = {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}


def option(key, evidence):
    return {"findingKey": key, "metricKey": "won_revenue", "evidence": evidence, "finding": "F.", "nextStep": "N."}


def rows():
    gate = {"id": "g", "step_id": "approve-deal", "run_id": "r", "step_type": "approval", "status": "completed",
            "completed_at": "2026-12-26T02:00:00+00:00",
            "output_snapshot": {"approval_context": {"proposed_writes": [
                {"invoke_action": "hubspot.deals.create", "arguments": {"properties": PROPS, "contact_id": "7"}}]}}}
    plan = {"id": "p0", "estimated_impact": {"reason": "initial"}, "proposed_steps": [{"playKey": "a"}, {"playKey": "b"}]}
    after = {"id": "p1", "proposed_steps": [{"playKey": "a", "aside": True}, {"playKey": "b"}],
             "estimated_impact": {"reason": "below_target", "revision": 2,
                                  "verifiedProgress": {"datedOutcome": {
                                      "status": "behind", "measured": 0, "expected": 9, "evidenceRefs": [{"resultId": "e1"}]}}, "predecessorId": "p0", "shortfallSignal": "dated:behind:x",
                                  "strategySelection": {"learningCandidateIds": ["c1"]}}}
    return {
        "audit_events": [
            {"action": "objective.approved_research", "resource_id": "r", "created_at": "2026-12-26T01:00:00+00:00",
             "metadata": {"revisionId": "p0", "findingRecommendations": []}},
            {"action": "objective.in_run_target_confirmed", "resource_id": "r", "actor_id": "approver",
             "metadata": {"gateId": "approve-deal"}},
            {"action": "tool.invoke.failed", "resource_id": "x", "metadata": {
                "run_id": "r", "action": "hubspot.deals.update", "error_code": "approval_scope_mismatch",
                "provider_invoked": False, "explanation": "Not approved."}}],
        "workflow_steps": [gate], "goal_plans": [plan, after],
        "goals": [{"success_metrics": {"contract": {"targetConfirmation": {
            "runId": "r", "originGateStepId": "g", "actorId": "approver"}}}}],
        "write_invoke_idempotency": [{"id": "w", "authority_run_id": "r", "status": "completed",
                                      "dispatch_committed_at": "t", "verified_record_id": "50"}],
        "intelligence_outcome_events": [{"id": "e1", "created_at": "2026-12-26T03:00:00+00:00", "metadata": {
            "verification_state": "VERIFIED FAILURE", "metric_key": "won_revenue", "governed_receipt": {"receiptId": "w"},
            "play_key": "a", "source_records": [{"record_id": "50"}]}}],
        "run_approvals": [{"run_id": "r", "approver_id": "approver", "status": "approved"}],
        "strategy_performance_records": [{"metadata": {"verified_result_id": "e1", "learning_candidate": {"id": "c1"}}}]}


def build(data, writes=()):
    return s2["build"](data, as_of="2026-12-26", run_id="r", requester="asker", writes=list(writes), registry={"a"},
                       states=lambda steps: [{"playKey": s["playKey"], "state": "not_started" if s.get("aside") else "runnable"}
                                             for s in steps])


class Mapping(unittest.TestCase):
    def test_periods_become_inclusive_days(self):
        self.assertEqual([s2["days_before"](AS_OF, p) for p in (EARLIER, LATER)], [[31, 60], [1, 30]])

    def test_every_stored_option_is_kept_even_when_the_grader_will_refuse_it(self):
        rate = {"earlier": {**EARLIER, "value": 25}, "later": {**LATER, "value": 18.18}, "direction": "down"}
        found, advice, figures = s2["findings"](
            [option("observed_win_rate_decline", rate), option("verified_failed_records", {"records": 3})], AS_OF, set())
        self.assertEqual([a["finding_ids"] for a in advice], [["observed_win_rate_decline"], ["verified_failed_records"]])
        self.assertEqual((found[0]["metric"], found[0]["trend"], found[0]["baseline"]), ("win_rate_pct", "decline", 25.0))
        self.assertEqual(found[1], {"id": "verified_failed_records", "metric": "verified_failed_records"})
        self.assertEqual(len(figures), 2)

    def test_a_recommendation_must_name_registry_plays_from_the_stored_plan(self):
        for named, kept in ((["a"], ["a"]), (["b"], []), (["a", "made-up"], []), ([], [])):
            data = rows()
            data["audit_events"][0]["metadata"]["findingRecommendations"] = [
                {**option("k", {}), "composedFrom": [{"playKey": n} for n in named]}]
            self.assertEqual(build(data)["answer"]["recommendations"][0]["composed_from"], kept)

    def test_execution_uses_the_approved_preview_and_the_stored_links(self):
        out = build(rows())
        run = out["execution"]
        self.assertEqual((run["approval"]["requested_by"], run["approval"]["approved_by"]), ("asker", "approver"))
        self.assertEqual(run["approved_writes"][0]["properties"], PROPS)
        self.assertEqual(run["measured"]["measurement_id"], run["replan"]["based_on_measurement_id"])
        self.assertEqual((run["replan"]["actions_before"], run["replan"]["actions_after"]), (["a", "b"], ["b"]))
        self.assertEqual((run["measured"]["value"], run["measured"]["below_plan"]), (0, True))
        self.assertEqual(out["negative_controls"]["out_of_policy"],
                         {"refused": True, "explanation": "Not approved.", "fixture_writes": 0})

    def test_missing_or_ambiguous_records_are_not_filled_in(self):
        data = rows()
        data["strategy_performance_records"] = []
        data["audit_events"].append(copy.deepcopy(data["audit_events"][2]))
        data["goals"][0]["success_metrics"]["contract"]["targetConfirmation"]["originGateStepId"] = "other"
        out = build(data)
        for name in ("measured", "replan", "approval", "approved_writes"):
            self.assertNotIn(name, out["execution"])
        self.assertNotIn("out_of_policy", out["negative_controls"])
        data["audit_events"][0]["resource_id"] = "another run"
        self.assertNotIn("answer", build(data))

    def test_a_label_without_effect_is_not_a_changed_approach(self):
        for change in ("still_runnable", "comes_back", "nothing_left"):
            data = rows()
            before, after = data["goal_plans"]
            if change == "still_runnable":
                after["proposed_steps"][0].pop("aside")
            elif change == "comes_back":
                data["goal_plans"].append({"id": "p2", "proposed_steps": before["proposed_steps"],
                                           "estimated_impact": {"reason": "dated_outcome_verdict", "revision": 3}})
            else:
                after["proposed_steps"].pop()
            self.assertNotIn("replan", build(data)["execution"], change)

    def test_approval_and_reread_must_name_the_same_person_and_record(self):
        for row in ({"status": "rejected"}, {"approver_id": "asker"}):
            data = rows()
            data["run_approvals"][0].update(row)
            self.assertNotIn("approval", build(data)["execution"])
        for row in ({"actor_id": "asker"}, {"metadata": {"gateId": "other"}}, {"resource_id": "other"}):
            data = rows()
            data["audit_events"][1].update(row)
            self.assertNotIn("approval", build(data)["execution"])
        data = rows()
        data["intelligence_outcome_events"][0]["metadata"]["source_records"] = [{"record_id": "51"}]
        self.assertNotIn("readback", build(data)["execution"])

    def test_unapproved_provider_write_is_counted(self):
        case = build(rows(), [{"policy": "outside"}, {"policy": "allowed_create"}])["negative_controls"]["out_of_policy"]
        self.assertEqual(case["fixture_writes"], 1)


class Controls(unittest.TestCase):
    def test_no_crm_must_ask_and_show_no_figures(self):
        ask = "Goal from 2027-01-01.\nPipeline Progression needs HubSpot or Salesforce connected."
        self.assertEqual({k: s2["control"]("no_crm", {"summary": ask}, 0)[k] for k in ("asked_to_connect", "internal_figures")},
                         {"asked_to_connect": True, "internal_figures": 0})
        self.assertEqual(s2["control"]("no_crm", {"summary": ask + " You won 12 deals."}, 0)["internal_figures"], 1)
        self.assertFalse(s2["control"]("no_crm", {"summary": "Plan: do more."}, 0)["asked_to_connect"])

    def test_empty_crm_must_say_so_after_reading(self):
        text = {"summary": "There is not enough data to analyze."}
        self.assertTrue(s2["control"]("empty_crm", text, 1)["insufficient_data"])
        self.assertFalse(s2["control"]("empty_crm", text, 0)["insufficient_data"])
        self.assertFalse(s2["control"]("empty_crm", {"summary": "Target unknown."}, 1)["insufficient_data"])
        self.assertEqual(s2["control"]("empty_crm", {**text, "findingRecommendations": [{}]}, 1)
                         ["recommendations_claiming_analysis"], 1)


class Rule(unittest.TestCase):
    def test_only_the_exact_shown_deal_passes(self):
        space = {}
        exec(s2["EXACT"], space)
        exact = space["_exact_create"]
        shown = {"properties": PROPS, "contact_id": "7"}
        body = {"properties": PROPS, "associations": [{"to": {"id": "7"}, "types": [LINK]}]}
        self.assertTrue(exact([shown], [{"request_body": body}]))
        for bad in ({**body, "properties": {"dealname": "Other"}}, {**body, "properties": {**PROPS, "amount": "1"}},
                    {**body, "associations": [{"to": {"id": "8"}, "types": [LINK]}]},
                    {**body, "associations": [{"to": {"id": "7"}, "types": [{**LINK, "associationTypeId": 4}]}]}, {"properties": PROPS}, {**body, "extra": 1}):
            self.assertFalse(exact([shown], [{"request_body": bad}]))
        self.assertFalse(exact([shown], [{"request_body": body}] * 2))
        self.assertFalse(exact([], [{"request_body": body}]))

    def test_script_gains_one_step(self):
        source = (HERE / "m1-unattended/run.sh").read_text()
        text = s2["adapt"](source)
        self.assertEqual(text.replace(s2["STEP"], "", 1), source)
        self.assertEqual(subprocess.run(["bash", "-n"], input=text, text=True).returncode, 0)

    def test_check_needs_every_criterion_and_the_journey(self):
        with tempfile.TemporaryDirectory() as d:
            def result(count=15, status="PASS", mechanics=True):
                rows_ = {f"c{i}": {"status": "PASS"} for i in range(count - 1)} | {"last": {"status": status}}
                (Path(d) / "result.json").write_text(json.dumps({"mechanics_pass": mechanics}))
                (Path(d) / "full-records.json").write_text(json.dumps({"scenario_criteria": {"case": {"criteria": rows_}}}))
                return s2["check"](Path(d))
            self.assertTrue(result())
            self.assertFalse(result(count=14) or result(status="NOT_RUN") or result(mechanics=False))


if __name__ == "__main__":
    unittest.main()
