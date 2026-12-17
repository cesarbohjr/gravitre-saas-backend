"""Validate M1 runner pins and emit a minimal allowlisted evidence receipt."""
import json
import hashlib
import subprocess
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

TARGET = Path("docs/delivery/integration-m1-objective-journey/registered-target.json")
SHA = re.compile(r"[0-9a-f]{40}")
FAILURE_CODES = ("rate_limited", "prepared_lineage_required", "approval_scope_mismatch")
TERMINAL_CLASSES = {
    "approved run ended": "approved_run_missing_receipt_or_write",
    "expected exactly one governed effect": "effect_or_receipt_count",
    "receipt is uncertain": "receipt_uncertain",
    "receipt status=": "receipt_not_completed_or_uncommitted",
    "persisted Play claim": "play_claim_binding",
    "expected one ACTIONED row": "actioned_row_count",
    "credit not exactly one receipt": "measurement_not_credited",
    "governed write left no ACTIONED": "missing_actioned_outcome",
    "write not reached before kill": "interruption_did_not_reach_write",
    "install recovery changed": "reinstall_state_changed",
    "frozen SLA evidence failed": "qualification_gate_failed",
}


def pin():
    target = json.loads(TARGET.read_text())
    commit_sha, tree = target["candidate"], target["tree"]
    if commit_sha is None and tree is None:
        print("Runner ready for an exact qualification pin. Signed-in journeys not armed.")
        return
    if not all(isinstance(v, str) and SHA.fullmatch(v) for v in (commit_sha, tree)):
        raise SystemExit("Both candidate and tree must be full lowercase SHA-1s")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        print(f"candidate={commit_sha}\ntree={tree}", file=output)


def check_local(path):
    config = json.loads(Path(path).read_text())
    db = urlsplit(config["DB_URL"])
    if (config["API_URL"] != "http://127.0.0.1:54321" or db.scheme not in {"postgres", "postgresql"}
            or db.hostname != "127.0.0.1" or db.port != 54322 or db.path != "/postgres"
            or db.query or db.fragment):
        raise SystemExit("Refusing non-disposable Supabase endpoints")
    return config


