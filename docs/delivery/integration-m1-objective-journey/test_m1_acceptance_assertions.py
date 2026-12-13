"""Qualify the M1 acceptance assertions on synthetic records (FIXTURE, NOT M1 ACCEPTANCE).

Every record is synthetic, shaped like the real rows (write_invoke_idempotency,
run_approvals, core_planner_step_handoffs, intelligence_outcome_events) and the
Nango/Freshservice stand-in's writes. Passing here proves the assertions catch what
they claim to catch. It never proves M1: only a registered readback can.

Run: python -m pytest docs/delivery/integration-m1-objective-journey/test_m1_acceptance_assertions.py -q
The product cross-check (last test) also needs backend/ on sys.path; it is added below.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from m1_acceptance import evaluate

ORG, OBJ, RUN, OTHER_RUN = "org-1", "obj-1", "run-1", "run-2"
REQUESTER, REVIEWER = "user-requester", "user-reviewer"
RECEIPT, ACTIONED = "rcpt-1", "act-1"
REC = "rec-1"
ACTION = "freshservice.tickets.update_status"
COMMITTED = "2026-12-12T21:56:35.782451+00:00"
CONNECTOR, ENVIRONMENT, ACCOUNT = "conn-row-1", "acceptance", "acct-1"
SOURCE = {"connector_id": CONNECTOR, "environment": ENVIRONMENT, "account": ACCOUNT, "record_id": "4242"}


def _receipt(**over):
    row = {"id": RECEIPT, "org_id": ORG, "authority_run_id": RUN, "invoke_action": ACTION, "status": "completed",
           "claim_generation": 1, "dispatch_claim_generation": 1, "dispatch_committed_at": COMMITTED,
           "connector_id": CONNECTOR, "result": {"settlement": "dispatch"}}
    row.update(over)
    return row


def _gr(receipt=RECEIPT, run=RUN):
    return {"runId": run, "action": ACTION, "receiptId": receipt, "committedAt": COMMITTED, "dispatchGeneration": 1,
            "source": dict(SOURCE)}


def _actioned(**meta):
    m = {"verification_state": "ACTIONED", "objective_id": OBJ, "objective_credit_basis": "durable_receipt",
         "governed_receipt": _gr(),
         "source_record_candidates": [{"system": "freshservice", "record_type": "ticket", "record_id": "4242"}]}
    m.update(meta)
    return {"id": ACTIONED, "outcome_event": "play_business_result", "recommendation_id": None,
            "workflow_run_id": RUN, "metadata": m}


def _decision(metric, *, rid=None, state="VERIFIED SUCCESS", receipt=RECEIPT, run=RUN, counted=True, **meta):
    m = {"verification_state": state, "objective_id": OBJ, "metric_key": metric, "delta_value": 6117.6,
         "counted_in_total": counted, "claim_key": f"{metric}|freshservice|ticket|4242",
         "decision_key": f"{ACTIONED}|{metric}|freshservice|ticket|4242", "governed_receipt": _gr(receipt, run),
         "verified_from_actioned_outcome_id": ACTIONED, "verification_method": "service_desk_ticket_reread",
         "source_of_record_verified": True, "provider_acceptance_is_business_verification": False,
         "evidence_ids": ["ev-1"], "recorded_at": "2026-12-12T21:56:36.84+00:00",
         "measurement_source": dict(SOURCE)}
    m.update(meta)
    return {"id": rid or f"dec-{metric}", "outcome_event": "play_business_result", "recommendation_id": None,
            "workflow_run_id": run, "metadata": m}


def positive(source="fixture"):
    ledger = [_actioned(), _decision("mttr"), _decision("mtta")]
    writes = [{"ticket_id": "4242", "connection_id": "conn-1", "account": ACCOUNT, "body": {"status": 4}}]
    rb = {
        "source": source, "selftest_switches": [],
        "candidate": {"sha": "090b1c627cae700605d64391f2909b56f7b7468a", "tree": "d690daac27e8db4e6391da72883aeb5d03bcac71"},
        "run": {"id": RUN, "org_id": ORG, "objective_id": OBJ, "requested_by": REQUESTER, "status": "completed",
                "environment": ENVIRONMENT},
        "approvals": [{"run_id": RUN, "approver_id": REVIEWER, "status": "approved"}],
        "handoffs": [{"run_id": RUN, "step_key": "sla-approved-status-update", "observed_recommendation_id": REC}],
        "provider_writes": writes, "receipts": [_receipt()], "ledger": ledger,
    }
    rb["replay"] = {"provider_writes": copy.deepcopy(writes), "receipts": [_receipt()], "ledger": copy.deepcopy(ledger)}
    return rb


def _failed(rb):
    return evaluate(rb)["failed"]


# --- positive case and the fixture/registered split -------------------------------------------

def test_positive_fixture_qualifies_assertions_but_is_not_m1():
    v = evaluate(positive())
    assert v["assertions_pass"] is True and v["failed"] == []
    assert v["m1_accepted"] is False and v["evidence_class"] == "fixture"
    assert v["label"] == "FIXTURE: assertions qualified, not M1 acceptance"
    assert v["recommendation_binding"] == "run_handoff"


def test_same_records_labelled_registered_are_accepted():
    v = evaluate(positive("registered"))
    assert v["m1_accepted"] is True and v["label"] == "M1 ACCEPTED"


@pytest.mark.parametrize("mutate", [
    lambda rb: rb.update(candidate={"sha": "", "tree": ""}),
    lambda rb: rb.update(source="fixture"),
], ids=["no-candidate", "fixture-source"])
def test_registered_verdict_needs_clean_registered_evidence(mutate):
    rb = positive("registered")
    mutate(rb)
    v = evaluate(rb)
    assert v["assertions_pass"] is True and v["m1_accepted"] is False


@pytest.mark.parametrize("switch,part", [
    ("JOURNEY_SELFTEST_ATTESTOR", "reviewer"),
    ("JOURNEY_SELFTEST_RATELIMIT", "dispatch"),
    ("JOURNEY_SELFTEST_WORKER_RUN_LOOKUP", "dispatch"),
    ("JOURNEY_SELFTEST_ACTIONED", "verification"),
    ("JOURNEY_SELFTEST_MEASURE_PREFLIGHT", "measurement"),
    ("JOURNEY_SELFTEST_SOMETHING_NEW", "unknown"),
])
def test_each_declared_diagnostic_substitute_blocks_acceptance(switch, part):
    rb = positive("registered")
    rb["selftest_switches"] = [switch]
    v = evaluate(rb)
    assert v["assertions_pass"] is True and v["m1_accepted"] is False
    assert v["diagnostic_substitutes"]["parts"] == [part]


def test_selftest_reviewer_visible_in_rows_blocks_acceptance_without_a_declared_switch():
    rb = positive("registered")
    rb["handoffs"][0]["observed_recommendation_id"] = "selftest-rec-62a305b8"
    v = evaluate(rb)
    assert v["assertions_pass"] is True and v["m1_accepted"] is False
    assert v["diagnostic_substitutes"]["declared"] == {}
    assert [d["part"] for d in v["diagnostic_substitutes"]["detected_from_rows"]] == ["reviewer"]


def test_actioned_on_an_unverified_run_is_a_verification_substitute():
    rb = positive("registered")
    rb["run"]["status"] = "verification_inconclusive"
    v = evaluate(rb)
    assert v["m1_accepted"] is False and "A1_one_run_separately_approved" in v["failed"]
    assert "verification" in v["diagnostic_substitutes"]["parts"]


def test_clean_registered_readback_has_no_substitutes():
    assert evaluate(positive("registered"))["diagnostic_substitutes"] == {
        "declared": {}, "detected_from_rows": [], "parts": []}


def test_direct_recommendation_binding_is_recognized():
    rb = positive("registered")
    rb["ledger"][0]["recommendation_id"] = REC
    rb["replay"]["ledger"][0]["recommendation_id"] = REC
    v = evaluate(rb)
    assert v["m1_accepted"] is True and v["recommendation_binding"] == "direct"


# --- negatives the directive names --------------------------------------------------------------

def test_approval_without_receipt_is_not_acceptance():
    rb = positive("registered")
    rb["receipts"] = rb["replay"]["receipts"] = []
    v = evaluate(rb)
    assert v["m1_accepted"] is False
    assert {"A3_one_durable_receipt", "A4_actioned_bound_to_receipt_action_recommendation",
            "A5_independent_measurement_bound"} <= set(v["failed"])


def test_missing_independent_measurement_is_not_acceptance():
    rb = positive("registered")
    rb["ledger"] = [_actioned()]
    rb["replay"]["ledger"] = [_actioned()]
    assert {"A5_independent_measurement_bound", "A6_no_duplicate_credit"} <= set(_failed(rb))


def test_duplicate_credit_is_not_acceptance():
    rb = positive("registered")
    dup = _decision("mttr", rid="dec-mttr-again")
    rb["ledger"].append(dup)
    rb["replay"]["ledger"].append(copy.deepcopy(dup))
    assert _failed(rb) == ["A6_no_duplicate_credit"]


def test_replay_that_adds_credit_is_not_acceptance():
    rb = positive("registered")
    rb["replay"]["ledger"].append(_decision("first_response", rid="dec-new"))
    assert _failed(rb) == ["A8_replay_identical"]


def test_replay_that_changes_measurement_identity_is_not_acceptance():
    rb = positive("registered")
    rb["replay"]["ledger"][1]["id"] = "dec-mttr-rewritten"
    assert _failed(rb) == ["A8_replay_identical"]


def test_replay_that_writes_again_or_mints_a_receipt_is_not_acceptance():
    rb = positive("registered")
    rb["replay"]["provider_writes"].append(copy.deepcopy(rb["provider_writes"][0]))
    assert _failed(rb) == ["A8_replay_identical"]
    rb = positive("registered")
    rb["replay"]["receipts"] = [_receipt(id="rcpt-2")]
    assert _failed(rb) == ["A8_replay_identical"]


def test_missing_replay_readback_is_not_acceptance():
    rb = positive("registered")
    del rb["replay"]
    assert _failed(rb) == ["A8_replay_identical"]


# --- further negatives on each binding ----------------------------------------------------------

@pytest.mark.parametrize("mutate,expected", [
    (lambda rb: rb.update(approvals=[]), "A1_one_run_separately_approved"),
    (lambda rb: rb.update(approvals=[{"run_id": RUN, "approver_id": REQUESTER, "status": "approved"}]),
     "A1_one_run_separately_approved"),
    (lambda rb: rb["run"].update(status="verification_inconclusive"), "A1_one_run_separately_approved"),
    (lambda rb: rb.update(provider_writes=[]), "A2_one_confirmed_effect"),
    (lambda rb: rb.update(provider_writes=rb["provider_writes"] * 2), "A2_one_confirmed_effect"),
], ids=["no-approval", "self-approval", "run-not-completed", "no-effect", "two-effects"])
def test_run_and_effect_negatives(mutate, expected):
    rb = positive("registered")
    mutate(rb)
    assert expected in _failed(rb)


@pytest.mark.parametrize("status", ["uncertain", "in_progress", "failed"])
def test_unsettled_receipt_is_not_acceptance(status):
    rb = positive("registered")
    rb["receipts"] = [_receipt(status=status)]
    assert "A3_one_durable_receipt" in _failed(rb)


def test_receipt_without_dispatch_commit_or_from_a_stale_claim_is_not_acceptance():
    for over in ({"dispatch_committed_at": None}, {"dispatch_claim_generation": 0}):
        rb = positive("registered")
        rb["receipts"] = [_receipt(**over)]
        assert "A3_one_durable_receipt" in _failed(rb)


def test_two_receipts_for_the_run_is_not_acceptance():
    rb = positive("registered")
    rb["receipts"].append(_receipt(id="rcpt-2"))
    assert "A3_one_durable_receipt" in _failed(rb)


@pytest.mark.parametrize("mutate", [
    lambda rb: rb["ledger"][0]["metadata"].update(governed_receipt=_gr(receipt="rcpt-other")),
    lambda rb: rb["ledger"][0]["metadata"]["governed_receipt"].update(action="freshservice.tickets.close"),
    lambda rb: rb["ledger"][0]["metadata"].update(objective_credit_basis="provider_acceptance"),
    lambda rb: rb.update(handoffs=[]),
    lambda rb: rb["handoffs"].append({"run_id": RUN, "step_key": "x", "observed_recommendation_id": "rec-2"}),
    lambda rb: rb["ledger"][0].update(recommendation_id="rec-2"),
    lambda rb: rb["ledger"].append(_actioned() | {"id": "act-2"}),
], ids=["other-receipt", "other-action", "credit-basis", "no-recommendation", "ambiguous-recommendation",
        "wrong-recommendation", "two-actioned"])
def test_actioned_binding_negatives(mutate):
    rb = positive("registered")
    mutate(rb)
    v = evaluate(rb)
    assert "A4_actioned_bound_to_receipt_action_recommendation" in v["failed"] and v["m1_accepted"] is False


@pytest.mark.parametrize("meta", [
    {"provider_acceptance_is_business_verification": True},
    {"source_of_record_verified": False},
    {"evidence_ids": []},
    {"verification_method": ""},
    {"recorded_at": "2026-12-12T21:56:30+00:00"},   # measured before the receipt committed
    {"recommendation_id": "rec-2"},
], ids=["provider-ack-as-verification", "not-source-of-record", "no-evidence", "no-method",
        "measured-before-commit", "other-recommendation"])
def test_measurement_that_is_not_independent_is_not_acceptance(meta):
    rb = positive("registered")
    for ledger in (rb["ledger"], rb["replay"]["ledger"]):
        ledger[1]["metadata"].update(meta)
    assert "A5_independent_measurement_bound" in _failed(rb)


def test_verified_without_receipt_is_stray_credit():
    rb = positive("registered")
    stray = _decision("csat", rid="dec-stray", receipt="rcpt-other")
    rb["ledger"].append(stray)
    rb["replay"]["ledger"].append(copy.deepcopy(stray))
    assert _failed(rb) == ["A7_no_unbound_credit"]


def test_credit_from_another_run_is_stray_credit():
    rb = positive("registered")
    stray = _decision("csat", rid="dec-other-run", run=OTHER_RUN)
    rb["ledger"].append(stray)
    rb["replay"]["ledger"].append(copy.deepcopy(stray))
    assert _failed(rb) == ["A7_no_unbound_credit"]


@pytest.mark.parametrize("state", ["VERIFIED FAILURE", "INCONCLUSIVE"])
def test_only_inconclusive_or_failed_decisions_are_not_acceptance(state):
    rb = positive("registered")
    rb["ledger"] = [_actioned(), _decision("mttr", state=state), _decision("mtta", state=state)]
    rb["replay"]["ledger"] = copy.deepcopy(rb["ledger"])
    assert "A5_independent_measurement_bound" in _failed(rb)


def test_uncounted_success_is_not_credit():
    rb = positive("registered")
    rb["ledger"] = [_actioned(), _decision("mttr", counted=False)]
    rb["replay"]["ledger"] = copy.deepcopy(rb["ledger"])
    assert "A5_independent_measurement_bound" in _failed(rb)


# --- cross-check against the product's own credit decision ---------------------------------------

def test_product_credit_agrees_on_the_synthetic_records():
    """Where both decide, the oracle and the product's credit_objective_results must agree.

    The oracle is stricter on purpose: duplicates the product's claim index would refuse
    at write time are refused here too, and binding to the run's recommendation and to
    a provider re-read is checked here and not by the product.
    """
    backend = HERE.parents[2] / "backend"
    sys.path.insert(0, str(backend))
    # An import error fails this test; it is never skipped.
    from app.services.objective_outcome_receipts import credit_objective_results

    good = positive("registered")
    product = credit_objective_results(good["ledger"], OBJ)
    assert product["creditedReceipts"] == 1 and set(product["attributedToObjective"]) == {"mttr", "mtta"}
    assert evaluate(good)["m1_accepted"] is True
    no_measure = credit_objective_results([_actioned()], OBJ)
    assert no_measure["creditedReceipts"] == 0 and no_measure["attributedToObjective"] == {}
    stray = credit_objective_results([_actioned(), _decision("mttr", receipt="rcpt-other")], OBJ)
    assert stray["creditedReceipts"] == 0 and stray["verifiedWithoutReceipt"] == 1


# --- A9: the measurement read the source the authorized write changed ----------------------------

def _set_source(rb, **over):
    for row in rb["ledger"]:
        if "measurement_source" in row["metadata"]:
            src = dict(row["metadata"]["measurement_source"])
            for k, v in over.items():
                if v is None:
                    src.pop(k, None)
                else:
                    src[k] = v
            row["metadata"]["measurement_source"] = src
    rb["replay"]["ledger"] = copy.deepcopy(rb["ledger"])


@pytest.mark.parametrize("over", [
    {"connector_id": "conn-row-2"}, {"environment": "production"}, {"account": "acct-2"}, {"record_id": "4243"},
    {"connector_id": None}, {"environment": None}, {"account": None}, {"record_id": None},
], ids=["other-connector", "other-environment", "other-account", "other-record",
        "no-connector", "no-environment", "no-account", "no-record"])
def test_a_mismatched_or_unnamed_measurement_source_earns_no_acceptance(over):
    rb = positive("registered")
    _set_source(rb, **over)
    v = evaluate(rb)
    assert v["failed"] == ["A9_measurement_source_matches_write"] and v["m1_accepted"] is False


def test_today_measurement_rows_record_no_source_and_fail_a9():
    # The product's VERIFIED rows carry no measurement_source today (gap for the measurement owner).
    rb = positive("registered")
    for row in rb["ledger"]:
        row["metadata"].pop("measurement_source", None)
    rb["replay"]["ledger"] = copy.deepcopy(rb["ledger"])
    v = evaluate(rb)
    assert v["failed"] == ["A9_measurement_source_matches_write"] and v["m1_accepted"] is False


@pytest.mark.parametrize("mutate", [
    lambda rb: rb["receipts"][0].pop("connector_id"),
    lambda rb: rb["run"].pop("environment"),
    lambda rb: rb["provider_writes"][0].pop("account"),
    lambda rb: rb["ledger"][0]["metadata"].update(source_record_candidates=[]),
], ids=["receipt-without-connector", "run-without-environment", "write-without-account", "actioned-without-record"])
def test_an_unprovable_write_side_cannot_be_matched(mutate):
    rb = positive("registered")
    mutate(rb)
    v = evaluate(rb)
    assert "A9_measurement_source_matches_write" in v["failed"] and v["m1_accepted"] is False


# --- founder-confirmed frozen one-option SLA profile -------------------------------------------

def _frozen_sla():
    rb = positive()
    rb["profile"] = "frozen_sla"
    rb["handoffs"] = []
    rb["sla_scope"] = {
        "objective_id": OBJ, "statement": "Reduce SLA breaches by 20% this quarter",
        "metric_key": "sla_compliance", "revision_id": "rev-1", "executed_revision_id": "rev-1",
        "environment_id": "env-1", "executed_environment_id": "env-1", "plan_unchanged": True,
        "eligible_writes": [["sla-rescue", ACTION]], "selected_write": ["sla-rescue", ACTION],
    }
    rb["nexus"] = {"reviewer_mode": "not_configured", "model_calls": 0, "attestations": 0}
    base = _recovery_snapshot(rb)
    rb["runs"] = base["runs"]
    rb["replay"] = copy.deepcopy(base)
    rb["recovery"] = {"scenario": "clean", "replay": {
        "before": base, "after": copy.deepcopy(base),
        "approval_replayed": True, "execute_reused_claim": True, "measurement_replayed": True}}
    return rb


def test_frozen_sla_qualifies_without_a_nexus_recommendation():
    v = evaluate(_frozen_sla())
    assert v["assertions_pass"] and not v["m1_accepted"]
    assert v["recommendation_binding"] == "not_applicable"
    assert v["nexus_review"] == {"status": "N/A", "reason": "no_qualifying_shortlist",
                                 "reviewer_mode": "not_configured"}


@pytest.mark.parametrize("key,value", [
    ("objective_id", "another-objective"), ("statement", "Resolve another SLA objective"),
    ("metric_key", "churn"), ("executed_revision_id", "other-revision"),
    ("executed_environment_id", "other-environment"), ("plan_unchanged", False),
    ("eligible_writes", []), ("eligible_writes", [["sla-rescue", ACTION], ["other-play", ACTION]]),
    ("selected_write", ["other-play", ACTION]),
])
def test_frozen_sla_profile_refuses_wrong_scope(key, value):
    rb = _frozen_sla()
    rb["sla_scope"][key] = value
    v = evaluate(rb)
    assert not v["assertions_pass"] and "A0_frozen_sla_scope" in v["failed"]
    assert v["nexus_review"]["status"] != "N/A"


@pytest.mark.parametrize("mutate", [
    lambda rb: rb["handoffs"].append({"run_id": RUN, "observed_recommendation_id": None}),
    lambda rb: rb["nexus"].update(model_calls=1),
    lambda rb: rb["nexus"].update(attestations=1),
    lambda rb: rb["nexus"].pop("model_calls"),
    lambda rb: rb["nexus"].update(attestations=False),
    lambda rb: rb["nexus"].update(reviewer_mode="configured"),
    lambda rb: rb["ledger"][0].update(recommendation_id=REC),
    lambda rb: rb["ledger"][1]["metadata"].update(recommendation_id=REC),
    lambda rb: rb["replay"]["ledger"][1].update(recommendation_id=REC),
])
def test_frozen_sla_refuses_unexpected_or_unproved_nexus_activity(mutate):
    rb = _frozen_sla()
    mutate(rb)
    v = evaluate(rb)
    assert "A4_frozen_sla_no_nexus" in v["failed"] and not v["m1_accepted"]


def test_absent_recommendation_does_not_select_the_sla_profile():
    rb = _frozen_sla()
    rb.pop("profile")
    assert "A4_actioned_bound_to_receipt_action_recommendation" in _failed(rb)


def test_unknown_profile_fails_closed():
    rb = positive("registered")
    rb["profile"] = "some-other-exception"
    assert "A0_acceptance_profile" in _failed(rb)


@pytest.mark.parametrize("mutate,gate", [
    (lambda rb: rb["approvals"][0].update(approver_id=REQUESTER), "A1_one_run_separately_approved"),
    (lambda rb: rb["run"].pop("requested_by"), "A1_one_run_separately_approved"),
    (lambda rb: rb["receipts"].clear(), "A3_one_durable_receipt"),
    (lambda rb: rb["ledger"][0]["metadata"]["governed_receipt"].update(action="other.action"),
     "A4_actioned_bound_to_receipt_action"),
    (lambda rb: rb["ledger"][1]["metadata"].update(source_of_record_verified=False),
     "A5_independent_measurement_bound"),
    (lambda rb: _set_source(rb, account="wrong-account"), "A9_measurement_source_matches_write"),
    (lambda rb: rb["replay"]["provider_writes"].clear(), "A8_replay_identical"),
])
def test_frozen_sla_keeps_non_nexus_gates(mutate, gate):
    rb = _frozen_sla()
    mutate(rb)
    assert gate in _failed(rb)


def _recovery_snapshot(rb):
    return copy.deepcopy({**{k: rb[k] for k in ("receipts", "provider_writes", "ledger")},
                          "runs": [{"id": RUN, "status": "completed"}]})


def _recovery_fixture():
    rb = _frozen_sla()
    rb["receipts"][0]["idempotency_key"] = "original-key"
    base = _recovery_snapshot(rb)
    rb["replay"] = copy.deepcopy(base)
    pre_restart = copy.deepcopy(base)
    pre_restart["runs"][0]["status"] = "running"
    pre_restart["receipts"][0].update(status="in_progress")
    pre_restart["ledger"] = []
    post_restart = copy.deepcopy(base)
    post_restart["ledger"] = [_actioned()]
    empty = {k: [] for k in base}
    rb["runs"] = base["runs"]
    rb["recovery"] = {
        "scenario": "restart_reinstall",
        "replay": {"before": copy.deepcopy(base), "after": copy.deepcopy(base),
                   "approval_replayed": True, "execute_reused_claim": True, "measurement_replayed": True},
        "restart": {"before": pre_restart, "after": post_restart, "killed_pid": 12, "kill_returncode": -9,
                    "worker_pids": [13], "worker_processed": True},
        "install_retry": {"before": copy.deepcopy(empty), "interrupted": copy.deepcopy(empty),
                          "after": copy.deepcopy(empty),
                          "fault_reached": True, "reused_workflow": True, "policy_unchanged": True},
        "reinstall": {"before": copy.deepcopy(base), "after": copy.deepcopy(base),
                      "reused_workflow": True, "policy_unchanged": True, "measurement_replayed": True},
    }
    return rb


def test_frozen_sla_recovery_all_operations_pass_on_fixture():
    v = evaluate(_recovery_fixture())
    assert v["assertions_pass"] and not v["m1_accepted"]


@pytest.mark.parametrize("name", ["replay", "restart", "install_retry", "reinstall"])
def test_missing_recovery_operation_fails_closed(name):
    rb = _recovery_fixture()
    rb["recovery"].pop(name)
    assert set(_failed(rb)) & {f"A8_{name}_evidence"}


@pytest.mark.parametrize("name,key", [("replay", "execute_reused_claim"), ("replay", "measurement_replayed"),
                                      ("restart", "worker_processed"), ("reinstall", "reused_workflow"),
                                      ("install_retry", "fault_reached")])
def test_equal_snapshots_without_operation_evidence_fail(name, key):
    rb = _recovery_fixture()
    rb["recovery"][name][key] = False
    assert f"A8_{name}_evidence" in _failed(rb)


@pytest.mark.parametrize("name,key,change", [
    ("replay", "provider_writes", lambda rows: rows[0]["body"].update(status=5)),
    ("replay", "receipts", lambda rows: rows.append(_receipt(id="foreign", authority_run_id=OTHER_RUN))),
    ("replay", "ledger", lambda rows: rows[1]["metadata"]["measurement_source"].update(account="other")),
    ("replay", "ledger", lambda rows: rows.append(_decision("mttr", state="INCONCLUSIVE", rid="uncredited-duplicate"))),
    ("restart", "receipts", lambda rows: rows[0].update(id="replacement")),
    ("restart", "provider_writes", lambda rows: rows.append(copy.deepcopy(rows[0]))),
    ("restart", "ledger", lambda rows: rows.append(_decision("mttr"))),
    ("reinstall", "runs", lambda rows: rows.append({"id": OTHER_RUN, "status": "completed"})),
    ("install_retry", "provider_writes", lambda rows: rows.append({"ticket_id": "extra"})),
])
def test_recovery_rejects_changed_or_added_state(name, key, change):
    rb = _recovery_fixture()
    change(rb["recovery"][name]["after"][key])
    assert f"A8_{name}_evidence" in _failed(rb)


def test_restart_snapshot_already_completed_is_not_recovery_evidence():
    rb = _recovery_fixture()
    rb["recovery"]["restart"]["before"]["receipts"][0].update(status="completed")
    assert "A8_restart_evidence" in _failed(rb)


@pytest.mark.parametrize("side,change", [
    ("before", {"dispatch_committed_at": None}),
    ("before", {"dispatch_claim_generation": None}),
    ("before", {"dispatch_claim_generation": True}),
    ("before", {"claim_generation": 2, "dispatch_claim_generation": 2}),
    ("after", {"dispatch_committed_at": "2026-12-12T21:57:00+00:00"}),
])
def test_restart_requires_the_original_durable_dispatch_fence(side, change):
    rb = _recovery_fixture()
    rb["recovery"]["restart"][side]["receipts"][0].update(change)
    assert "A8_restart_evidence" in _failed(rb)


def test_clean_case_cannot_claim_complete_m1():
    rb = _recovery_fixture()
    rb.update(source="registered")
    rb["recovery"]["scenario"] = "clean"
    for key in ("restart", "install_retry", "reinstall"):
        rb["recovery"].pop(key)
    v = evaluate(rb)
    assert v["assertions_pass"] and not v["m1_accepted"]



def test_interrupted_install_state_cannot_disappear_before_retry_snapshot():
    rb = _recovery_fixture()
    rb["recovery"]["install_retry"]["interrupted"]["runs"] = [{"id": OTHER_RUN, "status": "pending"}]
    assert "A8_install_retry_evidence" in _failed(rb)


# --- A9 product cross-check: receipt binding is not measurement-source binding ---

def _a9_credit_calculator():
    backend = HERE.parents[2] / "backend"
    sys.path.insert(0, str(backend))
    from app.services.objective_outcome_receipts import credit_objective_results

    return credit_objective_results


@pytest.mark.parametrize("override", [
    {"connector_id": "unrelated-connector"}, {"environment": "other-environment"},
    {"account": "unrelated-account"}, {"record_id": "9999"},
    {"connector_id": None}, {"environment": None}, {"account": None}, {"record_id": None},
], ids=["wrong-connector", "wrong-environment", "wrong-account", "wrong-record",
        "no-connector", "no-environment", "no-account", "no-record"])
def test_product_a9_refuses_missing_or_mismatched_sources(override):
    """Qualify the negative against the real product calculation, not a stub.

    The receipt, run and ACTIONED identity are deliberately unchanged, so
    success here cannot be credited to the earlier receipt-binding guard.
    """
    rb = _frozen_sla()
    credit = _a9_credit_calculator()
    positive_credit = credit(rb["ledger"], OBJ)
    assert positive_credit["creditedReceipts"] == 1 and positive_credit["attributedToObjective"]

    _set_source(rb, **override)
    # Keep A8 recovery evidence internally consistent. Only A9 should fail.
    snapshot = _recovery_snapshot(rb)
    rb["replay"] = copy.deepcopy(snapshot)
    rb["recovery"]["replay"].update(before=copy.deepcopy(snapshot), after=copy.deepcopy(snapshot))
    assert evaluate(rb)["failed"] == ["A9_measurement_source_matches_write"]

    negative = credit(rb["ledger"], OBJ)
    assert negative["creditedReceipts"] == 0 and not negative["attributedToObjective"]


def test_product_a9_refuses_a_legacy_receipt_without_an_original_source():
    rb = _frozen_sla()
    for row in rb["ledger"]:
        row["metadata"]["governed_receipt"].pop("source")
    result = _a9_credit_calculator()(rb["ledger"], OBJ)
    assert result["creditedReceipts"] == 0 and result["attributedToObjective"] == {}



@pytest.mark.parametrize("key,value,queried", [
    (None, None, True),
    ("connector_id", "unrelated-connector", False), ("environment", "other-environment", False),
    ("account", "unrelated-account", False), ("record_id", "9999", True),
    ("connector_id", None, False), ("environment", None, False),
    ("account", None, False), ("record_id", None, True),
], ids=["matching", "wrong-connector", "wrong-environment", "wrong-account", "wrong-record",
        "no-connector", "no-environment", "no-account", "no-record"])
def test_freshservice_a9_read_measures_only_original_verified_source(monkeypatch, key, value, queried):
    """Use the actual provider adapter with a stand-in transport and remote connection evidence."""
    import types
    from app.services import managed_service_desk_tools as adapter

    original = dict(SOURCE)
    actual = dict(original)
    if key is not None:
        actual[key] = value
    sent = []

    def connection(ctx, vendor, params):
        assert vendor == "freshservice" and params["connector_id"] == original["connector_id"]
        return ({"id": actual["connector_id"], "environment": actual["environment"]}, "connection", "integration",
                {"connection_config": {"subdomain": actual["account"]}})

    def proxy(ctx, **kwargs):
        sent.append((kwargs["method"], kwargs["endpoint"]))
        ticket = {"status": 4}
        if actual["record_id"] is not None:
            ticket["id"] = actual["record_id"]
        return {"ticket": ticket}

    monkeypatch.setattr(adapter, "_managed_connection", connection)
    monkeypatch.setattr(adapter, "_proxy_json", proxy)
    ctx = types.SimpleNamespace(expected_measurement_source=original, connector_id=original["connector_id"],
                                environment_name=original["environment"])
    args = {"connector_id": original["connector_id"], "ticket_id": original["record_id"]}
    if key is None:
        result = adapter._freshservice_tickets_get(ctx, args)
        assert result.success and result.measurement_source == original
    else:
        with pytest.raises(adapter.ToolValidationError):
            adapter._freshservice_tickets_get(ctx, args)
    assert sent == ([("GET", "/api/v2/tickets/4242")] if queried else [])


def test_a9_actioned_source_comes_from_the_receipt_and_sealed_write():
    from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG
    from app.services.objective_outcome_receipts import objective_receipt_metadata

    class ReceiptStore:
        def __init__(self, row):
            self.row = row

        def table(self, name):
            assert name == "write_invoke_idempotency"
            return self

        def select(self, fields):
            assert "original_args" in fields and "connector_id" in fields
            return self

        def eq(self, key, value):
            assert self.row[key] == value
            return self

        def execute(self):
            from types import SimpleNamespace
            return SimpleNamespace(data=[self.row])

    args = {"ticket_id": 4242, "connector_id": CONNECTOR, RECEIPT_SOURCE_ARG: dict(SOURCE)}
    store = ReceiptStore(_receipt(original_args=args))
    definition = {"_core_objective_binding": {"scope": {"org_id": ORG, "environment_name": ENVIRONMENT},
                                              "action": ACTION, "arguments": {"ticket_id": 4242,
                                                                             "connector_id": CONNECTOR}}}
    run_params = {"_core_objective_environment": {"id": "env-id"}}
    candidates = [{"record_id": "4242"}]

    def source():
        data = objective_receipt_metadata(store, ORG, RUN, ACTION, candidates, definition, run_params)
        return (data.get("governed_receipt") or {}).get("source")

    assert source() == SOURCE
    # The live marker, receipt connector and recorded ticket must still agree.
    definition["_core_objective_binding"]["scope"]["environment_name"] = "other"
    assert source() is None
    definition["_core_objective_binding"]["scope"]["environment_name"] = ENVIRONMENT
    store.row["connector_id"] = "another-connector"
    assert source() is None
    store.row["connector_id"] = CONNECTOR
    args["ticket_id"] = 9999
    assert source() is None
