"""Compare independent disposable control/recovery stacks; never certify M1 here."""
import json
import sys
from pathlib import Path

root=Path(sys.argv[1])
def read(arm):
    try:
        x=json.loads((root/f"m1-unattended-{arm}"/"result.json").read_text())
        return x if isinstance(x,dict) else {}
    except (OSError,ValueError):
        return {}

a,b=map(read,("approve","crash"))
checks={
    "both_pins_exact":all(v.get("checkout")=="e05c3b63802827af57bf135945ae0da0c3c2c219"
        and v.get("tree")=="158eb0fa1c151fa158183856a705420f7d8e61e9" for v in (a,b)),
    "distinct_arms":a.get("arm")=="approve" and b.get("arm")=="crash",
    "uninterrupted_control_mechanics":a.get("mechanics_pass") is True,
    "forced_restart_mechanics":b.get("mechanics_pass") is True,
    "same_terminal_status":a.get("terminal_status")==b.get("terminal_status")=="completed",
    "same_terminal_reasons":bool(a.get("terminal_reason_digest") and a.get("terminal_reason_digest")==b.get("terminal_reason_digest")),
    "adaptive_observed_in_recovered_journey":b.get("adaptive_observed") is True,
}
print(json.dumps(dict(checks=checks,paired_mechanics_and_adaptation=all(checks.values()),
    paired_mechanics_pass=all(value for key,value in checks.items() if key != 'adaptive_observed_in_recovered_journey'),
    distinct_disposable_stacks=True,gate3_certified=False,m1_certified=False),sort_keys=True))
sys.exit(0 if all(checks.values()) else 1)
