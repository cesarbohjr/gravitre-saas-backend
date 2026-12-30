"""Read active Goal environment scope without changing the record."""

from dataclasses import dataclass
import hashlib
import json
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from postgrest.exceptions import APIError

from app.core.asked_once import asked_together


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


_MANY = 50


def _active_environments(client: Any, org_id: str) -> list[dict] | None:
    """The workspace's active environments, so a page asks once for both a name and an id. None: ask for the one."""
    if not asked_together(client):
        return None
    rows = _rows(client.table("environments").select("id,name").eq("org_id", org_id).eq("is_active", True).limit(_MANY))
    return rows if len(rows) < _MANY else None


def active_environment_name(client: Any, org_id: str, environment_id: str) -> str | None:
    listed = _active_environments(client, org_id)
    if listed is None:
        rows = _rows(client.table("environments").select("name").eq("org_id", org_id).eq("id", environment_id)
                     .eq("is_active", True).limit(2))
    else:
        rows = [row for row in listed if row.get("id") == environment_id]
    return rows[0].get("name") if len(rows) == 1 else None


def active_environment_id(client: Any, org_id: str, environment_name: str) -> str | None:
    listed = _active_environments(client, org_id)
    if listed is not None:
        rows = [row for row in listed if row.get("name") == environment_name]
        return _id(rows[0].get("id")) if len(rows) == 1 else None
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
    intervention_slot: str | None = None
    single: bool = False

    @property
    def run_id(self) -> str:
        if self.intervention_slot:
            # A researched intervention is one reserved Play per confirmation,
            # across actors, ordering changes and plan revisions.
            return str(uuid5(NAMESPACE_URL, "gravitre:objective-intervention:v1:" + _digest((
                self.org_id, self.environment_id, self.objective_id, self.intervention_slot,
            ))))
        return str(uuid5(NAMESPACE_URL, "gravitre:objective-play:v1:" + _digest((
            self.org_id, self.environment_id, self.actor_id, self.objective_id,
            self.revision, self.index,
        ))))

    def marker(self) -> dict[str, Any]:
        return {"version": 1, **({"mode": "single"} if self.single else {}), "environment_id": self.environment_id, "revision": self.revision,
                "request_digest": self.request_digest, "index": self.index, "key_digest": self.key_digest,
                **({"intervention_slot": self.intervention_slot} if self.intervention_slot else {})}


def research_intervention_slot(plan: dict, play_key: Any, environment_id: str) -> str | None:
    impact = _dict(plan.get("estimated_impact"))
    if "targetConfirmation" not in impact:
        return None
    receipt = _dict(impact["targetConfirmation"])
    if (not _id(receipt.get("revisionId")) or receipt.get("environmentId") != environment_id
            or receipt.get("executionAuthorized") is not False
            or not isinstance(play_key, str) or not play_key.strip()):
        raise ObjectiveClaimConflict("Research intervention confirmation identity unavailable")
    return _digest(["research_intervention_v1", receipt["revisionId"], play_key])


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
    claims = [ObjectivePlayClaim(org_id, environment_id, actor_id, objective_id, revision, key_digest, digest, i,
                                 research_intervention_slot(plan, request.get("playKey"), environment_id))
              for i, request in enumerate(requests)]
    slots = [claim.intervention_slot for claim in claims if claim.intervention_slot]
    if len(slots) != len(set(slots)):
        raise ObjectiveClaimConflict("Duplicate researched intervention in this plan")
    return claims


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
        raise ObjectiveClaimConflict("This plan was already tried, and a plan starts only once. Choose the ticket again "
                                     "or re-check the plan to make a new one, then start that.")
    if claim.single and len(row.get("workflow_run_ids") or []) != 1:
        raise ObjectiveClaimConflict("The selected start is unresolved. Check your runs before retrying.")
    return row


def revision_step_run(client: Any, claim: ObjectivePlayClaim, *, play_key: str) -> dict | None:
    """A Play run any member already started for this revision's step, else None.

    Unattended continuation asks before it starts a step, so it never runs a revision
    step a person already started. More than one match cannot be told apart: refused.
    """
    rows = _rows(client.table("play_runs").select("id,org_id,play_key,created_by,status,metadata")
                 .eq("org_id", claim.org_id).eq("play_key", play_key)
                 .eq("metadata->>objective_id", claim.objective_id)
                 .eq("metadata->objective_execution->>environment_id", claim.environment_id)
                 .eq("metadata->objective_execution->>revision", claim.revision).limit(2))
    if not rows:
        return None
    if len(rows) != 1 or not rows[0].get("id"):
        raise ObjectiveClaimConflict("Objective revision step has more than one recorded execution")
    return rows[0]


def reserve_objective_play(client: Any, row: dict, claim: ObjectivePlayClaim) -> dict | None:
    """A confirmed insert owns this dispatch. A duplicate may only read status."""
    if claim.single:
        # No fallback to an ordinary insert on an older database. The column and
        # mandatory competing-writer guard are installed in one transaction.
        row = {**row, "selected_goal_revision": claim.revision}
    try:
        written = _rows(client.table("play_runs").insert(row))
    except APIError as exc:
        if ((exc.code == "23514" and exc.message == "Goal selection conflict")
                or (claim.single and exc.code in {"PGRST204", "42703"})):
            raise ObjectiveClaimConflict("This revision cannot start that Play. Refresh the plan and check runs.") from exc
        if exc.code != "23505":
            raise
        replay = existing_objective_claim(client, claim, play_key=row["play_key"])
        if replay is None:
            raise ObjectiveClaimConflict("Objective start key or execution slot is already owned") from exc
        return replay
    if len(written) != 1 or written[0].get("id") != claim.run_id:
        raise ObjectiveClaimConflict("Objective execution claim acknowledgement was unavailable")
    return None
