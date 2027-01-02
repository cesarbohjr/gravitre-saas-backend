"""Canonical Execution Outcome Record (Module A / STA-329).

Single write authority for every terminal execution state. Surfaces (Runs,
Notifications, Audit, Failure Alerts, learning) are READ MODELS off this
fanout — they must not write their own outcome state independently.

Pattern mirrors catalog_write_authority: one module, every surface calls in.

Schema decision (finishes STA-271 residual):
  - Customer-facing canonical run identity: contract ``runs`` (STA-272).
  - Terminal writes go only through ``repository.update_run``, which updates
    ``workflow_runs`` then mirrors into ``runs`` / ``run_steps``.
  - No surface may insert/update either table for terminal outcomes outside
    this module. Dual-write is contained inside the repository façade only;
    invert primary write to ``runs`` is a follow-on cutover, not a second
    outcome writer.

Audit decision (finishes STA-274 residual for this path):
  - Keep both tables (see docs/delivery/module-a-audit-store-decision.md).
  - Sole writer: ``write_audit_event`` (dual-writes audit_logs + audit_events).
  - Customer-facing canonical read store remains ``audit_logs``.
  - ``audit_events`` remains metrics / tool-invoke stream.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from app.core.durable_insert import insert_once, outcome_delivery_id
from app.core.logging import get_logger
from app.core.safe_dict import safe_normalize_stored_dict
from app.workflows.constants import (
    RUN_STATUS_CANCELLED,
    RUN_STATUS_COMPLETED,
    RUN_STATUS_FAILED,
    RUN_STATUS_FLAGGED_FOR_REVIEW,
    RUN_STATUS_PARTIAL_SUCCESS,
    RUN_STATUS_VERIFICATION_INCONCLUSIVE,
)

logger = get_logger(__name__)

# Versioned training substrate — bump + changelog when wire shape changes.
# See docs/delivery/module-a-outcome-schema-changelog.md
OUTCOME_SCHEMA_VERSION = "1.0.0"

TerminalStatus = Literal[
    "completed", "failed", "cancelled", "partial_success", "flagged_for_review",
    "verification_inconclusive",
]
OutcomeSource = Literal[
    "chat_orch",
    "assistant_chat",
    "canvas",
    "api",
    "worker",
    "assignment",
    "browser_extension",
]

TERMINAL_STATUSES = frozenset(
    {
        RUN_STATUS_COMPLETED,
        RUN_STATUS_FAILED,
        RUN_STATUS_CANCELLED,
        RUN_STATUS_PARTIAL_SUCCESS,
        RUN_STATUS_FLAGGED_FOR_REVIEW,
        RUN_STATUS_VERIFICATION_INCONCLUSIVE,
    }
)


@dataclass(frozen=True)
class VerifiedOutputRef:
    """Verified-output convention: real summary and/or result_url — never a bare success flag."""

    summary: str | None = None
    result_url: str | None = None
    external_url: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    integration: str | None = None

    def as_entity_ref(self, *, run_id: str | None) -> dict[str, Any]:
        """Build notification/activity entity_ref.

        ``notifications.entity_id`` is uuid — prefer ``run_id`` when the verified
        vendor id is not a UUID (HubSpot list_id, Apollo ints, etc.).
        """
        import uuid as _uuid

        def _is_uuid(value: Any) -> bool:
            text = str(value or "").strip()
            if not text:
                return False
            try:
                _uuid.UUID(text)
                return True
            except (TypeError, ValueError):
                return False

        ref: dict[str, Any] = {}
        if self.entity_type:
            ref["entity_type"] = self.entity_type
        elif run_id:
            ref["entity_type"] = "workflow_run"

        vendor_id = str(self.entity_id).strip() if self.entity_id else ""
        if vendor_id and _is_uuid(vendor_id):
            ref["entity_id"] = vendor_id
        elif run_id:
            ref["entity_id"] = str(run_id)
            if vendor_id:
                ref["external_entity_id"] = vendor_id
        elif vendor_id:
            ref["external_entity_id"] = vendor_id

        if self.result_url:
            ref["result_url"] = self.result_url
        elif run_id:
            ref["result_url"] = f"/runs/{run_id}"
        if self.external_url:
            ref["external_url"] = self.external_url
        if self.integration:
            ref["integration"] = self.integration
        return ref


@dataclass
class ExecutionOutcomeEvent:
    """One outcome event shape — minimum fields for Module A."""

    org_id: str
    status: TerminalStatus
    source: OutcomeSource
    actor_id: str | None = None
    run_id: str | None = None
    workflow_id: str | None = None
    error_summary: str | None = None
    timestamp: str | None = None
    verified_output: VerifiedOutputRef | None = None
    notification_title: str | None = None
    notification_body: str | None = None
    email_context: dict[str, Any] | None = None
    channel_hints: dict[str, bool] = field(
        default_factory=lambda: {"bell": True, "email": False}
    )
    approval_status: str | None = None
    persist_run: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class FinalizeExecutionOutcomeResult:
    status: str
    run_id: str | None
    audit_action: str | None
    notification_event: str | None
    learning_event: str | None
    timestamp: str
    fanout: dict[str, bool]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_status(status: str) -> TerminalStatus:
    normalized = str(status or "").strip().lower()
    if normalized == RUN_STATUS_PARTIAL_SUCCESS:
        return "partial_success"
    if normalized == RUN_STATUS_FLAGGED_FOR_REVIEW:
        return "flagged_for_review"
    if normalized == RUN_STATUS_VERIFICATION_INCONCLUSIVE:
        return "verification_inconclusive"
    if normalized == RUN_STATUS_CANCELLED:
        return "cancelled"
    if normalized == RUN_STATUS_FAILED:
        return "failed"
    if normalized == RUN_STATUS_COMPLETED:
        return "completed"
    raise ValueError(
        f"finalize_execution_outcome requires a terminal status; got {status!r}"
    )


def require_workflow_terminal_outcome(
    client: Any, result: FinalizeExecutionOutcomeResult, *, run_id: str,
) -> str:
    """Expose only the canonical terminal decision to workflow callers.

    Step rollups express intent. The finalizer arbitrates concurrent terminals
    and may decline persistence. A late step can also follow a winning terminal
    transaction, so refresh its projection from locked current source truth.
    """
    status = getattr(result, "status", None)
    receipt = getattr(result, "fanout", None)
    if (not isinstance(status, str) or not is_terminal_run_status(status)
            or getattr(result, "run_id", None) != run_id or not isinstance(receipt, dict)):
        raise RuntimeError("Canonical workflow terminal status was not acknowledged")
    if (receipt.get("persistence_failed") is True
            or (receipt.get("run_persisted") is not True
                and receipt.get("terminal_conflict") is not True)):
        raise RuntimeError("Canonical workflow terminal persistence failed")
    if receipt.get("terminal_conflict") is True:
        from app.workflows.schema_sync import mirror_legacy_run_to_contract
        if not mirror_legacy_run_to_contract(client, run_id):
            raise RuntimeError("Canonical workflow terminal projection refresh failed")
    return status


def is_terminal_run_status(status: str) -> bool:
    return str(status or "").strip().lower() in TERMINAL_STATUSES


def _audit_action_for(status: TerminalStatus) -> str:
    if status == "failed":
        return "workflow.execute.failed"
    if status == "cancelled":
        return "workflow.execute.cancelled"
    if status == "flagged_for_review":
        return "workflow.execute.flagged_for_review"
    if status == "verification_inconclusive":
        return "workflow.execute.verification_inconclusive"
    return "workflow.execute.completed"


def _notification_event_for(status: TerminalStatus) -> str:
    if status == "failed":
        return "run_failed"
    if status == "cancelled":
        return "run_cancelled"
    if status == "flagged_for_review":
        return "run_flagged_for_review"
    if status == "verification_inconclusive":
        return "run_verification_inconclusive"
    return "run_completed"


def _learning_event_for(status: TerminalStatus) -> str:
    if status == "failed":
        return "workflow_failed"
    if status == "cancelled":
        return "workflow_cancelled"
    if status == "flagged_for_review":
        return "workflow_flagged_for_review"
    if status == "verification_inconclusive":
        return "workflow_verification_inconclusive"
    if status == "partial_success":
        # Some of the objective failed: never reinforce it as a clean success.
        return "workflow_partial_success"
    return "workflow_executed"


def _completion_proven(meta: dict[str, Any]) -> bool:
    """Attributable source-of-record proof is attached to this outcome."""
    from app.services.outcome_verification import evidence_is_verified

    if evidence_is_verified(meta.get("verification")):
        return True
    rollup = meta.get("outcome_rollup")
    return bool(
        isinstance(rollup, dict)
        and rollup.get("status") == "completed"
        and int(rollup.get("unverified") or 0) == 0
    )


def _requires_outcome_proof(meta: dict[str, Any]) -> bool:
    """Only consequential outcomes need source proof before they may say completed.

    Answers, reads and Gravitre-internal bookkeeping complete on their own; a
    write (per the ActionSpec catalog) or a caller that declares the outcome
    consequential must carry evidence.
    """
    explicit = meta.get("requires_outcome_verification")
    if explicit is not None:
        return bool(explicit)
    from app.services.outcome_verification import is_write_action

    action = str(meta.get("invoke_action") or meta.get("action_type") or "").strip()
    return bool(action) and is_write_action(action)


def _default_title(status: TerminalStatus, *, source: OutcomeSource) -> str:
    if status == "verification_inconclusive":
        return "Verification inconclusive"
    from app.services.gravitre_voice import format_operator_message

    return format_operator_message(
        "notification_run_title",
        status=status,
        source=source,
    )


def _default_body(event: ExecutionOutcomeEvent, status: TerminalStatus) -> str:
    if status == "verification_inconclusive":
        return (
            event.notification_body
            or event.error_summary
            or "The provider accepted the action, but Gravitre could not independently verify the final source state."
        )
    from app.services.gravitre_voice import format_operator_message

    verified_summary = (
        event.verified_output.summary if event.verified_output else None
    )
    # Prefer explicit body; fall back to caller title detail (never bypass voice).
    body = event.notification_body or (
        event.notification_title if status != "failed" else None
    )
    return format_operator_message(
        "notification_run_body",
        status=status,
        body=body,
        error_summary=event.error_summary,
        verified_summary=verified_summary,
    )


def _audit_summary(event: ExecutionOutcomeEvent, status: TerminalStatus) -> str | None:
    """Voice-shape audit-facing failure summaries via Module D (raw detail preserved in metadata)."""
    raw = (event.error_summary or "").strip()
    if not raw:
        return event.error_summary
    if status != "failed":
        return event.error_summary
    from app.services.gravitre_voice import format_operator_message

    return format_operator_message(
        "audit_failure_summary",
        error_summary=raw,
        source=event.source,
    )


# The error can repeat what was sent or what an app answered, so the log points to where it's kept.
FAILED_SEE_THE_RECORD = "It stopped before it finished. Open it to see why."
_CONTENT_KEYS = frozenset({"action_args", "step_results", "verification", "population_verify", "connector_output_refs", "structured", "result_data", "data"})

_OUTCOME_PROOF_KEYS = (
    "action_args",
    "invoke_action",
    "integration",
    "tool_name",
    "conversation_id",
    "work_object_id",
    "work_object_type",
    "already_existed",
    "outcome_effect",
    "step_results",
    "connector_output_refs",
    "batch_degeneracy",
    "population_verify",
    "verification",
    "outcome_rollup",
    "requires_outcome_verification",
    "verification_status",
    "execution_lifecycle",
    "objective_unstarted_supersession",
)

# What a finished run records about itself, in the same column as its inputs. ``conversation_id``,
# ``action_args`` and the like are left out: a run can also be started with those.
_RECORDED_OUTCOME_KEYS = frozenset({
    "verified_output", "summary", "outcome_source", "outcome_fanout", "outcome_fanout_version",
    "outcome_finalized", "outcome_actor_id", "outcome_actor_required", "terminal_outcome_version",
    "notification_emitted", "work_object_id", "work_object_type", "already_existed", "outcome_effect",
    "step_results", "connector_output_refs", "batch_degeneracy", "population_verify", "verification",
    "outcome_rollup", "requires_outcome_verification", "verification_status", "execution_lifecycle",
})


def without_recorded_outcome(parameters: dict[str, Any]) -> dict[str, Any]:
    """A finished run's parameters as its steps first received them.

    A retried step must not receive the last attempt's result as input: sent along with an approved
    write it no longer matches what was approved, and the write is refused.
    """
    return {key: value for key, value in parameters.items() if key not in _RECORDED_OUTCOME_KEYS}


def overwritten_inputs(config: dict[str, Any], parameters: dict[str, Any], step_outputs: dict[str, Any]) -> list[str]:
    """Run inputs a step names that the run's own outcome has replaced, so their first value is gone."""
    from app.services.tool_service import _resolve_param_source
    from app.workflows.branching import condition_inputs

    kept = without_recorded_outcome(parameters)
    named = [spec for part in ("params", "param_sources") if isinstance(config.get(part), dict) for spec in config[part].values()]
    named += [f"${key}" for name, key in config.items() if str(name).endswith("_input_key") and isinstance(key, str)]
    lost = {spec[1:] for spec in named if isinstance(spec, str) and spec.startswith("$") and spec[1:] in parameters
            and spec[1:] not in kept and _resolve_param_source(spec, kept, step_outputs) is None}
    # A condition without its first value would take a different branch, and make that branch's changes.
    return sorted(lost | (condition_inputs(config, parameters) - kept.keys()))


