from pathlib import Path
import hashlib
import sys

from prepare_m1_targeted_replan import prepare
from prepare_m1_targeted_signed_in_entry import adapt_driver, adapt_model

root=Path(sys.argv[1])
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
scheduler=scheduler.replace(needle,'''        original = (client.rpc("policy_default_recommendation_for_receipt", {
            "p_org": org_id, "p_run": run_id, "p_receipt": receipts[0]["id"],
        }).execute().data if len(receipts)==1 else None)
        checks["original_recommendation_readback"] = bool(
            isinstance(original,str) and original and len(actions)==len(successes)==1
            and actions[0].get("recommendation_id") == successes[0].get("recommendation_id") == original
            and _meta(actions[0]).get("recommendation_selection_basis")
                == _meta(successes[0]).get("recommendation_selection_basis") == "policy_default")
'''+needle)
for f,t in ((driver,driver_source),(model,model_source),(hook,scheduler)):
    compile(t,str(f),"exec")
    f.write_text(t)

