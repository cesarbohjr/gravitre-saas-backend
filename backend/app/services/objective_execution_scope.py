"""Read canonical objective-to-Play-to-run lineage without promoting legacy rows."""
from dataclasses import dataclass
import hashlib
import json
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from postgrest.exceptions import APIError

from app.services.core_durable_outcome import read_core_durable_outcome

_LIMIT = 50


def _id(value: Any) -> str | None:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError):
        return None


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _rows(query: Any) -> list[dict]:
    rows = query.execute().data
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def active_environment_id(client: Any, org_id: str, environment_name: str) -> str | None:
    rows = _rows(client.table("environments").select("id").eq("org_id", org_id)
                 .eq("name", environment_name).eq("is_active", True).limit(2))
    return _id(rows[0].get("id")) if len(rows) == 1 else None


def objective_environment_id(
    client: Any, org_id: str, environment_name: str, goal: dict[str, Any],
) -> str | None:
    """Require the current workspace to match both durable objective and plan."""
    bound = _dict(_dict(goal.get("success_metrics")).get("contract")).get("environmentId")
    planned = _dict(_dict(goal.get("plan")).get("estimated_impact")).get("environmentId")
    if not bound or bound != planned:
        return None
    return bound if active_environment_id(client, org_id, environment_name) == bound else None


def objective_linked_records(
    client: Any, *, org_id: str, objective_id: str, environment_name: str,
) -> dict[str, Any]:
    """Only return identifiers, approvals, and proof for mutually linked scoped rows."""
    empty: dict[str, Any] = {"status": "unavailable", "runs": [], "truncated": False}
    environment_id = active_environment_id(client, org_id, environment_name)
    if not environment_id or not _id(objective_id):
        return empty
    rows = _rows(
        client.table("workflow_runs")
        .select("id,org_id,environment,environment_id,status,approval_status,required_approvals,parameters")
        .eq("org_id", org_id).eq("environment", environment_name).eq("environment_id", environment_id)
        .eq("run_type", "execute").eq("parameters->play->>objective_id", objective_id)
        .order("created_at", desc=True).order("id", desc=True).limit(_LIMIT + 1)
    )
    play_ids = sorted({pid for row in rows[:_LIMIT]
                       if (pid := _id(_dict(_dict(row.get("parameters")).get("play")).get("run_id")))})
    if not play_ids:
        return empty
    plays = {
        row["id"]: row
        for row in _rows(client.table("play_runs").select("id,org_id,workflow_run_ids,metadata")
                         .eq("org_id", org_id).in_("id", play_ids).limit(_LIMIT))
        if row.get("org_id") == org_id and _id(row.get("id")) in play_ids
    }
    result = []
    for row in rows[:_LIMIT]:
        run_id = _id(row.get("id"))
        link = _dict(_dict(row.get("parameters")).get("play"))
        play_id = _id(link.get("run_id"))
        play = plays.get(play_id, {})
        recorded_ids = play.get("workflow_run_ids")
        play_meta = _dict(play.get("metadata"))
        if (
            not run_id or row.get("org_id") != org_id or row.get("environment") != environment_name
            or _id(row.get("environment_id")) != environment_id
            or link.get("objective_id") != objective_id
            or not isinstance(recorded_ids, list) or run_id not in recorded_ids
            or play_meta.get("execution_authority") != "canonical_workflow_runtime"
            or play_meta.get("objective_id") != objective_id
        ):
            continue
        seen_approvals = _rows(
            client.table("run_approvals").select("id,run_id,org_id,status")
            .eq("org_id", org_id).eq("run_id", run_id).order("id").limit(_LIMIT + 1)
        )
        approvals = [
            {"approvalId": approval_id, "status": entry.get("status")}
            for entry in seen_approvals[:_LIMIT]
            if entry.get("run_id") == run_id and entry.get("org_id") == org_id
            and (approval_id := _id(entry.get("id")))
            and entry.get("status") in {"approved", "rejected", "pending"}
        ]
        proof = read_core_durable_outcome(
            client, org_id=org_id, environment_name=environment_name, run_id=run_id, run=row,
        )
        result.append({
            "runId": run_id, "playRunId": play_id, "status": row.get("status"),
            "approvalStatus": row.get("approval_status"), "approvals": approvals,
            "approvalsTruncated": len(seen_approvals) > _LIMIT,
            "verifiedOutcomes": proof["effects"] if proof is not None else None,
        })
    # Check again after the independent evidence read so replacement cannot
    # silently relabel a response for the old workspace as the new one.
    if not result or active_environment_id(client, org_id, environment_name) != environment_id:
        return empty
    return {"status": "available", "runs": result, "truncated": len(rows) > _LIMIT}


