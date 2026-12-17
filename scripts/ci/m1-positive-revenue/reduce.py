"""Only safe status flags and exact source identity; not original S2 or M1 certification."""
import json,sys
from pathlib import Path
root,mode,product,tree,status,denied=sys.argv[1:]
root=Path(root)
def read(name):
    try:
        d=json.loads((root/name).read_text())
        return d if isinstance(d,dict) else {}
    except (OSError,ValueError):
        return {}
x=read("research-consent.json")
expected=("exact_original_sentence","separate_signed_in_approver","original_objective_created",
 "source_derived_won_revenue_proposal","draft_not_authorized","wrong_fingerprint_no_revision",
 "exact_research_confirmation","confirmed_draft_no_dispatch","stale_revision_no_consent",
 "same_revision_consent","same_contract_and_plan","canonical_pending_approval",
 "separate_reviewer_sees_pending","replay_identical_consent_and_runs","one_provider_write_only",
 "zero_cross_tenant","proxy_egress_verified_zero")
common=("capped_full_census_observed","actual_filtered_provider_search","independent_won_source_reads")
if mode=="explicit":
    expected=expected+common+("filtered_cohort_rechecked","front_confirm_control_matches_core","confirmed_numeric_status_converges","front_continuation_control_matches_core")
else:
    raise SystemExit("unknown currency variant")
expected += ("one_bound_meeting_workflow","initial_run_approval_required","requester_cannot_self_approve",
 "reviewer_approves_run","separate_write_gate","one_fingerprinted_write","approved_fixture_create_only",
 "reviewer_approves_exact_write","run_completed","exactly_one_provider_create","one_receipt_and_action",
 "receipt_bound_to_created_record","future_event_in_target_window","no_revenue_from_approved_create_alone",
 "one_positive_verified_won_revenue","same_receipt_and_source","actual_independent_record_read",
 "signed_in_scoped_revenue_progress","replay_no_duplicate_credit","no_extra_provider_write")
checks={k:(x.get("checks") or {}).get(k) is True for k in expected}
guard={"exact_product":x.get("backend_sha")==product,"driver_exit_zero":status=="0",
       "no_external_network_attempt":denied=="0","exact_currency_variant":x.get("currency_mode")==mode}
passed=all(checks.values()) and all(guard.values())
def safe(v):
    return v if isinstance(v,str) and len(v)<100 and v.replace("_","").replace("-","").isalnum() else None
print(json.dumps({"candidate":product,"tree":tree,"scenario":"synthetic-post-action-won-revenue","currency_mode":mode,
    "stage":safe(x.get("stage")),"proposal_status":safe(x.get("proposal_status")),
    "proposal_reason":safe(x.get("proposal_reason")),"checks":checks,"guards":guard,
    "http":{k:v for k,v in (x.get("http") or {}).items() if safe(k) and type(v) is int and 100<=v<600},
    "confirmation_refusals":{k:v for k,v in (x.get("confirmation_refusals") or {}).items() if safe(k) and safe(v)},
    "census_counts":{k:v for k,v in (x.get("census_counts") or {}).items() if safe(k) and type(v) is int and 0<=v<=100},
    "diagnostic_class":safe(x.get("exception_type") or read("diagnostic.json").get("exception_class")),
    "passed":passed,"original_s2_certified":False,"m1_certified":False},sort_keys=True))
sys.exit(0 if passed else 1)

