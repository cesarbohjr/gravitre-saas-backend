"""Read-only, bounded diagnostics for the disposable settlement refusal."""
from hashlib import sha256
from uuid import UUID

TERMINAL = {"completed", "failed", "cancelled", "partial_success", "verification_inconclusive"}
STATUSES = TERMINAL | {"running", "pending_approval", "awaiting_approval", "paused", "flagged_for_review", "queued", "pending"}
APPROVALS = {"approved", "rejected", "pending_approval", "pending", "not_required"}
TYPES = {"execute", "dry_run"}
WAITS = {"missing_or_ambiguous_run", "sql_competing_run"}
LIMIT = 101


def obj(value):
    return value if isinstance(value, dict) else {}


def digest(value):
    """Only UUID identities are eligible; never hash/export arbitrary payloads."""
    try:
        return sha256(str(UUID(str(value))).encode()).hexdigest()
    except (ValueError, TypeError, AttributeError):
        return None


def index(value):
    return value if type(value) is int and 0 <= value < 1000 else None


def observed_token(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def observe_settlement_runs(client, *, org, objective, environment, origin, revision, reason):
    """Mirror the existing SQL scope predicate. Do not change any run or claim.

    UUID digests identify the same rows across observations without exposing
    actual IDs. Claim and workflow identity distinguish sibling Plays, multiple
    workflow bindings, duplicate dispatch and stale/unclaimed execution.
    """
    runs = (client.table("workflow_runs").select(
        "id,workflow_id,status,approval_status,run_type,triggered_by,environment_id,parameters")
        .eq("org_id", org).eq("environment_id", environment)
        .eq("parameters->play->>objective_id", objective).limit(LIMIT).execute().data or [])
    plays = (client.table("play_runs").select("id,play_key,status,created_by,workflow_run_ids,metadata")
        .eq("org_id", org).eq("metadata->>objective_id", objective).limit(LIMIT).execute().data or [])
    by_id = {p.get("id"): p for p in plays}
    source = next((r for r in runs if r.get("id") == origin), {})
    source_play = obj(obj(source.get("parameters")).get("play"))
    items = []
    for row in runs[:LIMIT-1]:
        params = obj(row.get("parameters")); bind = obj(params.get("play"))
        claim = by_id.get(bind.get("run_id"), {})
        metadata = obj(claim.get("metadata")); marker = obj(metadata.get("objective_execution"))
        status = row.get("status")
        items.append({
            "run": digest(row.get("id")), "workflow": digest(row.get("workflow_id")),
            "play_run": digest(bind.get("run_id")), "claim_revision": digest(marker.get("revision")),
            "status": observed_token(status, STATUSES), "approval": observed_token(row.get("approval_status"), APPROVALS),
            "run_type": observed_token(row.get("run_type"), TYPES), "claim_index": index(marker.get("index")),
            "origin": row.get("id") == origin,
            "sql_competitor": row.get("id") != origin and status is not None and status not in TERMINAL,
            "same_workflow": bool(source.get("workflow_id") and source.get("workflow_id") == row.get("workflow_id")),
            "same_play": bool(source_play.get("run_id") and source_play.get("run_id") == bind.get("run_id")),
            "same_actor": bool(source.get("triggered_by") and source.get("triggered_by") == row.get("triggered_by")),
            "claim_present": bool(claim),
            "claim_frozen_revision": bool(revision and marker.get("revision") == revision),
            "claim_workspace": bool(environment and marker.get("environment_id") == environment),
            "claim_actor": bool(claim and claim.get("created_by") == row.get("triggered_by")),
            "claim_play_key": bool(claim and claim.get("play_key") == bind.get("key")),
            "claim_canonical": metadata.get("execution_authority") == "canonical_workflow_runtime",
            "claim_links_run": bool(row.get("id") and row["id"] in (claim.get("workflow_run_ids") or [])),
            "parameter_workspace": params.get("_core_objective_environment") == environment,
        })
    return {"reason": reason, "complete": len(runs) < LIMIT and len(plays) < LIMIT and bool(source),
            "runs": sorted(items, key=lambda r: r["run"] or "")}


def reduce_settlement_snapshots(values):
    """Rebuild an allowlisted artifact even if a driver emitted extra data."""
    import re
    if not isinstance(values, list):
        return []
    out = []
    for v in values[:8]:
        if not isinstance(v, dict) or observed_token(v.get("reason"), WAITS) is None:
            continue
        safe = {"reason": v["reason"], "complete": v.get("complete") is True, "runs": []}
        rows = v.get("runs")
        for r in rows[:LIMIT-1] if isinstance(rows, list) else []:
            if not isinstance(r, dict):
                continue
            item = {k: r[k] if isinstance(r.get(k), str) and re.fullmatch(r"[a-f0-9]{64}", r[k]) else None
                    for k in ("run", "workflow", "play_run", "claim_revision")}
            item.update(status=observed_token(r.get("status"), STATUSES),
                        approval=observed_token(r.get("approval"), APPROVALS),
                        run_type=observed_token(r.get("run_type"), TYPES), claim_index=index(r.get("claim_index")))
            item.update({k: r.get(k) for k in ("origin", "sql_competitor", "same_workflow", "same_play", "same_actor",
                        "claim_present", "claim_frozen_revision", "claim_workspace", "claim_actor", "claim_play_key",
                        "claim_canonical", "claim_links_run", "parameter_workspace") if type(r.get(k)) is bool})
            safe["runs"].append(item)
        out.append(safe)
    return out


SWEEP_CODES = {
    "claim_lease_active", "no_committed_write_receipt_for_step", "no_recovery_context",
    "several_committed_writes", "not_exactly_one_running_step", "sealed_values_not_all_matched",
    "settled_receipt_evidence_incomplete", "settled_continuation_not_queued",
    "approved_source_mismatch", "approved_source_changed", "redacted_recovery_context",
    "record_values_not_comparable", "requested_field_unobserved", "record_field_mismatch_not_authoritative",
    "postcondition_read_refused", "settlement_error", "reconcile_error", "fence_refused", "other",
}


def watch_sweep():
    """Ask the normal sweep for its disposition. Never serialize the log record."""
    import logging

    class Observer(logging.Handler):
        def emit(self, record):
            if record.msg not in ("stale_run_write_not_settled run_id=%s detail=%s",
                                  "stale_run_write_settlement_skipped run_id=%s detail=%s"):
                return
            if isinstance(record.args, tuple) and len(record.args) == 2:
                code = str(record.args[1]).removeprefix("reconciliation_unknown:").split(":")[0]
                print("S2_SWEEP_CODE", code if code in SWEEP_CODES else "other", flush=True)

    logger = logging.getLogger("app.services.stale_run_recovery")
    logger.addHandler(Observer())
    logger.setLevel(logging.INFO)


def failure_sites(lines):
    """Only known source units and bounded line numbers from the private runner log."""
    import re
    units = {
        "s2_unattended": "driver", "s2_child": "worker",
        "safe_order": "source", "m1_unattended_observe": "observer",
        "m1_unattended_safety": "safety", "pending_history": "history",
        "m1_fixture_staging_scope": "workspace", "m1_fixture_review_entry": "review",
        "verified_play_installation": "install", "m1_scheduler_tick": "scheduler",
    }
    frames = []
    for line in lines:
        match = re.fullmatch(r'  File "[^"\n]+/([a-z0-9_]+)\.py", line ([1-9][0-9]{0,3}), in [\w<>]+', line.rstrip())
        if match and match[1] in units:
            frames.append((units[match[1]], int(match[2])))
            frames = frames[-8:]
    return frames


if __name__ == "__main__":
    import json
    import sys
    with open(sys.argv[1], errors="replace") as stream:
        print(json.dumps({"fixture_failure_sites": failure_sites(stream)}))