def _apply_committed_outcome(event: ExecutionOutcomeEvent, result: dict[str, Any], proof_keys: tuple[str, ...]) -> None:
    # Retries deliver the first committed outcome's proof/actor, not a late
    # caller's competing summary or recipient for the same terminal status.
    persisted = result["parameters"]
    if isinstance(persisted.get("verified_output"), dict):
        event.verified_output = VerifiedOutputRef(**{
            key: persisted["verified_output"].get(key) for key in (
                "summary", "result_url", "external_url", "entity_type", "entity_id", "integration")
        })
    elif persisted.get("terminal_outcome_version") == 2:
        event.verified_output = None
    for key in proof_keys:
        if key in persisted:
            event.metadata[key] = persisted[key]
        else:
            event.metadata.pop(key, None)
    if persisted.get("terminal_outcome_version") == 2:
        event.actor_id = persisted.get("outcome_actor_id")
    event.error_summary = result.get("error_message")


def _existing_chat_election(client: Any, event: ExecutionOutcomeEvent, committed: dict[str, Any]) -> bool:
    actor = committed.get("outcome_actor_id")
    if (not actor or actor != event.actor_id or committed.get("verification_owns_terminal") is not True
            or committed.get("conversation_id") != event.metadata.get("conversation_id")
            or committed.get("invoke_action") != event.metadata.get("invoke_action")
            or not _completion_proven(committed)):
        return False
    try:
        rows = (client.table("domain_event_outbox").select("payload")
                .eq("org_id", event.org_id).eq("aggregate_type", "workflow_run")
                .eq("aggregate_id", event.run_id).eq("event_type", "execution.chat_notification_elected")
                .eq("idempotency_key", f"{event.run_id}:completed").limit(1).execute()).data
        return bool(isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict)
                    and rows[0].get("payload") == {"actor_id": actor, "status": "completed"})
    except Exception:
        return False


