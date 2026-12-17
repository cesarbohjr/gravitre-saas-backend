"""Compare independent disposable control/recovery stacks; never certify M1 here."""
import json
import sys
import re
from pathlib import Path

if len(sys.argv) != 4 or any(not re.fullmatch(r"[a-f0-9]{40}", value) for value in sys.argv[2:]):
    raise SystemExit("Exact development commit and tree required")
root=Path(sys.argv[1])
commit,tree=sys.argv[2:]
def read(arm):
    try:
        x=json.loads((root/f"m1-unattended-{arm}"/"result.json").read_text())
        return x if isinstance(x,dict) else {}
    except (OSError,ValueError):
        return {}

a,b=map(read,("approve","crash"))
checks={
    "both_pins_exact":all(v.get("checkout")==commit
        and v.get("tree")==tree for v in (a,b)),
    "distinct_arms":a.get("arm")=="approve" and b.get("arm")=="crash",
    "uninterrupted_control_mechanics":a.get("mechanics_pass") is True,
    "forced_restart_mechanics":b.get("mechanics_pass") is True,
    "same_terminal_status":a.get("terminal_status")==b.get("terminal_status")=="completed",
    "same_terminal_reasons":bool(a.get("terminal_reason_digest") and a.get("terminal_reason_digest")==b.get("terminal_reason_digest")),
    "adaptive_observed_in_control_journey":a.get("adaptive_observed") is True,
    "adaptive_observed_in_recovered_journey":b.get("adaptive_observed") is True,
}
print(json.dumps(dict(checks=checks,paired_mechanics_and_adaptation=all(checks.values()),
    distinct_disposable_stacks=True,gate3_certified=False,m1_certified=False),sort_keys=True))
sys.exit(0 if all(checks.values()) else 1)
