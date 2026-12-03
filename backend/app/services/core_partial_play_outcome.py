"""Core-only ACTIONED projection for verified steps of a partially successful Play.

The terminal coordinator and its retries share the existing Play outcome
ledger. This path neither records Nexus receipt links nor admits learning.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from app.core.durable_insert import insert_once, outcome_delivery_id
from app.core.safe_dict import safe_normalize_stored_dict
from app.outcome_packs.registry import recipes_for_action
from app.plays.outcomes import AttributionType, BusinessResultStatus, PlayBusinessResult
from app.services.connector_output_refs import extract_step_output_ref
from app.services.outcome_verification import is_write_action
from app.services.play_outcome_measurement import record_key, source_record_candidates
from app.workflows.repository import get_worker_run_with_steps


MODE_KEY = "core_partial_play_recording_mode"
MODE = "verified-step-v1"
RECOVERY_ENVIRONMENTS = frozenset({"dev", "qa", "test", "staging", "sandbox", "synthetic"})


def _exact_environment_id(client: Any, *, org_id: str, name: str, pinned_id: str | None = None) -> str | None:
    query = (client.table("environments").select("id,org_id,name,is_active")
             .eq("org_id", org_id).eq("name", name).eq("is_active", True))
    if pinned_id:
        query = query.eq("id", pinned_id)
    rows = query.limit(2).execute().data or []
    if len(rows) != 1:
        return None
    row = rows[0]
    if str(row.get("org_id")) != org_id or row.get("name") != name or row.get("is_active") is not True:
        return None
    try:
        actual = str(UUID(str(row.get("id"))))
    except ValueError:
        return None
    return actual if pinned_id is None or actual == pinned_id else None


def bind_partial_play_run_environment(client: Any, *, org_id: str, name: str, parameters: dict) -> str | None:
    """Only new opted-in Play runs may bind a scope. Recovery must not guess it."""
    if name not in RECOVERY_ENVIRONMENTS:
        return None
    play = safe_normalize_stored_dict(parameters, key="play")
    if play.get("execution_authority") != "canonical_workflow_runtime" or not play.get("key"):
        return None
    if new_partial_recording_mode() != MODE:
        return None
    return _exact_environment_id(client, org_id=org_id, name=name)


def _require_original_environment(client: Any, *, org_id: str, name: str, environment_id: str | None) -> None:
    if not environment_id or _exact_environment_id(
        client, org_id=org_id, name=name, pinned_id=environment_id,
    ) != environment_id:
        raise RuntimeError("partial Play recovery lacks its original active environment")


def new_partial_recording_mode() -> str | None:
    """This development switch must never coexist with the Nexus handoff."""
    from app.config import get_settings

    return MODE if partial_recording_enabled(get_settings()) else None


def partial_recording_enabled(settings: Any) -> bool:
    return bool(
        is_local_environment(settings)
        and getattr(settings, "core_partial_play_step_outcomes_enabled", False) is True
        and not getattr(settings, "nexus_durable_core_handoff_enabled", False)
    )


def is_local_environment(settings: Any) -> bool:
    return getattr(settings, "app_env", None) in {"dev", "test"}


def may_resume_partial_recording() -> bool:
    from app.config import get_settings

    settings = get_settings()
    return is_local_environment(settings) and not getattr(settings, "nexus_durable_core_handoff_enabled", False)


def register_partial_outcome_recovery(settings: Any) -> bool:
    from app.services.domain_events import (
        EVENT_EXECUTION_OUTCOME_FINALIZED, handlers_for, register_domain_event_handler,
    )

    name = "core_verified_partial_play_steps_v1"
    if not partial_recording_enabled(settings):
        return False
    if not any(r.name == name for r in handlers_for(EVENT_EXECUTION_OUTCOME_FINALIZED)):
        register_domain_event_handler(EVENT_EXECUTION_OUTCOME_FINALIZED, name, recover_partial_outcome)
    return True


def recover_partial_outcome(client: Any, event: dict[str, Any]) -> None:
    if (event.get("aggregate_type") != "workflow_run"
            or safe_normalize_stored_dict(event, key="payload").get("status") != "partial_success"):
        return
    org_id, run_id = str(UUID(str(event["org_id"]))), str(UUID(str(event["aggregate_id"])))
    row = (client.table("workflow_runs").select("status,parameters,completed_at")
           .eq("org_id", org_id).eq("id", run_id).limit(1).execute()).data or []
    if len(row) != 1:
        raise RuntimeError("partial outbox event lacks its original scoped run")
    run = row[0]
    if (run.get("status") != "partial_success"
            or safe_normalize_stored_dict(run, key="parameters").get(MODE_KEY) != MODE):
        return
    if not may_resume_partial_recording():
        raise RuntimeError("partial Play recovery is disabled for this worker")
    if not isinstance(run.get("completed_at"), str) or not run["completed_at"]:
        raise RuntimeError("partial outbox event lacks terminal timestamp")
    record_partial_step_outcomes(client, org_id=org_id, run_id=run_id, ts=run["completed_at"])


def _verified_step(step: dict[str, Any]) -> tuple[str, str, list[dict[str, Any]]] | None:
    if step.get("step_type") != "invoke_tool" or step.get("status") != "completed":
        return None
    snap = safe_normalize_stored_dict(step, key="output_snapshot")
    proof = safe_normalize_stored_dict(snap, key="verification")
    if (snap.get("success") is not True or snap.get("outcome_verified") is not True
            or proof.get("verified") is not True or snap.get("already_existed") is True
            or snap.get("outcome_effect") not in {"created", "updated", "deleted"}):
        return None
    action = snap.get("invoke_action")
    read = proof.get("read_action")
    resource = proof.get("resource_id")
    if (not isinstance(action, str) or not isinstance(read, str) or not isinstance(resource, str)
            or not resource.strip() or not isinstance(proof.get("verified_at"), str) or not proof["verified_at"]
            or not read.startswith(action.split(".", 1)[0] + ".")
            or action == read or proof.get("action") != action or not is_write_action(action)
            or is_write_action(read)):
        return None
    ref = extract_step_output_ref(step) or {}
    documented_reads = {
        (pack.pack_id, recipe.key) for pack, recipe in recipes_for_action(action) if recipe.read_action == read
    }
    candidates = [
        c for c in source_record_candidates(action, output=ref)
        if (c["system"] == action.split(".", 1)[0] and c["record_id"] == resource
            and (c["pack_id"], c["recipe_key"]) in documented_reads)
    ]
    if not candidates:
        return None
    # Conflicting provider IDs must not be repaired by selecting the convenient
    # candidate. The persisted readback must identify this exact write output.
    if ref.get("entity_id") != resource:
        return None
    return action, resource, candidates


def record_partial_step_outcomes(client: Any, *, org_id: str, run_id: str, ts: str) -> bool | None:
    """None means not a canonical Play; False means protected but no writes qualify.

    The caller must retry exceptions, not use the historical generic writer.
    This is intentionally not a route to the receipt-backed Nexus recorder.
    """
    run = get_worker_run_with_steps(client, org_id, run_id)
    if not run or run.get("status") != "partial_success":
        raise RuntimeError("partial Play run was not found in its original terminal state")
    parameters = safe_normalize_stored_dict(run, key="parameters")
    play = safe_normalize_stored_dict(parameters, key="play")
    if (play.get("execution_authority") != "canonical_workflow_runtime"
            or run.get("run_type") != "execute" or not play.get("key")):
        return None
    if parameters.get(MODE_KEY) != MODE:
        raise RuntimeError("partial Play recording mode was not persisted")
    if (run.get("approval_status") != "approved"
            or run.get("environment") not in RECOVERY_ENVIRONMENTS
            or not run.get("run_hash") or not run.get("workflow_id") or not run.get("workflow_version_id")):
        return False

    environment, environment_id = run["environment"], run.get("environment_id")
    _require_original_environment(client, org_id=org_id, name=environment, environment_id=environment_id)
    recorded = False
    for step in run.get("steps", []):
        if str(step.get("org_id")) != org_id or str(step.get("run_id")) != run_id:
            raise RuntimeError("partial Play step scope mismatch")
        proof = _verified_step(step)
        if proof is None:
            continue
        step_id = str(UUID(str(step["id"])))
        action, record_id, candidates = proof
        entity_types = {c["record_type"] for c in candidates}
        if len(entity_types) != 1:
            continue
        result = PlayBusinessResult(
            org_id=org_id, play_key=str(play["key"]), play_version=str(play.get("version") or "1"),
            play_instance_id=run_id, workflow_run_id=run_id, workflow_id=str(run["workflow_id"]),
            outcome_type="action_execution", status=BusinessResultStatus.ACTIONED,
            entity_type=next(iter(entity_types)), entity_id=record_id, action_tools=(action,),
            attribution_type=AttributionType.NONE, occurred_at=step.get("completed_at") or ts,
            metadata={
                "core_workflow_step_row_id": step_id,
                "core_run_environment": environment,
                "core_run_environment_id": environment_id,
                "execution_terminal_status": "partial_success",
                "provider_acceptance_is_business_verification": False,
                "write_verified": True,
                # Core audit only: no measurement/admission selector receives
                # candidates from the partial route.
                "source_record_candidates": [],
                "source_record_keys": sorted({
                    record_key(c["system"], c["record_type"], c["record_id"]) for c in candidates
                }),
                "objective_id": play.get("objective_id"),
            },
        )
        row = result.to_storage_row()
        # Do not include the provider record or display label in identity.
        row["id"] = outcome_delivery_id(org_id, run_id, "partial_success", f"play-actioned-step/v1:{step_id}")
        _require_original_environment(client, org_id=org_id, name=environment, environment_id=environment_id)
        acknowledged, _ = insert_once(
            client, "intelligence_outcome_events", row,
            identity=("workflow_id", "workflow_run_id", "outcome_event", "measurement_status",
                      "entity_type", "entity_id"),
        )
        if not acknowledged:
            raise RuntimeError("partial Play step outcome was not durably acknowledged")
        recorded = True
    return recorded
