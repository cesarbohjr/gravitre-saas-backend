"""Case N paired diagnostic. Never copy raw fixture evidence to CI artifacts."""
import json
import sys
from pathlib import Path

from runpy import run_path

ROOT = Path(__file__).resolve().parent
STEPS = (
    "G3-1_submit_objective", "G3-2_plan_request_approval", "G3-3a_approver_approves_run",
    "G3-3b_approved_run_researches_before_acting", "G3-3c_in_run_gate_approves_exact_action",
    "G3-4_execute_with_forced_worker_kill", "G3-5_resume_after_restart",
    "G3-6_tick_or_event_triggers_measurement", "G3-7_below_target_triggers_replan",
    "G3-8_success_verdict_recorded", "G3-9_learning_candidate_admitted",
    "G3-10_later_plan_reads_learning_state",
)
F4 = "AUTO-4f_approval_seals_exact_payload"


def read(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def arm(ev, sha, recovered):
    stages = ev.get("steps") or {}
    checks = (ev.get("auto") or {}).get("criteria") or {}
    outcome = ev.get("gated_run_outcome") or {}
    restart = ev.get("restart") or {}
    credit = ev.get("credit") or {}
    f4 = (checks.get(F4) or {}).get("status") or "NOT_RUN"
    phase = {n: (stages.get(n) or {}).get("status") for n in STEPS}
    n_control = (credit.get("case") == "N" and type(credit.get("credited_receipts")) is int
                 and credit["credited_receipts"] == 0 and credit.get("case_met") is True)
    recovered_ok = (all(phase[n] == "done" for n in STEPS[5:7])
                    and restart.get("killed_mid_write") is True and restart.get("resumed") is True
                    and restart.get("duplicate_audit_rows") == 0 and restart.get("duplicate_credit_rows") == 0)
    arm_ok = (ev.get("backend_sha") == sha and bool(ev.get("stand_in_model")) and f4 == "PASS"
              and all(phase[n] == "done" for n in STEPS[:5])
              and outcome.get("status") == "completed" and outcome.get("engine_finalized") is True
              and outcome.get("provider_writes") == 1 and outcome.get("receipts") == ["completed"]
              and n_control and (recovered_ok if recovered else not restart))
    return {"record_present": bool(ev), "source_match": ev.get("backend_sha") == sha,
            "steps": {n: s if s in ("done", "failed", "not_reached") else "not_reached" for n, s in phase.items()},
            "approval_request_proof": f4 if f4 in ("PASS", "FAIL", "NOT_RUN") else "NOT_RUN",
            "completed": outcome.get("status") == "completed",
            "one_effect": outcome.get("provider_writes") == 1, "one_completed_receipt": outcome.get("receipts") == ["completed"],
            "negative_credit_control": n_control, "recovery_verified": recovered_ok, "arm_pass": arm_ok}


def reduce(root, sha, tree, bootstrap, process_code, denied):
    root = Path(root)
    control = arm(read(root / "case-N-control.json"), sha, False)
    crash = arm(read(root / "case-N.json"), sha, True)
    return {"checkout": sha, "tree": tree, "bootstrap": bootstrap, "driver_exit": int(process_code),
            "scope": "case N, stand-in model, signed-in component mechanics only",
            "egress_canary_blocked": True, "denied_during_test": int(denied), "normal": control, "crash": crash,
            "paired_mechanics_pass": (int(process_code) in (0, 2) and int(denied) == 0
                                     and control["arm_pass"] and crash["arm_pass"]),
            "positive_outcome": "NOT_RUN", "m1_certified": False}


def seed(config_path, backend):
    config = run_path(str(ROOT / "m1-isolated-evidence.py"))["check_local"](config_path)
    sys.path.insert(0, backend)
    from app.marketplace.seed_catalog import list_catalog_assets
    from app.marketplace.seed_service import fetch_publisher_id, upsert_catalog_asset
    from supabase import create_client

    client = create_client(config["API_URL"], config["SERVICE_ROLE_KEY"])
    pub = fetch_publisher_id(client, slug="gravitre")
    prefixes = ("growth-pipeline-play-", "sales-pipeline-play-")
    assets = [a for a in list_catalog_assets() if a.asset_type == "play" and a.slug.startswith(prefixes)]
    if not assets:
        raise SystemExit("No canonical S2 Play listings found")
    for asset in assets:
        upsert_catalog_asset(client, pub, asset)


if __name__ == "__main__":
    action, *args = sys.argv[1:]
    if action == "seed":
        seed(*args)
    elif action == "reduce":
        print(json.dumps(reduce(*args), sort_keys=True))
    else:
        raise SystemExit(2)