def stack_identity(config_path, sha, tree, artifact):
    """Read the actual disposable DB container and cluster, not a generated run label.

    Called on the hosted runner after exact migration replay and again after
    the journey. Export domain-separated digests only; never raw IDs, secrets,
    URLs, container environment or provider data.
    """
    check_local(config_path)
    run = os.environ.get("GITHUB_RUN_ID", "")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    allowed = {"m1-unattended-approve", "m1-unattended-crash", "m1-unattended-reject", "m1-unattended-update-approve", "m1-unattended-update-recover",
               "m1-unattended-update-dated", "m1-signed-in-clean", "m1-signed-in-restart_reinstall"}
    if (os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("GITHUB_REF") != "refs/heads/development"
            or os.environ.get("GITHUB_SHA") != sha
            or not SHA.fullmatch(sha) or not SHA.fullmatch(tree)
            or artifact not in allowed
            or not re.fullmatch(r"[1-9][0-9]{0,19}", run)
            or not re.fullmatch(r"[1-9][0-9]{0,9}", attempt)):
        raise SystemExit("Invalid registered disposable stack identity context")

    def read(command):
        # Do not include subprocess stderr or arguments in exported evidence.
        try:
            return subprocess.run(command, check=True, capture_output=True, text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            raise SystemExit("Disposable stack identity read failed") from None

    raw = read(["docker", "inspect", "--type=container", "--format", "{{.Id}} {{.State.Running}}",
                "supabase_db_stack"])
    match = re.fullmatch(r"([0-9a-f]{64}) true", raw)
    if not match:
        raise SystemExit("Expected exactly one running disposable DB container")
    container = match.group(1)
    # Execute on the inspected container ID, not on a name that could be
    # rebound between inspection and the read. No writes or managed endpoints.
    cluster = read(["docker", "exec", "-e", "PGOPTIONS=-cdefault_transaction_read_only=on", container,
                    "psql", "-XqAtw", "-h", "/var/run/postgresql", "-U", "postgres", "-d", "postgres",
                    "-v", "ON_ERROR_STOP=1", "-c", "SELECT system_identifier::text FROM pg_control_system()"])
    if not re.fullmatch(r"[1-9][0-9]{0,19}", cluster) or int(cluster) >= 2**64:
        raise SystemExit("Invalid disposable database system identifier")
    if read(["docker", "inspect", "--type=container", "--format", "{{.Id}} {{.State.Running}}",
             "supabase_db_stack"]) != raw:
        raise SystemExit("Disposable DB container changed during identity read")
    def fingerprint(domain, value):
        return hashlib.sha256((domain + ":" + value).encode("ascii")).hexdigest()
    print(json.dumps({"schema": 1, "candidate": sha, "tree": tree, "artifact": artifact,
                      "run_id": run, "attempt": int(attempt),
                      "container_digest": fingerprint("m1-db-container/v1", container),
                      "cluster_digest": fingerprint("m1-pg-system/v1", cluster)}, sort_keys=True))


def seed_sla(config_path, backend):
    config = check_local(config_path)
    sys.path.insert(0, str(Path(backend).resolve()))
    from supabase import create_client
    from app.marketplace.seed_catalog import list_catalog_assets
    from app.marketplace.seed_service import fetch_publisher_id, upsert_catalog_asset

    slug = "msp3-play-sla-rescue"
    assets = [asset for asset in list_catalog_assets() if asset.slug == slug and asset.asset_type == "play"]
    if len(assets) != 1:
        raise SystemExit("Expected exactly one product SLA Rescue catalog Play")
    client = create_client(config["API_URL"], config["SERVICE_ROLE_KEY"])
    upsert_catalog_asset(client, fetch_publisher_id(client, slug="gravitre"), assets[0])
    print("Disposable SLA Rescue catalog Play ready")


def load(path, fallback):
    try:
        return json.loads(path.read_text())
    except (ValueError, FileNotFoundError):
        return fallback


def summary(root, scenario, sha, tree, code, denied, private_log=None, migration_tree=None, inventory_sha256=None):
    evidence = load(Path(root) / "readback.json", {})
    trace = load(Path(root) / "journey.json", [])
    verdict = next((x["checkpoint_9b_sla_verdict"] for x in reversed(trace)
                    if isinstance(x, dict) and "checkpoint_9b_sla_verdict" in x), {})
    recovery = evidence.get("recovery") or {}
    nexus = evidence.get("nexus") or {}
    # The driver may log a failed optional probe and then stop at a later
    # checkpoint. Use its explicit terminal marker, never the last red probe.
    terminal = ""
    if private_log:
        for line in Path(private_log).read_text(errors="replace").splitlines():
            if line.startswith(("FIRST_BREAK: ", "UNCERTAIN: ")):
                terminal = line.split(": ", 1)[1]
    checkpoint = re.match(r"[0-9]{1,2}[a-z]?[0-9]?\b", terminal)
    terminal_status = re.search(r" -> ([1-5][0-9][0-9])$", terminal)
    completed = [x for x in trace if isinstance(x, dict) and x.get("expected") is True]
    last_success = re.match(r"[0-9]{1,2}[a-z]?[0-9]?\b",
                            str(completed[-1].get("step") or "")) if completed else None
    terminal_class = next((label for phrase, label in TERMINAL_CLASSES.items() if phrase in terminal), None)
    candidate_gates = verdict.get("assertions", {})
    gates = {k: v.get("pass") is True for k, v in candidate_gates.items()
             if isinstance(v, dict) and re.fullmatch(r"A[0-9]_[a-z0-9_]+", k)}
    dispatch_steps = [row for entry in trace if isinstance(entry, dict)
                      for row in entry.get("steps_8", []) if isinstance(row, list)]
    failure_codes = [c for c in FAILURE_CODES if any(c in row for row in dispatch_steps)]
    required = {"A0_frozen_sla_scope", "A1_one_run_separately_approved", "A2_one_confirmed_effect", "A3_one_durable_receipt",
                "A4_actioned_bound_to_receipt_action", "A4_frozen_sla_no_nexus", "A5_independent_measurement_bound",
                "A6_no_duplicate_credit", "A7_no_unbound_credit", "A8_replay_identical",
                "A8_recovery_scenario", "A8_replay_evidence", "A9_measurement_source_matches_write"}
    if scenario == "restart_reinstall":
        required |= {"A8_restart_evidence", "A8_install_retry_evidence", "A8_reinstall_evidence"}
    pins_exact = (all(isinstance(v, str) and SHA.fullmatch(v) for v in (sha, tree, migration_tree))
                  and isinstance(inventory_sha256, str) and re.fullmatch(r"[0-9a-f]{64}", inventory_sha256))
    passed = (bool(pins_exact) and scenario in {"clean", "restart_reinstall"}
              and code == "0" and denied == "0" and recovery.get("scenario") == scenario
              and verdict.get("assertions_pass") is True and all(gates.get(k) is True for k in required)
              and all(gates.values()) and (verdict.get("diagnostic_substitutes") or {}).get("parts") == []
              and all(type(nexus.get(k)) is int and nexus[k] == 0 for k in ("model_calls", "attestations"))
              and evidence.get("selftest_switches") == [])
    receipt_summary = re.fullmatch(r"8b receipt status=(in_progress|uncertain|completed|failed) committed=(True|False)", terminal)
    print(json.dumps({"receipt_status": receipt_summary.group(1) if receipt_summary else None,
                      "receipt_committed": receipt_summary.group(2) == "True" if receipt_summary else None,
                      "candidate": sha, "tree": tree, "migration_tree": migration_tree,
                      "migration_inventory_sha256": inventory_sha256, "scenario": scenario, "scenario_pass": passed,
                      "m1_certified": False,
                      "exit_code": int(code), "denied_egress_attempts": int(denied),
                      "checkpoint": checkpoint.group() if checkpoint else None,
                      "http_status": int(terminal_status.group(1)) if terminal_status else None,
                      "last_success_checkpoint": last_success.group() if last_success else None,
                      "terminal_class": terminal_class,
                      "failure_codes": failure_codes, "gates": gates}, indent=2))


if __name__ == "__main__":
    {"pin": pin, "check-local": check_local, "stack-identity": stack_identity, "seed-sla": seed_sla, "summary": summary}[sys.argv[1]](*sys.argv[2:])

