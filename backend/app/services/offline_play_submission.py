"""Internal synthetic-only Play reservation; no API or provider entry point."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import HTTPException

from app.core.durable_insert import insert_once
from app.services.core_partial_play_outcome import _exact_environment_id
from app.services.workflow_approval_scope import definition_digest_matches, scope_from_run_parameters

FENCE_KEY = "_offline_play_reservation"
READY_KEY = "_offline_play_approval_ready"
AUTHORITY = "canonical_workflow_runtime"
IDENTITY = ("org_id", "created_by", "installation_id", "play_key", "play_version", "operating_mode", "metadata")


def blocked() -> HTTPException:
    return HTTPException(409, "Play submission could not be reconciled. It was not retried.")


def require_offline(settings: Any, environment_name: str) -> None:
    if (getattr(settings, "app_env", None) != "test" or environment_name != "synthetic"
            or getattr(settings, "disable_connectors", None) is not True
            or getattr(settings, "domain_adaptive_learning_enabled", None) is not False
            or getattr(settings, "nexus_durable_core_handoff_enabled", None) is not False):
        raise blocked()


@dataclass(frozen=True, slots=True)
class OfflinePlaySubmission:
    play_run_id: UUID
    environment_id: UUID
    conversation_id: UUID
    workflow_id: UUID
    org_id: str
    actor_id: str
    role: str

    def marker(self) -> dict[str, str]:
        return {
            "play_run_id": str(self.play_run_id), "environment_id": str(self.environment_id),
            "conversation_id": str(self.conversation_id), "workflow_id": str(self.workflow_id),
            "actor_id": self.actor_id, "org_id": self.org_id, "role": self.role,
        }

    def check_scope(self, client: Any, *, settings: Any, environment_name: str,
                    org_id: str, actor_id: str, workflow_id: str) -> None:
        require_offline(settings, environment_name)
        if (not self.actor_id or not self.org_id or not self.role
                or (org_id, actor_id, workflow_id) != (self.org_id, self.actor_id, str(self.workflow_id))
                or not _exact_environment_id(client, org_id=org_id, name=environment_name,
                                             pinned_id=str(self.environment_id))):
            raise blocked()


class WorkflowCreationPermit:
    """Only the freshly acknowledged reservation gets one creation attempt."""

    def __init__(self, submission: OfflinePlaySubmission):
        self._submission: OfflinePlaySubmission | None = submission

    def consume(self) -> OfflinePlaySubmission:
        submission, self._submission = self._submission, None
        if submission is None:
            raise blocked()
        return submission


def reserve(client: Any, row: dict[str, Any],
            submission: OfflinePlaySubmission) -> WorkflowCreationPermit | None:
    """A duplicate can reconcile, never re-enter creation."""
    try:
        acknowledged, created = insert_once(client, "play_runs", row, identity=IDENTITY)
    except Exception as exc:
        raise blocked() from exc
    if not acknowledged:
        raise blocked()
    return WorkflowCreationPermit(submission) if created else None


def recover_pending(client: Any, submission: OfflinePlaySubmission,
                    *, play_key: str, environment_name: str) -> str:
    if not _exact_environment_id(client, org_id=submission.org_id, name=environment_name,
                                 pinned_id=str(submission.environment_id)):
        raise blocked()
    rows = (client.table("workflow_runs").select(
        "id,status,approval_status,required_approvals,parameters,definition_snapshot"
    ).eq("org_id", submission.org_id).eq("triggered_by", submission.actor_id)
        .eq("workflow_id", str(submission.workflow_id)).eq("environment", environment_name)
        .eq("environment_id", str(submission.environment_id)).eq("run_type", "execute")
        .eq("parameters->play->>run_id", str(submission.play_run_id)).limit(2).execute().data)
    if not isinstance(rows, list) or len(rows) != 1:
        raise blocked()
    (row,) = rows
    params = row.get("parameters")
    scope = scope_from_run_parameters(params)
    play = params.get("play") if isinstance(params, dict) else None
    if (row.get("status") != "pending_approval" or row.get("approval_status") != "pending_approval"
            or type(row.get("required_approvals")) is not int or row["required_approvals"] < 1
            or not isinstance(play, dict) or play.get("key") != play_key
            or play.get("execution_authority") != AUTHORITY
            or params.get(FENCE_KEY) != submission.marker() or params.get(READY_KEY) is not True
            or not scope or not definition_digest_matches(scope, row.get("definition_snapshot"))):
        raise blocked()
    try:
        return str(UUID(str(row["id"])))
    except (KeyError, ValueError) as exc:
        raise blocked() from exc


def approval_ready(run: dict, settings: Any, client: Any, environment_name: str) -> None:
    params = run.get("parameters")
    if not isinstance(params, dict) or FENCE_KEY not in params:
        return
    require_offline(settings, environment_name)
    marker = params[FENCE_KEY]
    scope = scope_from_run_parameters(params)
    if (params.get(READY_KEY) is not True or not isinstance(marker, dict)
            or marker.get("environment_id") != str(run.get("environment_id"))
            or marker.get("org_id") != str(run.get("org_id"))
            or not _exact_environment_id(client, org_id=marker["org_id"], name=environment_name,
                                          pinned_id=marker["environment_id"])
            or not scope or not definition_digest_matches(scope, run.get("definition_snapshot"))):
        raise blocked()