def _persist_run(client: Any, event: ExecutionOutcomeEvent, status: TerminalStatus, ts: str) -> dict[str, Any] | None:
    if not event.persist_run or not event.run_id:
        return
    from app.workflows.repository import persist_run_outcome

    auditish = _audit_summary(event, status) if status == "failed" else event.error_summary
    # Persist Module A verified output + proof fields onto the run so Runs /
    # BusinessOutcome can show recipient/subject/message id — not only chat state.
    vo = event.verified_output
    patch: dict[str, Any] = {}
    if vo is not None:
        patch = {
            "verified_output": {
                "summary": vo.summary,
                "result_url": vo.result_url or f"/runs/{event.run_id}",
                "external_url": vo.external_url,
                "entity_type": vo.entity_type,
                "entity_id": vo.entity_id,
                "integration": vo.integration,
            },
            "summary": vo.summary,
            "outcome_fanout_version": 1,
        }
    patch["outcome_source"] = event.source
    meta = dict(event.metadata or {})
    proof_keys = _OUTCOME_PROOF_KEYS
    for key in proof_keys:
        if key in meta and meta[key] is not None:
            patch[key] = meta[key]
    # Phase 6 — surface nested honesty payloads from structured onto run params
    # so BusinessOutcome projection can distinguish Phase 3 vs Phase 4 findings.
    structured_meta = meta.get("structured") if isinstance(meta.get("structured"), dict) else {}
    for key in ("batch_degeneracy", "population_verify", "outcome_effect"):
        if key not in patch and isinstance(structured_meta.get(key), (dict, str)):
            patch[key] = structured_meta[key]

    result = persist_run_outcome(
        client, event.run_id, org_id=event.org_id, status=status,
        parameters=patch, completed_at=ts,
        error_message=auditish if status == "failed" else event.error_summary,
        approval_status=event.approval_status,
        completion_proven=_completion_proven(event.metadata), actor_id=event.actor_id,
    )
    if result["accepted"]:
        _apply_committed_outcome(event, result, proof_keys)
    return result


def _write_audit(client: Any, event: ExecutionOutcomeEvent, status: TerminalStatus) -> str | None:
    actor = event.actor_id
    if not actor:
        logger.warning(
            "execution_outcome_audit_skipped source=%s status=%s reason=no_actor",
            event.source,
            status,
        )
        return None

    resource_id = event.run_id
    if resource_id:
        from app.workflows.repository import (
            emit_execute_cancelled,
            emit_execute_completed,
            emit_execute_failed,
        )

        delivery = ({"delivery_id": outcome_delivery_id(event.org_id, resource_id, status, "audit")}
                    if event.persist_run else {})
        if status == "failed":
            acknowledged = emit_execute_failed(client, event.org_id, actor, resource_id, **delivery)
        elif status == "cancelled":
            acknowledged = emit_execute_cancelled(client, event.org_id, actor, resource_id, **delivery)
        else:
            acknowledged = emit_execute_completed(client, event.org_id, actor, resource_id, status, **delivery)
        return _audit_action_for(status) if acknowledged is True else None

    # Assistant/connector paths without a workflow run still need audit integrity.
    from app.workflows.audit import write_audit_event

    vo = event.verified_output
    resource_id = (vo.entity_id if vo else None) or event.metadata.get("conversation_id")
    if not resource_id:
        logger.warning(
            "execution_outcome_audit_skipped source=%s status=%s reason=no_resource",
            event.source,
            status,
        )
        return None
    action = _audit_action_for(status)
    acknowledged = write_audit_event(
        client,
        org_id=event.org_id,
        actor_id=actor,
        action=action,
        resource_type=(vo.entity_type if vo and vo.entity_type else "execution"),
        resource_id=resource_id,
        metadata={
            "source": event.source,
            "status": status,
            **({"error_message": FAILED_SEE_THE_RECORD} if event.error_summary else {}),
            # What was sent and what the app answered stay with the work itself.
            **{key: value for key, value in dict(event.metadata or {}).items() if key not in _CONTENT_KEYS},
        },
    )
    return action if acknowledged is True else None


def _emit_notification(
    client: Any,
    event: ExecutionOutcomeEvent,
    status: TerminalStatus,
) -> str | None:
    actor = event.actor_id
    if not actor:
        logger.warning(
            "execution_outcome_notify_skipped source=%s status=%s reason=no_actor run=%s",
            event.source,
            status,
            event.run_id,
        )
        return None

    from app.services.notification_emitter import emit_notification

    notify_event = _notification_event_for(status)
    verified = event.verified_output or VerifiedOutputRef()
    # Always Module D house titles — caller notification_title must not bypass voice.
    notification_id = emit_notification(
        client,
        org_id=event.org_id,
        user_id=actor,
        event_type=notify_event,
        title=_default_title(status, source=event.source),
        body=_default_body(event, status),
        entity_ref=verified.as_entity_ref(run_id=event.run_id),
        channel_hints=dict(event.channel_hints or {"bell": True, "email": False}),
        email_context=event.email_context,
        happened_at=event.timestamp,
        **({"delivery_id": outcome_delivery_id(event.org_id, event.run_id, status, "notification")}
           if event.persist_run and event.run_id else {}),
    )
    return notify_event if isinstance(notification_id, str) and notification_id.strip() else None


def _resolve_workflow_id(client: Any, event: ExecutionOutcomeEvent) -> str | None:
    if event.workflow_id:
        return str(event.workflow_id)
    if not event.run_id:
        return None
    try:
        row = (
            client.table("workflow_runs")
            .select("workflow_id")
            .eq("id", event.run_id)
            .eq("org_id", event.org_id)
            .limit(1)
            .execute()
        )
        return str((row.data or [{}])[0].get("workflow_id") or "").strip() or None
    except Exception:  # noqa: BLE001
        return None


def _record_learning(client: Any, event: ExecutionOutcomeEvent, status: TerminalStatus, ts: str) -> str | None:
    """Record learning on EVERY terminal state (not success-only). Sync-safe."""
    learning_event = _learning_event_for(status)
    workflow_id = event.workflow_id or ""
    run_id = event.run_id or ""
    payload = {
        "id": (outcome_delivery_id(event.org_id, run_id, status, "learning")
               if event.persist_run and run_id else str(uuid4())),
        "org_id": event.org_id,
        "outcome_event": learning_event,
        "entity_type": "workflow" if (workflow_id or run_id) else "execution",
        "entity_id": workflow_id or run_id or event.source,
        "workflow_id": workflow_id or None,
        "workflow_run_id": run_id or None,
        "metadata": {
            **dict(event.metadata or {}),
            "schema_version": OUTCOME_SCHEMA_VERSION,
            "source": event.source,
            "terminal_status": status,
            "error": event.error_summary,
            "verified_summary": (event.verified_output.summary if event.verified_output else None),
            "result_url": (event.verified_output.result_url if event.verified_output else None),
            "integration": (
                event.verified_output.integration
                if event.verified_output and event.verified_output.integration
                else (event.metadata or {}).get("integration")
            ),
            "cancelled": status == "cancelled",
        },
        "measured_at": ts,
        "measurement_status": "recorded",
        "created_at": ts,
    }

    try:
        if event.persist_run and run_id:
            acknowledged, _ = insert_once(client, "intelligence_outcome_events", payload,
                identity=("org_id", "outcome_event", "workflow_run_id", "workflow_id", "entity_type", "entity_id"))
            if not acknowledged:
                return None
        else:
            response = client.table("intelligence_outcome_events").insert(payload).execute()
            if not isinstance(response.data, list) or not response.data:
                return None
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "execution_outcome_learning_skipped org_id=%s run_id=%s error=%s",
            event.org_id,
            event.run_id,
            exc,
        )
        return None
    return learning_event


