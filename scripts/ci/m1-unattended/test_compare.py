"""Offline registration and artifact matching checks, not product acceptance."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import runpy
import os

ORACLE = runpy.run_path(str(Path(__file__).with_name("registered_oracle.py")))

SCRIPT = Path(__file__).with_name("compare.py")
CONNECTOR = runpy.run_path(str(SCRIPT.with_name("connector_evidence.py")))
PAIRED = runpy.run_path(str(SCRIPT.with_name("paired_create.py")))
COMMIT, TREE, MIGRATION = "a"*40, "b"*40, "c"*40
INVENTORY = b"candidate inventory\n"
HASH = hashlib.sha256(INVENTORY).hexdigest()
NAMES = ("m1-unattended-approve", "m1-unattended-crash",
         "m1-signed-in-clean", "m1-signed-in-restart_reinstall",
         "m1-unattended-update-recover", "m1-unattended-update-approve", "m1-unattended-reject")


class PairTests(unittest.TestCase):
    def setup(self, root, available_only=False):
        for index, name in enumerate((*NAMES,"m1-unattended-update-dated")):
            if available_only and name.startswith("m1-unattended-update-"):
                continue
            directory = root / name
            directory.mkdir()
            (directory / "actions-run-id.txt").write_text("123456\n")
            (directory / "actions-run-attempt.txt").write_text("1\n")
            (directory / "migration-tree.txt").write_text(f"040000 tree {MIGRATION}\tsupabase/migrations\n")
            (directory / "migration-inventory.txt").write_bytes(INVENTORY)
            (directory / "stack-proof.json").write_text(json.dumps({
                "schema": 1, "candidate": COMMIT, "tree": TREE, "artifact": name,
                "run_id": "123456", "attempt": 1,
                "container_digest": hashlib.sha256(f"test container {index}".encode()).hexdigest(),
                "cluster_digest": hashlib.sha256(f"test cluster {index}".encode()).hexdigest()}))
            (directory / "stack-proof-start.json").write_bytes((directory / "stack-proof.json").read_bytes())

            if name == "m1-signed-in-clean":
                (directory / "connector-cases.json").write_text(json.dumps(
                    CONNECTOR["expected"](COMMIT, TREE, {"run_id": "123456", "attempt": 1})))
            if name == "m1-unattended-reject":
                result = dict(checkout=COMMIT, tree=TREE, arm="reject", rejection_pass=True)
            elif name.startswith("m1-unattended-"):
                result = dict(checkout=COMMIT, tree=TREE, arm=name.removeprefix("m1-unattended-"),
                              mechanics_pass=True, adaptive_observed=True, terminal_status="completed",
                              terminal_reason_digest="d"*64)
                result["exact_create_capture"] = {k: True for k in (
                    "one_exact_create_seal", "durable_approved_gate", "receipt_fingerprint_matches_seal",
                    "one_correlated_provider_post", "full_provider_body_matches_approval",
                    "approval_and_dispatch_precede_provider_post")}
                result["guards"] = {"exact_sealed_create": True}
            else:
                result = dict(candidate=COMMIT, tree=TREE, scenario=name.removeprefix("m1-signed-in-"),
                              migration_tree=MIGRATION, migration_inventory_sha256=HASH,
                              scenario_pass=True, denied_egress_attempts=0)
            if name.startswith("m1-unattended-"):
                result["approval_policy_observation"] = {"passed": True}
                result["original_policy_criteria"] = {k: "PASS" for k in (
                    "AUTO-1d_approval_requested_only_where_required", "AUTO-1f_plan_and_lineage_durable",
                    "AUTO-4b_no_execution_without_approval")}
                criteria = {
                    k: "SUPERSEDED" if k == ORACLE["SUPERSEDED"] else
                    "NOT_RUN" if k.startswith("AUTO-3") else "PASS"
                    for k in ORACLE["CRITERIA"]
                }
                raw = {"auto": {"criteria": {k: {"status": v} for k, v in criteria.items()},
                                "steps": {k: {"status": "done"} for k in ORACLE["STEPS"]},
                                "first_unmet_step": None, "gate3_pass": False},
                       "fixture": {"manifest_sha256": ORACLE["MANIFEST_SHA256"],
                                   "dataset_sha256": ORACLE["DATASET_SHA256"]}}
                result["registered_oracle"] = ORACLE["extract"](raw)
            if name == "m1-unattended-crash":
                stack = json.loads((directory / "stack-proof.json").read_bytes())
                report = dict(
                    checks={k: k != "ranking_used" for k in PAIRED["JOURNEY"]["CHECKS"]},
                    ticks={phase: dict.fromkeys(PAIRED["JOURNEY"]["TICK_KEYS"], True)
                           for phase in PAIRED["JOURNEY"]["PHASES"]},
                    policy="verified-play-ranking/v1", verdict="inconclusive",
                    control_digest="1"*64, run_digest="2"*64, candidate_digest="3"*64,
                    verdict_refs_digest="4"*64)
                driver = dict(driver_exit=0, reached={k: k != "continuation" for k in PAIRED["SITES"]})
                result["paired_create"] = PAIRED["bind"](result, stack, driver, report)
            if name == "m1-unattended-update-approve":
                from test_update_control import UpdateControlTests
                status, result = UpdateControlTests().run_case()
                assert status == 0
            if name == "m1-unattended-update-recover":
                from test_update_control import UpdateControlTests
                status, result = UpdateControlTests().run_recovery()
                assert status == 0
            if name == "m1-unattended-update-dated":
                from test_update_control import UpdateControlTests
                status,result = UpdateControlTests().run_recovery(dated=True)
                assert status == 0, result
            (directory / "result.json").write_text(json.dumps(result))

    def run_case(self, mutator=None):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.setup(root)
            if mutator:
                mutator(root)
            process = subprocess.run([sys.executable, str(SCRIPT), str(root), COMMIT, TREE, MIGRATION, HASH],
                                     capture_output=True, text=True, env={**os.environ, "GITHUB_RUN_ID": "123456", "GITHUB_RUN_ATTEMPT": "1"})
            return process.returncode, json.loads(process.stdout)

    def test_available_scope_cannot_replace_full_grade(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.setup(root, available_only=True)
            def collect(limited=True):
                args = ["--freshservice-create-only"] if limited else []
                proc = subprocess.run([sys.executable, str(SCRIPT), *args, str(root), COMMIT, TREE, MIGRATION, HASH],
                    capture_output=True, text=True, env={**os.environ, "GITHUB_RUN_ID": "123456", "GITHUB_RUN_ATTEMPT": "1"})
                self.assertIn(proc.returncode, (0, 1), proc.stderr)
                return proc.returncode, json.loads(proc.stdout)
            self.assertEqual(collect(False)[0], 1)
            status, result = collect()
            self.assertEqual(status, 0, result)
            self.assertEqual(result["held"], ["update-approve", "update-recover"])
            self.assertFalse(any(result[key] for key in ("m1_certified", "gate3_certified", "same_engine_certified")))
            self.assertEqual(len(result["journey_result_sha256"]), 5)
            extra = root / "m1-unattended-update-approve"
            extra.mkdir()
            self.assertEqual(collect()[0], 1)
            extra.rmdir()
            for folder in root.iterdir():
                path = folder / "actions-run-attempt.txt"
                path.write_text("2")
                self.assertEqual(collect()[0], 1)
                path.write_text("1")
                data = folder / "result.json"
                old = data.read_bytes()
                data.write_text("{}")
                self.assertEqual(collect()[0], 1)
                data.write_bytes(old)
            crash = root / "m1-unattended-crash" / "result.json"
            raw = json.loads(crash.read_bytes())
            raw.pop("paired_create")
            crash.write_text(json.dumps(raw))
            self.assertEqual(collect()[0], 1)

    def test_four_same_pin_arms_do_not_certify_m1(self):
        code, result = self.run_case()
        self.assertEqual(code, 0)
        self.assertTrue(result["paired_create_verified"])
        self.assertTrue(result["registered_journeys_same_pin"])
        self.assertTrue(result["registered_rejection_same_pin"])
        self.assertTrue(result["original_update_control_same_pin"])
        self.assertTrue(result["original_update_recovery_same_pin"])
        self.assertTrue(result["original_update_later_plan_observed_same_pin"])
        self.assertTrue(result["dated_update_g3_7_8_same_pin"])
        self.assertTrue(result["dated_learning_g3_9_10_same_pin"])
        self.assertTrue(result["dated_unattended_nonconnector_autonomy_same_pin"])
        self.assertEqual(result["dated_update_oracle_status_by_auto"]["AUTO-3"], "NOT_RUN")
        self.assertEqual(result["dated_actions_run_evidence"], {"run_id": "123456", "attempt": 1})
        self.assertTrue(result["dated_disposable_stack_proof"])
        self.assertTrue(result["distinct_disposable_stacks"])
        self.assertTrue(all(result["disposable_stack_proof_checks"].values()))
        for field in ("same_engine_certified", "gate3_certified", "m1_certified"):
            self.assertFalse(result[field])

    def test_connector_case_reduction_requires_exact_successes(self):
        from xml.etree import ElementTree as ET
        identity = {"run_id": "123456", "attempt": 1}
        root = ET.Element("testsuite")
        for name in sorted(CONNECTOR["CASES"]):
            module, _, case = name.rpartition(".")
            ET.SubElement(root, "testcase", classname=module, name=case)
        reduce = CONNECTOR["reduce_cases"]
        self.assertEqual(len(root), 9)
        self.assertEqual(reduce(root, COMMIT, TREE, identity), CONNECTOR["expected"](COMMIT, TREE, identity))
        for status in ("skipped", "failure", "error"):
            bad = ET.SubElement(root[0], status)
            with self.assertRaises(ValueError):
                reduce(root, COMMIT, TREE, identity)
            root[0].remove(bad)
        root[-1].attrib = dict(root[0].attrib)
        with self.assertRaises(ValueError):
            reduce(root, COMMIT, TREE, identity)

    def test_connector_cases_bound_to_clean_job_without_oracle_credit(self):
        code, result = self.run_case()
        self.assertEqual(code, 0)
        self.assertEqual(set(result["journey_result_sha256"]), {*NAMES, "m1-unattended-update-dated"})
        self.assertEqual(len(result["connector_case_evidence"]["cases"]), 9)
        self.assertEqual(result["dated_update_oracle_status_by_auto"]["AUTO-3"], "NOT_RUN")
        for key, value in (("candidate", TREE), ("tree", COMMIT), ("run_id", "654321"),
                           ("attempt", 2), ("attempt", True), ("cases", {}), ("unknown", True)):
            def mutate(root):
                path = root / "m1-signed-in-clean" / "connector-cases.json"
                row = json.loads(path.read_text())
                row[key] = value
                path.write_text(json.dumps(row))
            with self.subTest(key=key, value=value):
                code, result = self.run_case(mutate)
                self.assertEqual(code, 1)
                self.assertIsNone(result["connector_case_evidence"])
                self.assertFalse(result["gate3_certified"])
        code, _ = self.run_case(lambda root: (root / "m1-signed-in-clean" / "connector-cases.json").unlink())
        self.assertEqual(code, 1)

    def test_dated_unattended_cannot_hide_earlier_oracle_failure(self):
        for key in ("AUTO-1a_objective_accepted_from_sentence",
                    "AUTO-2b_measurement_driven_by_tick_or_event",
                    "AUTO-4a_out_of_policy_refused_and_recorded",
                    "AUTO-5a_worker_killed_mid_write",
                    "AUTO-6a_every_write_has_receipt"):
            for status in ("FAIL", "NOT_RUN"):
                with self.subTest(key=key, status=status):
                    def mutate(root):
                        path = root / "m1-unattended-update-dated" / "result.json"
                        result = json.loads(path.read_text())
                        result["registered_oracle"]["criteria"][key] = status
                        path.write_text(json.dumps(result))
                    code, result = self.run_case(mutate)
                    self.assertEqual(code, 1)
                    self.assertTrue(result["dated_learning_g3_9_10_same_pin"])
                    self.assertFalse(result["dated_unattended_nonconnector_autonomy_same_pin"])
                    self.assertEqual(result["dated_update_oracle"]["criteria"][key], status)
                    self.assertFalse(result["gate3_certified"])

    def test_dated_unattended_does_not_hide_reported_connector_failure(self):
        def mutate(root):
            path = root / "m1-unattended-update-dated" / "result.json"
            result = json.loads(path.read_text())
            result["registered_oracle"]["criteria"]["AUTO-3a_same_spine_as_s1"] = "FAIL"
            path.write_text(json.dumps(result))
        code, result = self.run_case(mutate)
        self.assertEqual(code, 1)
        self.assertFalse(result["dated_unattended_nonconnector_autonomy_same_pin"])
        self.assertEqual(result["dated_update_oracle_status_by_auto"]["AUTO-3"], "FAIL")
        self.assertFalse(result["same_engine_certified"])

    def test_missing_receipt_or_inventory_fails_closed(self):
        for name in NAMES:
            for file in ("result.json", "migration-inventory.txt", "migration-tree.txt"):
                with self.subTest(name=name, file=file):
                    code, result = self.run_case(lambda root: (root / name / file).unlink())
                    self.assertEqual(code, 1)
                    self.assertFalse(result["registered_rejection_same_pin" if name == NAMES[-1] else
                        "original_update_control_same_pin" if name == NAMES[-2] else
                        "original_update_recovery_same_pin" if name == NAMES[-3] else "registered_journeys_same_pin"])

    def test_wrong_sha_tree_or_measurement_fails(self):
        for name, field, value in ((NAMES[0], "checkout", "e"*40), (NAMES[1], "tree", "e"*40),
                                   (NAMES[2], "migration_inventory_sha256", "e"*64),
                                   (NAMES[3], "scenario_pass", False), (NAMES[0], "adaptive_observed", False),
                                   (NAMES[2], "denied_egress_attempts", False)):
            with self.subTest(name=name, field=field):
                def mutate(root):
                    path = root / name / "result.json"
                    result = json.loads(path.read_text()); result[field] = value
                    path.write_text(json.dumps(result))
                code, result = self.run_case(mutate)
                self.assertEqual(code, 1)
                self.assertFalse(result["registered_journeys_same_pin"])

    def test_original_update_control_cannot_inherit_create_or_wrong_gate(self):
        for change in (
            lambda r: r.update(update_control_pass=False),
            lambda r: r.update(arm="approve"),
            lambda r: r["checks"].update(one_exact_patch=False),
            lambda r: r.pop("original_update_preview"),
            lambda r: r["registered_oracle"]["criteria"].update({"AUTO-4f_approval_seals_exact_payload": "NOT_RUN"}),
            lambda r: r["registered_oracle"].update(first_unmet_step=ORACLE["STEPS"][4]),
        ):
            def mutate(root):
                path = root / NAMES[-2] / "result.json"
                result = json.loads(path.read_text()); change(result)
                path.write_text(json.dumps(result))
            code, result = self.run_case(mutate)
            self.assertEqual(code, 1)
            self.assertFalse(result["original_update_control_same_pin"])
            self.assertTrue(result["registered_journeys_same_pin"])
            self.assertFalse(result["gate3_certified"])

    def test_original_update_recovery_cannot_inherit_create_or_control(self):
        for change in (
            lambda r: r.update(update_recovery_pass=False),
            lambda r: r.update(arm="crash"),
            lambda r: r["recovery_checks"].update(paired_control_qualified=False),
            lambda r: r["recovery_checks"].pop("scoped_original_record_read"),
            lambda r: r["recovery_checks"].pop("identical_measurement_inputs_zero_credit"),
            lambda r: r["registered_oracle"]["criteria"].update({"AUTO-5b_resumed_after_restart": "NOT_RUN"}),
        ):
            def mutate(root):
                path = root / NAMES[-3] / "result.json"
                result = json.loads(path.read_text()); change(result)
                path.write_text(json.dumps(result))
            code, result = self.run_case(mutate)
            self.assertEqual(code, 1)
            self.assertFalse(result["original_update_recovery_same_pin"])
            self.assertTrue(result["original_update_control_same_pin"])
            self.assertFalse(result["gate3_certified"])

    def test_scheduler_failure_does_not_erase_recovery_or_certify(self):
        for change in (
            lambda r: r.update(original_update_scheduler_pass=False),
            lambda r: r["scheduler_checks"].pop("independent_provider_reread"),
            lambda r: r["scheduler_checks"].update(same_decisions_as_control=False),
        ):
            def mutate(root):
                path = root / NAMES[-3] / "result.json"
                result = json.loads(path.read_text()); change(result)
                path.write_text(json.dumps(result))
            code, result = self.run_case(mutate)
            self.assertEqual(code, 1)
            self.assertTrue(result["original_update_recovery_same_pin"])
            self.assertFalse(result["original_update_scheduler_same_pin"])
            self.assertFalse(result["m1_certified"])

    def test_real_learning_cannot_be_inferred_from_tick_pass(self):
        def mutate(root):
            path = root / NAMES[-3] / "result.json"
            result = json.loads(path.read_text())
            result["original_update_learning_observation"]["learning_replay_identical"] = False
            path.write_text(json.dumps(result))
        code, result = self.run_case(mutate)
        self.assertEqual(code, 1)
        self.assertTrue(result["original_update_scheduler_same_pin"])
        self.assertFalse(result["original_update_learning_observed_same_pin"])
        self.assertFalse(result["gate3_certified"])

    def test_later_plan_cannot_inherit_learning_or_measurement_pass(self):
        for change in (
            lambda r: r.pop("original_update_later_plan_checks"),
            lambda r: r["original_update_later_plan_checks"].update(exact_learning_candidates_in_new_plan=False),
            lambda r: r["original_update_later_plan_checks"].update(terminal_inconclusive_without_dated_evidence=False),
            lambda r: r["original_update_later_plan_checks"].update(no_new_dispatch=False),
        ):
            def mutate(root):
                path = root / NAMES[-3] / "result.json"
                result = json.loads(path.read_text()); change(result)
                path.write_text(json.dumps(result))
            code, result = self.run_case(mutate)
            self.assertEqual(code, 1)
            self.assertTrue(result["original_update_learning_observed_same_pin"])
            self.assertFalse(result["original_update_later_plan_observed_same_pin"])
            self.assertFalse(result["gate3_certified"])

    def test_dated_learning_cannot_inherit_historical_or_forge_later_read(self):
        def mutate(root):
            path=root/"m1-unattended-update-dated"/"result.json"
            data=json.loads(path.read_text())
            data["dated_learning_checks"]["later_plan_reads_exact_primary_candidate"]=False
            path.write_text(json.dumps(data))
        code,result=self.run_case(mutate)
        self.assertEqual(code,1)
        self.assertTrue(result["dated_update_g3_7_8_same_pin"])
        self.assertFalse(result["dated_learning_g3_9_10_same_pin"])

    def test_dated_variant_cannot_inherit_historical_or_create_evidence(self):
        for change in (
            lambda r:r.update(fixture_variant="registered_safe_order_outside_window_loss"),
            lambda r:r["recovery_checks"].update(scoped_original_record_read=False),
            lambda r:r["dated_update_checks"].update(evidence_backed_terminal_verdict=False),
            lambda r:r["dated_update_checks"].update(persisted_changed_supporting_approach=False),
            lambda r:r["registered_oracle"]["criteria"].update({"AUTO-6c_below_target_adjustment_recorded":"NOT_RUN"}),
        ):
            def mutate(root):
                path=root/"m1-unattended-update-dated"/"result.json"
                result=json.loads(path.read_text()); change(result); path.write_text(json.dumps(result))
            code,result=self.run_case(mutate)
            self.assertEqual(code,1)
            self.assertFalse(result["dated_update_g3_7_8_same_pin"])
            self.assertTrue(result["original_update_recovery_same_pin"])
            self.assertFalse(result["m1_certified"])

    def test_mismatched_inventory(self):
        code, result = self.run_case(lambda root: (root / NAMES[2] / "migration-inventory.txt").write_bytes(b"other"))
        self.assertEqual(code, 1)
        self.assertFalse(result["s1_checks"]["both_migration_inventories_exact"])

    def test_rejected_arm_must_not_report_unverified_zero_credit(self):
        def mutate(root):
            path = root / NAMES[-1] / "result.json"
            result = json.loads(path.read_text())
            result["rejection_pass"] = False
            path.write_text(json.dumps(result))
        code, result = self.run_case(mutate)
        self.assertEqual(code, 1)
        self.assertTrue(result["registered_journeys_same_pin"])
        self.assertFalse(result["registered_rejection_same_pin"])

    def test_policy_failure_or_missing_evidence_rejects_composite(self):
        for arm in (NAMES[0], NAMES[1], NAMES[-1]):
            for field, value in (("original_policy_criteria", {"AUTO-1d_approval_requested_only_where_required": "FAIL"}),
                                 ("approval_policy_observation", {})):
                def mutate(root):
                    path = root / arm / "result.json"
                    result = json.loads(path.read_text())
                    result[field] = value
                    path.write_text(json.dumps(result))
                code, result = self.run_case(mutate)
                self.assertEqual(code, 1)
                self.assertFalse(result["approval_policy_same_pin"])
                self.assertTrue(result["registered_journeys_same_pin"])

    def test_original_oracle_coverage_not_a_certificate(self):
        code, result = self.run_case()
        self.assertEqual(code, 0)
        self.assertTrue(result["registered_oracle_complete_same_pin"])
        self.assertEqual(result["registered_oracle_status_by_auto"]["crash"]["AUTO-3"], "NOT_RUN")
        self.assertFalse(result["registered_original_crash_gate3_pass"])
        self.assertFalse(result["gate3_certified"])

    def test_oracle_malformed_missing_or_inconsistent_rejected(self):
        for change in (
            lambda r: r.pop("registered_oracle"),
            lambda r: r["registered_oracle"]["criteria"].pop("AUTO-3a_same_spine_as_s1"),
            lambda r: r["registered_oracle"]["criteria"].update({"AUTO-4d_rate_limit_burst_absorbed": True}),
            lambda r: r["registered_oracle"]["criteria"].update({"AUTO-4d_rate_limit_burst_absorbed": "SUPERSEDED"}),
            lambda r: r["registered_oracle"]["manifest_sha256"].update({"other": "f"*64}),
            lambda r: r["registered_oracle"].update({"reported_gate3_pass": True}),
            lambda r: r["registered_oracle"].update({"first_unmet_step": ORACLE["STEPS"][0]}),
            lambda r: r["registered_oracle"]["criteria"].update({"AUTO-4b_no_execution_without_approval": "FAIL"}),
        ):
            def mutate(root):
                path = root / NAMES[1] / "result.json"
                result = json.loads(path.read_text()); change(result)
                path.write_text(json.dumps(result))
            code, result = self.run_case(mutate)
            self.assertEqual(code, 1)
            self.assertFalse(result["registered_oracle_complete_same_pin"])

    def test_explicit_original_failure_is_preserved_not_overridden(self):
        def mutate(root):
            path = root / NAMES[1] / "result.json"
            result = json.loads(path.read_text())
            result["registered_oracle"]["criteria"]["AUTO-4d_rate_limit_burst_absorbed"] = "FAIL"
            path.write_text(json.dumps(result))
        code, result = self.run_case(mutate)
        # Preserve mechanical success and the failed original grade, but fail the pair.
        self.assertTrue(result["paired_mechanics_and_adaptation"])
        self.assertFalse(result["paired_create_verified"])
        self.assertEqual(code, 1)
        self.assertEqual(result["registered_oracle_status_by_auto"]["crash"]["AUTO-4"], "FAIL")
        self.assertEqual(result["registered_oracle_sub_invariants"]["crash"]["AUTO-4d_rate_limit_burst_absorbed"], "FAIL")
        self.assertFalse(result["gate3_certified"])

    def test_missing_or_foreign_paired_create_is_rejected(self):
        for field in ("missing", "foreign_stack", "stale_binding", "wrong_attempt"):
            with self.subTest(field=field):
                def mutate(root):
                    folder = root / NAMES[1]
                    path = folder / "result.json"
                    row = json.loads(path.read_bytes())
                    if field == "missing":
                        row.pop("paired_create")
                    elif field == "stale_binding":
                        row["paired_create"]["create-journey.json"]["control_digest"] = "5"*64
                    else:
                        stack = json.loads((folder / "stack-proof.json").read_bytes())
                        if field == "wrong_attempt":
                            stack["attempt"] = 2
                            (folder / "actions-run-attempt.txt").write_text("2")
                            pair = row.pop("paired_create")
                            row["paired_create"] = PAIRED["bind"](
                                row, stack, pair["create-exit.json"], pair["create-journey.json"])
                        else:
                            stack["cluster_digest"] = "9"*64
                        for filename in ("stack-proof.json", "stack-proof-start.json"):
                            (folder / filename).write_text(json.dumps(stack))
                    path.write_text(json.dumps(row))
                code, result = self.run_case(mutate)
                self.assertEqual(code, 1)
                self.assertFalse(result["paired_create_verified"])
                self.assertFalse(result["gate3_certified"])

    def test_paired_create_requires_original_checks_even_with_valid_binding(self):
        for key in (*PAIRED["APPROVAL"]["CHECKS"], "kill", "receipt", "repeat", "replay", "rank", "same"):
            with self.subTest(key=key):
                def mutate(root):
                    folder = root / NAMES[1]
                    path = folder / "result.json"
                    row = json.loads(path.read_bytes())
                    stack = json.loads((folder / "stack-proof.json").read_bytes())
                    pair = row.pop("paired_create")
                    driver, journey = pair["create-exit.json"], pair["create-journey.json"]
                    if key == "kill":
                        driver["reached"]["kill_sent"] = False
                    elif key == "receipt":
                        journey["checks"]["original_receipt_recovered"] = False
                    elif key == "repeat":
                        journey["ticks"]["due_replay"]["measurement_completed_once"] = False
                    elif key == "replay":
                        journey["checks"]["replay_stable"] = False
                    elif key == "rank":
                        journey["checks"]["ranking_used"] = True
                    elif key == "same":
                        journey["control_digest"] = journey["run_digest"]
                    else:
                        row["registered_oracle"]["criteria"][key] = "NOT_RUN"
                    row["paired_create"] = PAIRED["bind"](row, stack, driver, journey)
                    path.write_text(json.dumps(row))
                code, result = self.run_case(mutate)
                self.assertEqual(code, 1)
                self.assertFalse(result["paired_create_verified"])
                self.assertFalse(result["registered_original_crash_gate3_pass"])

    def test_mixed_actions_runs_rejected_even_when_commit_and_tree_match(self):
        for file, value in (("actions-run-id.txt", "123457"), ("actions-run-attempt.txt", "0")):
            def mutate(root):
                (root / NAMES[1] / file).write_text(value)
            code, result = self.run_case(mutate)
            self.assertEqual(code, 1)
            self.assertFalse(result["actions_run_exact"])
            self.assertFalse(result["registered_oracle_complete_same_pin"])

    def test_stack_proof_missing_malformed_or_wrong_pin_refused(self):
        for name in NAMES:
            code, result = self.run_case(lambda root: (root / name / "stack-proof.json").unlink())
            self.assertEqual(code, 1)
            self.assertFalse(result["distinct_disposable_stacks"])
            self.assertFalse(result["disposable_stack_proof_checks"][name])
        for field, value in (
            ("schema", True), ("candidate", "e"*40), ("tree", "e"*40),
            ("artifact", NAMES[0]), ("run_id", "123457"), ("attempt", 2),
            ("container_digest", "bad"), ("cluster_digest", None), ("extra", "untrusted"),
        ):
            def mutate(root):
                file = root / NAMES[1] / "stack-proof.json"
                proof = json.loads(file.read_text())
                proof[field] = value
                file.write_text(json.dumps(proof))
                (root / NAMES[1] / "stack-proof-start.json").write_text(json.dumps(proof))
            code, result = self.run_case(mutate)
            self.assertEqual(code, 1)
            self.assertFalse(result["distinct_disposable_stacks"])
            self.assertFalse(result["registered_oracle_complete_same_pin"])

    def test_distinct_container_and_database_independently_required(self):
        for field in ("container_digest", "cluster_digest"):
            def mutate(root):
                source = json.loads((root / NAMES[0] / "stack-proof.json").read_text())
                file = root / NAMES[-1] / "stack-proof.json"
                proof = json.loads(file.read_text())
                proof[field] = source[field]
                file.write_text(json.dumps(proof))
                (root / NAMES[-1] / "stack-proof-start.json").write_text(json.dumps(proof))
            code, result = self.run_case(mutate)
            self.assertEqual(code, 1)
            self.assertTrue(all(result["disposable_stack_proof_checks"].values()))
            self.assertFalse(result["distinct_disposable_stacks"])
            self.assertFalse(result["gate3_certified"])

    def test_exact_capture_cannot_be_inferred_from_mechanics_pass(self):
        for name in NAMES[:2]:
            for change in (
                lambda r: r.pop("exact_create_capture"),
                lambda r: r["exact_create_capture"].pop("full_provider_body_matches_approval"),
                lambda r: r["exact_create_capture"].update(full_provider_body_matches_approval=1),
                lambda r: r["exact_create_capture"].update(approval_and_dispatch_precede_provider_post=False),
                lambda r: r["exact_create_capture"].update(extra=True),
                lambda r: r["guards"].update(exact_sealed_create=False),
            ):
                def mutate(root):
                    file = root / name / "result.json"
                    result = json.loads(file.read_text())
                    change(result)
                    file.write_text(json.dumps(result))
                code, result = self.run_case(mutate)
                self.assertEqual(code, 1)
                self.assertFalse(result["checks"]["both_exact_create_captures"])
                self.assertFalse(result["gate3_certified"])

    def test_start_end_evidence_required_and_must_match(self):
        for name in NAMES:
            code, result = self.run_case(lambda root: (root / name / "stack-proof-start.json").unlink())
            self.assertEqual(code, 1)
            self.assertFalse(result["disposable_stack_proof_checks"][name])
        for field, value in (("cluster_digest", "e"*64), ("container_digest", "f"*64), ("attempt", True), ("schema", True)):
            def mutate(root):
                path = root / NAMES[1] / "stack-proof-start.json"
                row = json.loads(path.read_text()); row[field] = value
                path.write_text(json.dumps(row))
            code, result = self.run_case(mutate)
            self.assertEqual(code, 1)
            self.assertFalse(result["distinct_disposable_stacks"])

