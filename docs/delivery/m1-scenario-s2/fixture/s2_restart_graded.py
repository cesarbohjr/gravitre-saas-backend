"""One graded G3-4/G3-5 invocation: an uninterrupted control journey, then the forced-kill journey.

Nexus 7683577688 (G3-5, option A): the recovered run's terminal status and reasons must exactly equal those of an
uninterrupted control run on the same build, fixture and stack, in the same graded invocation. This wrapper runs
s2_unattended.py twice with the caller's environment:

  1. control: S2_KILL_MID_WRITE unset, evidence at <S2_EVIDENCE stem>-control.json;
  2. graded:  S2_KILL_MID_WRITE=1 and S2_CONTROL_EVIDENCE=<control evidence>, evidence at S2_EVIDENCE.

The graded journey records the control run id, status and reasons, and fails G3-5 continuation when they differ, when
the control is missing, or when build, fixture or stack differ. The exit code is the graded journey's.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    graded = Path(os.environ.get("S2_EVIDENCE", "s2-unattended.json"))
    control = graded.with_name(f"{graded.stem}-control{graded.suffix}")
    base = {k: v for k, v in os.environ.items() if k not in ("S2_KILL_MID_WRITE", "S2_CONTROL_EVIDENCE")}
    label = base.get("S2_LABEL", "")
    driver = [sys.executable, str(HERE / "s2_unattended.py")]

    print("== control (uninterrupted)", flush=True)
    rc = subprocess.run(driver, env={**base, "S2_EVIDENCE": str(control),
                                     "S2_LABEL": f"{label} [control: uninterrupted]".strip()}, check=False).returncode
    print(f"== control exit {rc}", flush=True)
    if not control.exists():
        print("CONTROL_MISSING: the graded journey runs without a control and fails G3-5 continuation", flush=True)

    print("== graded (forced kill + stale-sweep restart)", flush=True)
    return subprocess.run(driver, env={**base, "S2_EVIDENCE": str(graded), "S2_KILL_MID_WRITE": "1",
                                       "S2_CONTROL_EVIDENCE": str(control)}, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