def _enqueue_failure_alert_correlation(client: Any, event: ExecutionOutcomeEvent, status: TerminalStatus) -> bool:
    """Failure Alerts remains a distinct product; subscribe to real outcomes here."""
    if status != "failed":
        return False
    try:
        from app.services.workflow_failure_prediction_service import (
            correlate_observed_run_failure,
        )

        integration = (
            event.verified_output.integration
            if event.verified_output and event.verified_output.integration
            else (event.metadata or {}).get("integration")
        )
        return bool(
            correlate_observed_run_failure(
                client,
                org_id=event.org_id,
                workflow_id=event.workflow_id,
                run_id=event.run_id,
                error_summary=event.error_summary,
                source=event.source,
                connector_id=(event.metadata or {}).get("connector_id"),
                action_type=(event.metadata or {}).get("action_type")
                or (event.metadata or {}).get("invoke_action"),
                integration=str(integration).strip() if integration else None,
            )
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "execution_outcome_failure_alert_correlation_skipped run_id=%s error=%s",
            event.run_id,
            exc,
        )
        return False



def _play_writes(event: ExecutionOutcomeEvent) -> list[dict[str, Any]]:
    """Consequential writes this run performed: one agent/tool action or every workflow write step."""
    from app.connectors.sdk.registry import get_public_partner_action
    from app.outcome_packs.registry import recipes_for_action
    from app.services.connector_outcome_effects import is_mutating_action

    meta = dict(event.metadata or {})
    single = str(meta.get("invoke_action") or meta.get("action_type") or meta.get("tool_name") or "").strip()
    if single:
        partner = get_public_partner_action(single)
        if not (bool(partner.requires_approval) if partner is not None
                else bool(is_mutating_action(single) or recipes_for_action(single))):
            return []
        output: dict[str, Any] = {}
        if event.verified_output and event.verified_output.entity_id:
            output["entity_id"] = event.verified_output.entity_id
        if isinstance(meta.get("result_data"), dict):
            output.update(meta["result_data"])
        params = (meta.get("tool_params") if isinstance(meta.get("tool_params"), dict)
                  else safe_normalize_stored_dict(meta, key="action_args"))
        return [{"action": single, "output": output, "params": params}]
    writes = []
    for ref in meta.get("connector_output_refs") or []:
        if not isinstance(ref, dict) or not ref.get("success"):
            continue
        action = str(ref.get("invoke_action") or "").strip()
        if not action or action.startswith("capability."):
            continue
        partner = get_public_partner_action(action)
        consequential = (bool(partner.requires_approval) if partner is not None
                         else bool(is_mutating_action(action) or recipes_for_action(action)))
        if not consequential:
            continue
        writes.append({"action": action, "output": ref, "params": safe_normalize_stored_dict(ref, key="params_ids"),
                       "connector_id": ref.get("connector_used")})
    return writes


def _evidence_reads(event: ExecutionOutcomeEvent) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """The connection this run read each app with as evidence, and what that read said it is measured by.
    An app read through two connections has neither, and one whose reads name two different things has no second."""
    found: dict[str, set[str]] = {}
    said: dict[str, list[dict[str, Any]]] = {}
    for ref in dict(event.metadata or {}).get("connector_output_refs") or []:
        if isinstance(ref, dict) and ref.get("success") and ref.get("evidence_connector_id"):
            app = str(ref.get("invoke_action") or "").split(".", 1)[0]
            found.setdefault(app, set()).add(str(ref["evidence_connector_id"]))
            if isinstance(ref.get("measured_by"), dict) and ref["measured_by"] not in said.setdefault(app, []):
                said[app].append(ref["measured_by"])
    one = {app: next(iter(ids)) for app, ids in found.items() if len(ids) == 1}
    return one, {app: told[0] for app, told in said.items() if app in one and len(told) == 1}


def _uuid_or_none(value: Any) -> str | None:
    from uuid import UUID

    try:
        return str(UUID(str(value))) if value else None
    except (TypeError, ValueError):
        return None


def _receipted_action_recorded(client: Any, org_id: str, run_id: str, receipt: dict[str, Any]) -> bool:
    """Whether this run already has the ACTIONED row for this durable receipt."""
    rows = (
        client.table("intelligence_outcome_events")
        .select("metadata")
        .eq("org_id", org_id)
        .eq("workflow_run_id", run_id)
        .execute()
        .data
        or []
    )
    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        recorded = meta.get("governed_receipt") if isinstance(meta.get("governed_receipt"), dict) else {}
        if (meta.get("verification_state") == "ACTIONED"
                and recorded.get("receiptId") == receipt.get("receiptId")
                and recorded.get("action") == receipt.get("action")):
            return True
    return False


def _observed_recommendation(client: Any, org_id: str, run_id: str, receipt: Any) -> str | None:
    """The attested recommendation behind this receipted write, or None.

    Only a durable receipt can carry one, and the database decides whether the
    run's handoff lineage proves it (``observed_recommendation_for_receipt``).
    A failed or empty read records nothing: the ACTIONED row is written either
    way, never with an inferred recommendation.
    """
    receipt_id = _uuid_or_none(receipt.get("receiptId")) if isinstance(receipt, dict) else None
    if not receipt_id:
        return None
    try:
        data = client.rpc("observed_recommendation_for_receipt", {
            "p_org_id": org_id, "p_run_id": run_id, "p_receipt_id": receipt_id,
        }).execute().data
    except Exception as exc:  # noqa: BLE001
        logger.warning("observed_recommendation_read_failed org_id=%s run_id=%s error=%s", org_id, run_id, exc)
        return None
    if isinstance(data, list):
        data = data[0] if len(data) == 1 else None
    if isinstance(data, dict):
        data = data.get("observed_recommendation_for_receipt")
    value = str(data).strip() if isinstance(data, str) else ""
    return value if 0 < len(value) <= 120 else None


RECOMMENDATION_BASIS = "recommendation_selection_basis"
POLICY_DEFAULT_BASIS = "policy_default"


def _policy_default_recommendation(client: Any, org_id: str, run_id: str, receipt: Any) -> str | None:
    """Read provenance only; no approval, credit, or model admission."""
    receipt_id = _uuid_or_none(receipt.get("receiptId")) if isinstance(receipt, dict) else None
    if not receipt_id or receipt.get("runId") != run_id:
        return None
    try:
        result = client.rpc("policy_default_recommendation_for_receipt", {
            "p_org": org_id, "p_run": run_id, "p_receipt": receipt_id,
        }).execute().data
        if isinstance(result, list):
            result = result[0] if len(result) == 1 else None
        if isinstance(result, dict):
            result = result.get("policy_default_recommendation_for_receipt")
        value = _uuid_or_none(result) if isinstance(result, str) else None
        return value if value and value != "00000000-0000-0000-0000-000000000000" else None
    except Exception:  # noqa: BLE001 - lack of readback must never change execution success
        return None


