"""Only safe status flags and exact source identity; not original S2 or M1 certification."""
import json,sys
from pathlib import Path
root,arm,product,tree,status,denied=sys.argv[1:]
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
 "separate_reviewer_sees_pending","replay_identical_consent_and_runs","zero_provider_writes",
 "zero_cross_tenant","proxy_egress_verified_zero")
checks={k:(x.get("checks") or {}).get(k) is True for k in expected}
guard={"exact_product":x.get("backend_sha")==product,"driver_exit_zero":status=="0",
       "no_external_network_attempt":denied=="0"}
passed=all(checks.values()) and all(guard.values())
def safe(v):
    return v if isinstance(v,str) and len(v)<100 and v.replace("_","").replace("-","").isalnum() else None
print(json.dumps({"candidate":product,"tree":tree,"scenario":"bounded-source-derived-target-original-sentence",
    "stage":safe(x.get("stage")),"proposal_status":safe(x.get("proposal_status")),
    "proposal_reason":safe(x.get("proposal_reason")),"checks":checks,"guards":guard,
    "http":{k:v for k,v in (x.get("http") or {}).items() if safe(k) and type(v) is int and 100<=v<600},
    "diagnostic_class":safe(x.get("exception_type") or read("diagnostic.json").get("exception_class")),
    "passed":passed,"original_s2_certified":False,"m1_certified":False},sort_keys=True))
sys.exit(0 if passed else 1)