def objective_verified_attribution(client: Any, *, org_id: str, links: dict[str, Any]) -> dict[str, Any]:
    """Project numeric contributions only for receipt-attested runs and outcomes."""
    from math import isfinite

    empty = {"attributedToObjective": {}, "actionsAwaitingVerification": 0,
             "attributionStatus": "unavailable"}
    if links.get("status") != "available":
        return empty
    runs = links.get("runs") or []
    awaiting: set[str] = set()
    accepted: dict[str, str] = {}
    proof_ids: set[str] = set()
    ambiguous: set[str] = set()
    incomplete = bool(links.get("truncated")) or not runs
    for run in runs:
        run_id = _id(run.get("runId"))
        if not run_id:
            incomplete = True
            continue
        if run.get("status") == "verifying":
            awaiting.add(run_id)
        proof = run.get("verifiedOutcomes")
        if not isinstance(proof, list) or not proof:
            incomplete = True
            continue
        for outcome in proof:
            outcome_id = _id(outcome.get("outcomeId"))
            result = outcome.get("result")
            if not outcome_id or result not in {"success", "failure"}:
                incomplete = True
                continue
            proof_ids.add(outcome_id)
            if result == "success":
                if outcome_id in accepted and accepted[outcome_id] != run_id:
                    ambiguous.add(outcome_id)
                accepted[outcome_id] = run_id
    for outcome_id in ambiguous:
        accepted.pop(outcome_id, None)
    incomplete |= bool(ambiguous)
    totals: dict[str, float] = {}
    matched: set[str] = set()
    ids = sorted(accepted)
    try:
        for index in range(0, len(ids), _LIMIT):
            batch = ids[index:index + _LIMIT]
            rows = _rows(client.table("intelligence_outcome_events")
                         .select("id,org_id,workflow_run_id,metric_key:metadata->>metric_key,delta:metadata->delta_value")
                         .eq("org_id", org_id).eq("core_measurement_attested", True)
                         .in_("id", batch).limit(_LIMIT))
            for row in rows:
                outcome_id = _id(row.get("id"))
                if (outcome_id not in batch or outcome_id in matched or row.get("org_id") != org_id
                        or _id(row.get("workflow_run_id")) != accepted.get(outcome_id)):
                    continue
                value = row.get("delta")
                metric = row.get("metric_key")
                if not isinstance(value, (int, float)) or isinstance(value, bool) or not isinstance(metric, str) or not metric:
                    continue
                amount = float(value)
                total = totals.get(metric, 0.0) + amount
                if not isfinite(total):
                    continue
                matched.add(outcome_id)
                totals[metric] = total
    except Exception:
        # A failed event fetch is not a measured zero or a partial sum.
        return {**empty, "actionsAwaitingVerification": len(awaiting)}
    incomplete |= len(matched) != len(accepted)
    status = "unavailable" if not proof_ids else "partial" if incomplete else "available"
    return {"attributedToObjective": totals, "actionsAwaitingVerification": len(awaiting),
            "attributionStatus": status}


class ObjectiveClaimConflict(ValueError):
    """An existing or unavailable claim cannot grant dispatch permission."""


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class ObjectivePlayClaim:
    org_id: str
    environment_id: str
    actor_id: str
    objective_id: str
    revision: str
    key_digest: str
    request_digest: str
    index: int

    @property
    def run_id(self) -> str:
        return str(uuid5(NAMESPACE_URL, "gravitre:objective-play:v1:" + _digest((
            self.org_id, self.environment_id, self.actor_id, self.objective_id,
            self.revision, self.index,
        ))))

    def marker(self) -> dict[str, Any]:
        return {"version": 1, "environment_id": self.environment_id, "revision": self.revision,
                "request_digest": self.request_digest, "index": self.index, "key_digest": self.key_digest}


def objective_claims(
    *, org_id: str, environment_id: str, actor_id: str, objective_id: str,
    plan: dict, requests: list[dict], key: str | None,
) -> list[ObjectivePlayClaim]:
    revision = _id(plan.get("id"))
    if revision is None or not all(_id(v) for v in (org_id, environment_id, actor_id, objective_id)):
        raise ObjectiveClaimConflict("Objective execution scope is unavailable")
    if key is not None and (not 1 <= len(key) <= 128 or any(not 33 <= ord(ch) <= 126 for ch in key)):
        raise ObjectiveClaimConflict("Invalid Idempotency-Key")
    digest = _digest((revision, plan.get("proposed_steps"), requests))
    key_digest = _digest(("explicit", key)) if key else _digest(("implicit", revision))
    return [ObjectivePlayClaim(org_id, environment_id, actor_id, objective_id, revision, key_digest, digest, i)
            for i in range(len(requests))]


def existing_objective_claim(client: Any, claim: ObjectivePlayClaim, *, play_key: str) -> dict | None:
    rows = _rows(client.table("play_runs").select("id,org_id,play_key,created_by,status,workflow_run_ids,metadata")
                 .eq("id", claim.run_id).eq("org_id", claim.org_id).limit(2))
    if not rows:
        return None
    row = rows[0]
    meta = _dict(row.get("metadata"))
    marker = _dict(meta.get("objective_execution"))
    if (
        len(rows) != 1 or row.get("id") != claim.run_id or row.get("org_id") != claim.org_id
        or row.get("created_by") != claim.actor_id or row.get("play_key") != play_key
        or meta.get("objective_id") != claim.objective_id
        or not marker.get("key_digest")
        # An implicit request can inspect the canonical revision slot. A
        # different explicit key must not be presented as a recorded alias.
        or (claim.key_digest != _digest(("implicit", claim.revision))
            and marker.get("key_digest") != claim.key_digest)
        or {k: v for k, v in marker.items() if k != "key_digest"}
           != {k: v for k, v in claim.marker().items() if k != "key_digest"}
    ):
        raise ObjectiveClaimConflict("Idempotency key does not match the saved objective execution")
    return row


def reserve_objective_play(client: Any, row: dict, claim: ObjectivePlayClaim) -> dict | None:
    """A confirmed insert owns this dispatch. A duplicate may only read status."""
    try:
        written = _rows(client.table("play_runs").insert(row))
    except APIError as exc:
        if exc.code != "23505":
            raise
        replay = existing_objective_claim(client, claim, play_key=row["play_key"])
        if replay is None:
            raise ObjectiveClaimConflict("Objective start key or execution slot is already owned") from exc
        return replay
    if len(written) != 1 or written[0].get("id") != claim.run_id:
        raise ObjectiveClaimConflict("Objective execution claim acknowledgement was unavailable")
    return None