def _outcome_recommendation(client: Any, org_id: str, run_id: str, receipt: Any) -> tuple[str | None, dict]:
    # Preserve the preexisting attested path. The default database read also
    # independently rejects any conflicting exact-action Core handoff.
    learned = _observed_recommendation(client, org_id, run_id, receipt)
    if learned:
        return learned, {}
    default = _policy_default_recommendation(client, org_id, run_id, receipt)
    return (default, {RECOMMENDATION_BASIS: POLICY_DEFAULT_BASIS}) if default else (None, {})


def _record_play_actioned_result(
    client: Any,
    event: ExecutionOutcomeEvent,
    status: TerminalStatus,
    ts: str,
) -> bool:
    """Bridge a Play-bound run's consequential writes into the Play ledger.

    Records ACTIONED only (one row per write), with the source records an
    Outcome Pack recipe can later re-read. A completed workflow or a
    provider-accepted write is never promoted here to VERIFIED SUCCESS.
    """
    if status not in {"completed", "partial_success", "flagged_for_review"}:
        return False
    if not event.run_id:
        return False

    try:
        row = (
            client.table("workflow_runs")
            .select("parameters,definition_snapshot")
            .eq("id", event.run_id)
            .eq("org_id", event.org_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        params = row[0].get("parameters") if row and isinstance(row[0].get("parameters"), dict) else {}
        definition = row[0].get("definition_snapshot") if row else None
        play = params.get("play") if isinstance(params.get("play"), dict) else {}
        play_key = str(play.get("key") or "").strip()
        if not play_key:
            return False

        writes = _play_writes(event)
        if not writes:
            # A Play-bound read-only or analysis workflow finishing is not an
            # external action and must not be recorded as ACTIONED.
            return False

        from app.plays.outcomes import (
            AttributionType,
            BusinessResultStatus,
            PlayBusinessResult,
            record_play_business_result,
        )
        from app.services.play_outcome_measurement import (
            record_key,
            source_record_candidates,
        )

        meta = dict(event.metadata or {})
        evidence_ids: list[str] = []
        work_object_id = str(meta.get("work_object_id") or "").strip()
        if work_object_id:
            evidence_ids.append(work_object_id)
        verification = meta.get("verification") if isinstance(meta.get("verification"), dict) else {}

        recorded = 0
        read_with, read_about = _evidence_reads(event)
        for ordinal, write in enumerate(writes):
            action_tool = write["action"]
            candidates = source_record_candidates(action_tool, output=write["output"], params=write["params"],
                                                  evidence_connectors=read_with, evidence=read_about)
            first = candidates[0] if candidates else {}
            entity_id = (
                first.get("record_id")
                or str((write["output"] or {}).get("entity_id") or "")
                or (event.verified_output.entity_id if event.verified_output else None)
            )
            entity_type = first.get("record_type") or (
                event.verified_output.entity_type if event.verified_output and event.verified_output.entity_type else None
            )
            receipt_meta: dict[str, Any] = {}
            if play.get("objective_id"):
                # Objective credit requires the durable receipt of this run's
                # authorized write; dispatch alone is never an outcome.
                from app.services.objective_outcome_receipts import objective_receipt_metadata

                receipt_meta = objective_receipt_metadata(
                    client, event.org_id, str(event.run_id), action_tool, candidates, definition, params)
                receipt = receipt_meta.get("governed_receipt")
                if receipt and _receipted_action_recorded(client, event.org_id, str(event.run_id), receipt):
                    # A replayed bridge (worker restart, repeated finalization)
                    # keeps the one ACTIONED row this receipt already has.
                    recorded += 1
                    continue
            recommendation_id, recommendation_meta = _outcome_recommendation(
                client, event.org_id, str(event.run_id), receipt_meta.get("governed_receipt"),
            )
            result = PlayBusinessResult(
                org_id=event.org_id,
                play_key=play_key,
                play_version=str(play.get("version") or "1"),
                play_instance_id=str(event.run_id),
                outcome_type="action_execution",
                status=BusinessResultStatus.ACTIONED,
                workflow_id=str(event.workflow_id or "") or None,
                workflow_run_id=str(event.run_id),
                entity_type=entity_type,
                entity_id=entity_id or None,
                agent_id=_uuid_or_none(meta.get("agent_id") or params.get("agent_id")),
                connector_id=_uuid_or_none(meta.get("connector_id") or write.get("connector_id")),
                action_tools=(action_tool,),
                evidence_ids=tuple(evidence_ids),
                attribution_type=AttributionType.NONE,
                verification_method=None,
                occurred_at=ts,
                metadata={
                    "execution_terminal_status": status,
                    "source": event.source,
                    "provider_acceptance_is_business_verification": False,
                    "write_verified": bool(verification.get("verified")) if verification else None,
                    "source_record_candidates": candidates,
                    "source_record_keys": sorted(
                        {record_key(c["system"], c["record_type"], c["record_id"]) for c in candidates}
                    ),
                    "objective_id": play.get("objective_id"),
                    "objective_environment_id": params.get("_core_objective_environment"),
                    **receipt_meta,
                    **recommendation_meta,
                },
                recommendation_id=recommendation_id,
            )
            try:
                governed = receipt_meta.get("governed_receipt")
                identity = (str(governed.get("receiptId")) if isinstance(governed, dict)
                            and governed.get("receiptId") else str(ordinal))
                # Stable across terminal reconciliation, not keyed by status.
                delivery_id = outcome_delivery_id(event.org_id, str(event.run_id),
                                                  "actioned", f"{action_tool}:{identity}")
                record_play_business_result(client, result, delivery_id=delivery_id)
            except Exception as exc:  # noqa: BLE001
                from app.services.play_outcome_measurement import _is_unique_violation

                # A concurrent bridge already recorded this receipt's one ACTIONED row.
                if not (receipt_meta.get("governed_receipt") and _is_unique_violation(exc)
                        and _receipted_action_recorded(client, event.org_id, str(event.run_id),
                                                         receipt_meta["governed_receipt"])):
                    raise
            recorded += 1
        return recorded > 0
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "play_actioned_result_skipped org_id=%s run_id=%s error=%s",
            event.org_id,
            event.run_id,
            exc,
        )
        return False


def _coerce_verified_output(
    verified_output: VerifiedOutputRef | dict[str, Any] | None,
) -> VerifiedOutputRef | None:
    if verified_output is None:
        return None
    if isinstance(verified_output, VerifiedOutputRef):
        return verified_output
    if isinstance(verified_output, dict):
        return VerifiedOutputRef(
            summary=verified_output.get("summary"),
            result_url=verified_output.get("result_url"),
            external_url=verified_output.get("external_url"),
            entity_type=verified_output.get("entity_type"),
            entity_id=verified_output.get("entity_id"),
            integration=verified_output.get("integration"),
        )
    return None


def _run_already_finalized(client: Any, event: ExecutionOutcomeEvent) -> bool:
    """Skip duplicate fanout when this run already reached a terminal outcome."""
    if not event.persist_run or not event.run_id:
        return False
    try:
        row = (
            client.table("workflow_runs")
            .select("status, parameters")
            .eq("id", event.run_id)
            .eq("org_id", event.org_id)
            .limit(1)
            .execute()
        )
        data = (row.data or [{}])[0]
        status = str(data.get("status") or "")
        params = safe_normalize_stored_dict(data, key="parameters")
        if not is_terminal_run_status(status):
            return False
        if params.get("outcome_fanout_version") == 1:
            receipt = safe_normalize_stored_dict(params, key="outcome_fanout")
            return (status == event.status and receipt.get("status") == event.status
                    and receipt.get("complete") is True)
        return status == event.status and bool(params.get("notification_emitted") or params.get("outcome_finalized"))
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "execution_outcome_idempotency_check_skipped run_id=%s error=%s",
            event.run_id,
            exc,
        )
        return False


