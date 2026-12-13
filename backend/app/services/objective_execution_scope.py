"""Read active Goal environment scope without changing the record."""

from dataclasses import dataclass
import hashlib
import json
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from postgrest.exceptions import APIError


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
        """One execution slot per revision step, whoever starts it (a person or continuation)."""
        return str(uuid5(NAMESPACE_URL, "gravitre:objective-play:v2:" + _digest((
            self.org_id, self.environment_id, self.objective_id, self.revision, self.index,
        ))))

    @property
    def implicit(self) -> bool:
        return self.key_digest == _digest(("implicit", self.revision))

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
    columns = "id,org_id,play_key,created_by,status,workflow_run_ids,metadata"
    run_id = claim.run_id
    rows = _rows(client.table("play_runs").select(columns).eq("id", run_id).eq("org_id", claim.org_id).limit(2))
    if not rows:
        # A run started before the per-revision id (v1 ids included the actor) is
        # found by its revision marker, whoever started it, and replayed.
        rows = _rows(client.table("play_runs").select(columns).eq("org_id", claim.org_id)
                     .eq("metadata->>objective_id", claim.objective_id)
                     .eq("metadata->objective_execution->>environment_id", claim.environment_id)
                     .eq("metadata->objective_execution->>revision", claim.revision)
                     .eq("metadata->objective_execution->>index", str(claim.index)).limit(2))
        if not rows:
            return None
        run_id = str(rows[0].get("id") or "")
    row = rows[0]
    meta = _dict(row.get("metadata"))
    marker = _dict(meta.get("objective_execution"))
    if (
        len(rows) != 1 or row.get("id") != run_id or row.get("org_id") != claim.org_id
        # The revision slot is shared: an implicit request by another member
        # replays its status. An explicit key belongs to the member who sent it.
        or (row.get("created_by") != claim.actor_id and not claim.implicit)
        or row.get("play_key") != play_key
        or meta.get("objective_id") != claim.objective_id
        or not marker.get("key_digest")
        # An implicit request can inspect the canonical revision slot. A
        # different explicit key must not be presented as a recorded alias.
        or (not claim.implicit and marker.get("key_digest") != claim.key_digest)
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
