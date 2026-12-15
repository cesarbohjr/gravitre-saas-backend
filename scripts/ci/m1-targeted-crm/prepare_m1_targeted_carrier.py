from pathlib import Path
import hashlib
import sys

from prepare_m1_targeted_replan import prepare
from prepare_m1_targeted_signed_in_entry import adapt_driver, adapt_model

PIN_HISTORICAL_SOURCE="5fc9bee5f8cf333e77fa08469185c62001f8cf4c02ff4f4457a186d8383e618f"
root=Path(sys.argv[1])
# Only input records differ; leave the original checked-out fixture unchanged.
prior = root/"s2_crm_dataset_p.py"
prior_raw=prior.read_bytes()
if hashlib.sha256(prior_raw).hexdigest()!=PIN_HISTORICAL_SOURCE:
    raise ValueError("wrong original Case P dataset")
prior_source=prior_raw.decode()
for old,new in (
    ('CONTACT_ID = "9300001"','CONTACT_ID = "9310001"'),
    ('MEETING_ID = "9400001"','MEETING_ID = "9410001"'),
    ('MEETING_TITLE = "SYNTHETIC Northwind Logistics discovery call"','MEETING_TITLE = "SYNTHETIC discovery meeting cohort 1"'),
    ('MEETING_DAYS_AGO = 2','MEETING_DAYS_AGO = 4'),
    ('SCHEMA = "gravitre.m1.s2.crm-fixture.case-p/v1"','SCHEMA = "gravitre.m1.s2.crm-fixture.history-1/v1"'),
):
    if prior_source.count(old)!=1:
        raise ValueError("unexpected historical input seam")
    prior_source=prior_source.replace(old,new,1)
compile(prior_source,str(prior),"exec")
prior.write_text(prior_source)

driver=root/"s2_unattended.py"
model=root/"s2_stand_in_model.py"
hook=root/"s2_case_p_scheduler.py"
driver_source=adapt_driver(driver.read_bytes())
model_source=adapt_model(model.read_bytes(),"f08f760d66cbff077b2c3355d9a31e53828973ead9720222bd32239c8ac28091")
scheduler=prepare(hook.read_bytes())
old='select("id,metadata,created_at,workflow_run_id")'
assert scheduler.count(old)==1
scheduler=scheduler.replace(old,'select("id,metadata,created_at,workflow_run_id,recommendation_id")')
needle='        checks["measurement_does_not_revise_early"]'
assert scheduler.count(needle)==1
scheduler=scheduler.replace(needle,'''        lineage_diagnostics = {}
        original = (client.rpc("policy_default_recommendation_for_receipt", {
            "p_org": org_id, "p_run": run_id, "p_receipt": receipts[0]["id"],
        }).execute().data if len(receipts)==1 else None)
        lineage_diagnostics = {
            "receipt_lookup_returned_id": bool(isinstance(original, str) and original),
            "sole_actioned_and_success": len(actions) == len(successes) == 1,
            "actioned_has_recommendation": len(actions) == 1 and bool(actions[0].get("recommendation_id")),
            "verified_has_recommendation": len(successes) == 1 and bool(successes[0].get("recommendation_id")),
            "actioned_has_policy_basis": len(actions) == 1 and _meta(actions[0]).get("recommendation_selection_basis") == "policy_default",
            "verified_has_policy_basis": len(successes) == 1 and _meta(successes[0]).get("recommendation_selection_basis") == "policy_default",
            "actioned_matches_lookup": bool(isinstance(original,str) and original and len(actions)==1 and actions[0].get("recommendation_id")==original),
            "verified_matches_lookup": bool(isinstance(original,str) and original and len(successes)==1 and successes[0].get("recommendation_id")==original),
        }
        checks["original_recommendation_readback"] = bool(
            isinstance(original,str) and original and len(actions)==len(successes)==1
            and actions[0].get("recommendation_id") == successes[0].get("recommendation_id") == original
            and _meta(actions[0]).get("recommendation_selection_basis")
                == _meta(successes[0]).get("recommendation_selection_basis") == "policy_default")
'''+needle)
scheduler=scheduler.replace('"result": "measured", **checks, "passed": all(checks.values())',
    '"result": "measured", **checks, "lineage_diagnostics": locals().get("lineage_diagnostics", {}), "passed": all(checks.values())', 1)
for f,t in ((driver,driver_source),(model,model_source),(hook,scheduler)):
    compile(t,str(f),"exec")
    f.write_text(t)