_DURABLE_FANOUT_CHANNELS = (
    "run_persisted", "audit_written", "notification_emitted", "learning_recorded",
)


def _load_fanout_receipt(client: Any, event: ExecutionOutcomeEvent) -> dict[str, Any]:
    """Read only this tenant/run/status's versioned delivery acknowledgements."""
    if not event.persist_run or not event.run_id:
        return {}
    try:
        rows = (client.table("workflow_runs").select("status, parameters")
                .eq("id", event.run_id).eq("org_id", event.org_id).limit(1).execute()).data
        row = rows[0] if isinstance(rows, list) and rows else {}
        params = safe_normalize_stored_dict(row, key="parameters")
        receipt = safe_normalize_stored_dict(params, key="outcome_fanout")
        if (row.get("status") == event.status
                and params.get("outcome_fanout_version") == 1
                and receipt.get("status") == event.status):
            return receipt
        if is_terminal_run_status(row.get("status")):
            return {"stored_terminal_status": row["status"]}
    except Exception:  # noqa: BLE001 — no acknowledgement is inferred on read failure
        pass
    return {}


def _checkpoint_fanout(
    client: Any, event: ExecutionOutcomeEvent, fanout: dict[str, bool], *, finalize: bool = False,
) -> bool:
    """Checkpoint successful channels for a later retry; never invoke a provider.

    These are restart receipts, not a concurrent exactly-once claim. Consumers
    still need idempotency across a crash between a side effect and its receipt.
    """
    if not event.persist_run or not event.run_id or not fanout["run_persisted"]:
        return False
    receipt = {name: fanout.get(name) is True for name in _DURABLE_FANOUT_CHANNELS}
    try:
        from app.workflows.repository import checkpoint_outcome_fanout

        result = checkpoint_outcome_fanout(
            client, event.run_id, org_id=event.org_id, status=event.status,
            receipt=receipt, finalize=finalize, actor_required=bool(event.actor_id),
        )
        if not result["accepted"]:
            return False
        for name in _DURABLE_FANOUT_CHANNELS:
            fanout[name] = result["receipt"][name]
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("execution_outcome_checkpoint_failed run_id=%s error=%s",
                       event.run_id, type(exc).__name__)
        return False


def finalize_execution_outcome(
    client: Any,
    event: ExecutionOutcomeEvent | None = None,
    /,
    *,
    org_id: str | None = None,
    status: str | None = None,
    source: OutcomeSource | None = None,
    actor_id: str | None = None,
    run_id: str | None = None,
    workflow_id: str | None = None,
    error_summary: str | None = None,
    verified_output: VerifiedOutputRef | dict[str, Any] | None = None,
    notification_title: str | None = None,
    notification_body: str | None = None,
    email_context: dict[str, Any] | None = None,
    channel_hints: dict[str, bool] | None = None,
    approval_status: str | None = None,
    persist_run: bool = True,
    metadata: dict[str, Any] | None = None,
    require_chat_election: bool = False,
) -> FinalizeExecutionOutcomeResult:
    """Atomic fanout for one terminal execution outcome.

    1. Persist/update the canonical run row (via repository.update_run → mirror).
    2. Write audit via write_audit_event (STA-274 single writer).
    3. Emit notification with REAL event type (run_failed / run_completed / run_cancelled).
    4. Record learning outcome on EVERY terminal state.
    5. Enqueue failure-alert correlation as a subscriber (failures only).
    """
    if event is None:
        if not org_id or not status or not source:
            raise ValueError("org_id, status, and source are required")
        event = ExecutionOutcomeEvent(
            org_id=org_id,
            status=_normalize_status(status),
            source=source,
            actor_id=actor_id,
            run_id=run_id,
            workflow_id=workflow_id,
            error_summary=error_summary,
            verified_output=_coerce_verified_output(verified_output),
            notification_title=notification_title,
            notification_body=notification_body,
            email_context=email_context,
            channel_hints=channel_hints or {"bell": True, "email": False},
            approval_status=approval_status,
            persist_run=persist_run,
            metadata=dict(metadata or {}),
        )

    terminal = _normalize_status(event.status)
    event.status = terminal
    ts = event.timestamp or _now_iso()

    # Outcome Ownership invariant: "completed" is a verified business claim,
    # not a synonym for provider acceptance or a task function returning success.
    # Explicit verification evidence is required before completed may fan out to
    # Runs, notifications, memory, Plays, or positive learning.
    event_meta = dict(event.metadata or {})
    completion_verified = _completion_proven(event_meta)
    if terminal == "completed" and not completion_verified and _requires_outcome_proof(event_meta):
        terminal = "verification_inconclusive"
        event.status = terminal
        event.error_summary = (
            event.error_summary
            or "Execution returned success, but independent outcome verification evidence was not recorded."
        )
        event_meta["completion_claim_coerced"] = True
        event_meta["completion_claim_reason"] = "missing_verification_evidence"
        event.metadata = event_meta
    if not event.workflow_id:
        event.workflow_id = _resolve_workflow_id(client, event)

    # Vendor-wide OutcomeEffect gate — coerce false COMPLETED before fanout.
    from app.services.connector_outcome_effects import (
        classify_write_effect,
        coerce_terminal_status_for_effect,
    )

    meta = dict(event.metadata or {})
    invoke_action = (
        str(meta.get("invoke_action") or meta.get("action_type") or meta.get("tool_name") or "")
        or None
    )
    verification_meta = (
        meta.get("verification") if isinstance(meta.get("verification"), dict) else {}
    )
    source_verified = _completion_proven(meta)
    result_bag: dict[str, Any] = {}
    for key in ("result_data", "structured", "data"):
        nested = meta.get(key)
        if isinstance(nested, dict):
            result_bag.update(nested)
    if event.verified_output is not None:
        vo = event.verified_output
        # Do not treat connector/run entity_id as vendor create proof.
        if vo.entity_type and str(vo.entity_type).lower() not in {
            "connector",
            "workflow_run",
            "execution",
        }:
            result_bag.setdefault("entity_id", vo.entity_id)
            result_bag.setdefault("entity_type", vo.entity_type)
        result_bag.setdefault("external_url", vo.external_url)
        if vo.result_url and str(vo.result_url).lower().startswith("http"):
            result_bag.setdefault("result_url", vo.result_url)
        meta["verified_output"] = {
            "entity_id": vo.entity_id,
            "entity_type": vo.entity_type,
            "external_url": vo.external_url,
            "result_url": vo.result_url,
        }
    if source_verified and verification_meta.get("entity_id"):
        result_bag.setdefault("id", verification_meta.get("entity_id"))
    # Prefer explicit outcome_effect already on metadata.
    effect = classify_write_effect(
        invoke_action=invoke_action,
        result_data=result_bag or None,
        success=terminal in {"completed", "partial_success"}
        and terminal != "flagged_for_review",
        metadata=meta,
    )
    if source_verified:
        coerced = terminal
    else:
        coerced = coerce_terminal_status_for_effect(
            status=terminal,
            effect=effect,
            invoke_action=invoke_action,
        )
    if coerced != terminal:
        logger.info(
            "execution_outcome_effect_gate_coerced run_id=%s status=%s→%s effect=%s action=%s",
            event.run_id,
            terminal,
            coerced,
            effect,
            invoke_action,
        )
        terminal = _normalize_status(coerced)
        event.status = terminal
    meta["outcome_effect"] = effect
    if effect == "already_existed":
        meta["already_existed"] = True
    event.metadata = meta
    # Completion emails read final_status from email_context; it was captured
    # before the gates above, so align it with the status actually fanned out.
    if isinstance(event.email_context, dict) and "final_status" in event.email_context:
        event.email_context = {**event.email_context, "final_status": terminal}

    # A late terminal callback must not overwrite a different terminal
    # decision already persisted by another worker.
    prior_receipt = _load_fanout_receipt(client, event)
    stored_terminal = prior_receipt.get("stored_terminal_status")
    proven_promotion = (stored_terminal in {"verification_inconclusive", "flagged_for_review"}
                        and terminal == "completed" and _completion_proven(event.metadata))
    if stored_terminal and stored_terminal != terminal and not proven_promotion:
        logger.warning(
            "execution_outcome_terminal_conflict org_id=%s run_id=%s stored=%s attempted=%s",
            event.org_id, event.run_id, stored_terminal, terminal,
        )
        return FinalizeExecutionOutcomeResult(
            status=_normalize_status(stored_terminal),
            run_id=event.run_id,
            audit_action=None,
            notification_event=None,
            learning_event=None,
            timestamp=ts,
            fanout={"run_persisted": True, "terminal_conflict": True,
                    "idempotent_skip": True},
        )

    elected_notification = require_chat_election
    committed_parameters: dict[str, Any] = {}
    if require_chat_election:
        output = event.verified_output
        if (terminal != "completed" or event.source != "assistant_chat" or not source_verified
                or not event.run_id or not event.actor_id or output is None):
            raise ValueError("Verified chat completion requires bound source evidence")
        patch = {
            "require_chat_election": True,
            "outcome_source": event.source,
            "execution_lifecycle": terminal,
            "verification_status": "verified",
            "verified_output": {
                "summary": output.summary, "result_url": output.result_url,
                "external_url": output.external_url, "entity_type": output.entity_type,
                "entity_id": output.entity_id, "integration": output.integration,
            },
            "summary": output.summary,
            **{key: meta[key] for key in ("conversation_id", "invoke_action", "verification",
                                          "outcome_effect", "tool_name", "integration", "action_args")
               if key in meta},
        }
        ack = client.rpc("persist_workflow_run_outcome", {
            "p_run_id": event.run_id, "p_org_id": event.org_id, "p_status": terminal,
            "p_patch": patch, "p_completed_at": ts, "p_error_message": None,
            "p_approval_status": event.approval_status, "p_completion_proven": True,
            "p_actor_id": event.actor_id,
        }).execute().data
        if not (isinstance(ack, dict) and ack.get("accepted") is True
                and ack.get("status") == terminal):
            raise RuntimeError("Chat completion election was not acknowledged")
        if ack.get("chat_elected") is not True:
            # Same-status SQL replay intentionally does not elect a second event.
            # Prove the existing election against the first committed actor and
            # exact tenant/run, rather than falling back to a direct notification.
            committed = ack.get("parameters")
            if not isinstance(committed, dict) or not _existing_chat_election(client, event, committed):
                raise RuntimeError("Chat completion election was not acknowledged")
        if isinstance(ack.get("parameters"), dict):
            committed_parameters = ack["parameters"]
            _apply_committed_outcome(event, ack, _OUTCOME_PROOF_KEYS)
    elif _run_already_finalized(client, event):
        logger.info(
            "execution_outcome_idempotent_skip org_id=%s run_id=%s status=%s source=%s",
            event.org_id,
            event.run_id,
            terminal,
            event.source,
        )
        return FinalizeExecutionOutcomeResult(
            status=terminal,
            run_id=event.run_id,
            audit_action=_audit_action_for(terminal) if prior_receipt.get("audit_written") is True else None,
            notification_event=_notification_event_for(terminal) if prior_receipt.get("notification_emitted") is True else None,
            learning_event=_learning_event_for(terminal) if prior_receipt.get("learning_recorded") is True else None,
            timestamp=ts,
            fanout={
                "run_persisted": True,
                "audit_written": prior_receipt.get("audit_written") is True,
                "notification_emitted": prior_receipt.get("notification_emitted") is True,
                "learning_recorded": prior_receipt.get("learning_recorded") is True,
                "failure_alert_correlated": False,
                "idempotent_skip": True,
            },
        )

    receipt = _load_fanout_receipt(client, event)
    fanout = {
        "run_persisted": receipt.get("run_persisted") is True,
        "audit_written": receipt.get("audit_written") is True,
        "notification_emitted": receipt.get("notification_emitted") is True,
        "learning_recorded": receipt.get("learning_recorded") is True,
        "failure_alert_correlated": False,
        "work_object_attributed": bool(event.metadata.get("work_object_id")),
        "play_actioned_recorded": False,
    }
    audit_action: str | None = _audit_action_for(terminal) if fanout["audit_written"] else None
    notification_event: str | None = _notification_event_for(terminal) if fanout["notification_emitted"] else None
    learning_event: str | None = _learning_event_for(terminal) if fanout["learning_recorded"] else None

    try:
        if not require_chat_election:
            persisted = _persist_run(client, event, terminal, ts)
            if event.persist_run and event.run_id:
                if not isinstance(persisted, dict):
                    raise RuntimeError("Canonical outcome persistence was not acknowledged")
                if not persisted["accepted"]:
                    return FinalizeExecutionOutcomeResult(
                        status=persisted["status"], run_id=event.run_id,
                        audit_action=None, notification_event=None,
                        learning_event=None, timestamp=ts,
                        fanout={**fanout, "run_persisted": False, "terminal_conflict": True},
                    )
                committed_parameters = persisted["parameters"]
                if terminal == "completed" and committed_parameters.get("verification_owns_terminal") is True:
                    elected_notification = True
        fanout["run_persisted"] = bool(event.persist_run and event.run_id)
        if fanout["run_persisted"] and terminal in ("cancelled", "failed"):  # It may have ended while it waited for a decision.
            from app.services.approval_notices import no_longer_waiting

            no_longer_waiting(client, org_id=event.org_id, entity_id=event.run_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "execution_outcome_run_persist_failed run_id=%s error=%s",
            event.run_id,
            exc,
        )
        # A failed canonical write must not produce success-shaped downstream
        # audit, notifications, learning, or positive Play credit.
        if event.persist_run and event.run_id:
            return FinalizeExecutionOutcomeResult(
                status="verification_inconclusive" if terminal == "completed" else terminal,
                run_id=event.run_id,
                audit_action=None,
                notification_event=None,
                learning_event=None,
                timestamp=ts,
                fanout={**fanout, "run_persisted": False, "persistence_failed": True},
            )

    try:
        from app.services.work_object_service import record_execution_work_object

        work_ref = record_execution_work_object(
            client,
            org_id=event.org_id,
            run_id=event.run_id,
            terminal_status=terminal,
            metadata=event.metadata,
            verified_output=(
                {
                    "summary": event.verified_output.summary,
                    "result_url": event.verified_output.result_url,
                    "external_url": event.verified_output.external_url,
                    "entity_type": event.verified_output.entity_type,
                    "entity_id": event.verified_output.entity_id,
                    "integration": event.verified_output.integration,
                }
                if event.verified_output
                else None
            ),
            actor_id=event.actor_id,
            workflow_id=event.workflow_id,
            error_summary=event.error_summary,
        )
        if work_ref and isinstance(work_ref.get("work_object_id"), str):
            event.metadata["work_object_id"] = work_ref["work_object_id"]
            event.metadata.setdefault(
                "work_object_type",
                ((work_ref.get("work_object") or {}).get("objectType")),
            )
            if event.persist_run and event.run_id:
                from app.workflows.repository import merge_run_parameters
                merge_run_parameters(client, event.run_id, {
                    "work_object_id": event.metadata["work_object_id"],
                    "work_object_type": event.metadata.get("work_object_type"),
                })
        fanout["work_object_attributed"] = bool(event.metadata.get("work_object_id"))
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "execution_outcome_work_object_attribution_skipped run_id=%s error=%s",
            event.run_id,
            exc,
        )

    fanout["fanout_checkpoint_persisted"] = _checkpoint_fanout(client, event, fanout)
    try:
        if fanout["audit_written"]:
            audit_action = _audit_action_for(terminal)
        if not fanout["audit_written"]:
            audit_action = _write_audit(client, event, terminal)
        fanout["audit_written"] = bool(audit_action)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "execution_outcome_audit_failed run_id=%s error=%s",
            event.run_id,
            exc,
        )

    fanout["fanout_checkpoint_persisted"] = _checkpoint_fanout(client, event, fanout)
    try:
        if fanout["notification_emitted"]:
            notification_event = _notification_event_for(terminal)
        if not elected_notification and not fanout["notification_emitted"]:
            notification_event = _emit_notification(client, event, terminal)
        fanout["notification_emitted"] = bool(notification_event)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "execution_outcome_notification_failed run_id=%s error=%s",
            event.run_id,
            exc,
        )

    fanout["fanout_checkpoint_persisted"] = _checkpoint_fanout(client, event, fanout)
    try:
        if fanout["learning_recorded"]:
            learning_event = _learning_event_for(terminal)
        if not fanout["learning_recorded"]:
            learning_event = _record_learning(client, event, terminal, ts)
        fanout["learning_recorded"] = bool(learning_event)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "execution_outcome_learning_failed run_id=%s error=%s",
            event.run_id,
            exc,
        )

    fanout["fanout_checkpoint_persisted"] = _checkpoint_fanout(client, event, fanout)
    fanout["play_actioned_recorded"] = _record_play_actioned_result(
        client,
        event,
        terminal,
        ts,
    )

    # Module B — when a conversation_id is present, mirror into conversation memory
    # so chat can recall the same outcome without a canvas-specific store.
    try:
        conversation_id = str((event.metadata or {}).get("conversation_id") or "").strip()
        if conversation_id:
            import asyncio

            from app.services.conversation_memory_engine import ConversationMemoryEngine

            action = (
                f"workflow_run status={terminal} "
                f"source={event.source} "
                f"workflow={event.workflow_id or 'n/a'} "
                f"run={event.run_id or 'n/a'}"
            )
            if event.error_summary:
                action = f"{action} error={str(event.error_summary)[:120]}"
            engine = ConversationMemoryEngine()
            coro = engine.record_action_outcome(
                conversation_id,
                event.org_id,
                action=action[:300],
                success=terminal == "completed",
                connector=str((event.metadata or {}).get("integration") or "") or None,
                client=client,
            )
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop and loop.is_running():
                loop.create_task(coro)
                fanout["conversation_memory_recorded"] = True
            else:
                asyncio.run(coro)
                fanout["conversation_memory_recorded"] = True
    except Exception as exc:  # noqa: BLE001
        fanout["conversation_memory_recorded"] = False
        logger.debug(
            "execution_outcome_conversation_memory_skipped run_id=%s error=%s",
            event.run_id,
            exc,
        )

    try:
        fanout["failure_alert_correlated"] = _enqueue_failure_alert_correlation(
            client, event, terminal
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "execution_outcome_failure_alert_failed run_id=%s error=%s",
            event.run_id,
            exc,
        )

    stream_payload = {
        "schema_version": OUTCOME_SCHEMA_VERSION,
        "org_id": event.org_id,
        "run_id": event.run_id,
        "workflow_id": event.workflow_id,
        "status": terminal,
        "source": event.source,
        "actor_id": event.actor_id,
        "error_summary": event.error_summary,
        "timestamp": ts,
        "verified_output": (
            {
                "summary": event.verified_output.summary,
                "result_url": event.verified_output.result_url,
                "external_url": event.verified_output.external_url,
                "entity_type": event.verified_output.entity_type,
                "entity_id": event.verified_output.entity_id,
                "integration": event.verified_output.integration,
            }
            if event.verified_output
            else None
        ),
        "audit_action": audit_action,
        "notification_event": notification_event,
        "learning_event": learning_event,
        "fanout": fanout,
    }
    try:
        from app.services.outcome_event_bus import publish_outcome

        # Published only when a live subscriber took it. The durable copy of this
        # outcome is the workflow_runs outbox event (execution.outcome_finalized).
        fanout["outcome_stream_published"] = publish_outcome(event.org_id, stream_payload) > 0
    except Exception as exc:  # noqa: BLE001
        fanout["outcome_stream_published"] = False
        logger.debug(
            "execution_outcome_stream_publish_skipped run_id=%s error=%s",
            event.run_id,
            exc,
        )

    # Record the canonical terminal fanout boundary against the persisted
    # run identity. "observed" does not assert downstream delivery/success.
    from app.services.runtime_execution_edge_telemetry import ExecutionCorrelation

    correlation = ExecutionCorrelation.from_run_id(event.run_id)
    if correlation is not None:
        correlation.record(owner="outcome", stage="observed",
                           source="terminal_fanout")
        if fanout.get("play_actioned_recorded"):
            correlation.record(owner="play", stage="observed",
                               source="play_actioned")
    play = safe_normalize_stored_dict(committed_parameters, key="play")
    play_required = bool(play.get("key") and terminal in {"completed", "partial_success", "flagged_for_review"}
                         and _play_writes(event))
    # No complete marker while an applicable Play bridge has unacknowledged
    # writes. Its stable identities make a partial bridge retry safe.
    fanout["fanout_checkpoint_persisted"] = _checkpoint_fanout(
        client, event, fanout, finalize=not play_required or fanout["play_actioned_recorded"],
    )
    # An elected inbox delivery may have committed concurrently with this worker.
    if fanout["notification_emitted"] and notification_event is None:
        notification_event = _notification_event_for(terminal)
    logger.info(
        "execution_outcome_finalized org_id=%s run_id=%s status=%s source=%s "
        "schema_version=%s fanout=%s",
        event.org_id,
        event.run_id,
        terminal,
        event.source,
        OUTCOME_SCHEMA_VERSION,
        fanout,
    )
    return FinalizeExecutionOutcomeResult(
        status=terminal,
        run_id=event.run_id,
        audit_action=audit_action,
        notification_event=notification_event,
        learning_event=learning_event,
        timestamp=ts,
        fanout=fanout,
    )

