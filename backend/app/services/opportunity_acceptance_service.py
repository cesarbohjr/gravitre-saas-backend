"""Evidence-backed acceptance report for the canonical Play/workflow journey.

Inspects persisted tenant-owned Play, workflow, approval, step-verification and
delayed outcome rows. It does not execute, approve, or create an alternative
workflow/runtime. Synthetic tests do NOT substitute for provider consent or
live source-of-record certification.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from app.workflows.repository import get_run_with_steps


class AcceptanceEvidenceBlocked(ValueError):
    pass


def _timestamp(value: Any) -> datetime | None:
    try:
        result = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        if result.tzinfo is not None and result.utcoffset() is not None:
            return result.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def inspect_opportunity_play_run(
    *,
    client: Any, org_id: str, environment_name: str, play_run_id: str,
) -> dict[str, Any] | None:
    """Return a conservative acceptance state from independent persisted facts.

    A completed Play alone is insufficient. Each material external action must
    have a source-of-record verifier receipt, and a business outcome requires
    a separate before/after observation from the outcome attribution store.
    The result can be PARTIAL even if individual workflow rows say completed.
    """
    if not all((org_id, environment_name, play_run_id)):
        raise AcceptanceEvidenceBlocked("authenticated_play_run_required")
    rows = (
        client.table("play_runs").select("*")
        .eq("id", play_run_id).eq("org_id", org_id).limit(1).execute().data or []
    )
    if not rows:
        return None
    play = rows[0]
    if play.get("org_id") != org_id:
        raise AcceptanceEvidenceBlocked("cross_tenant_play_run")
    installation_id = str(play.get("installation_id") or "")
    install_rows = (
        client.table("play_installations").select("*")
        .eq("id", installation_id).eq("org_id", org_id)
        .eq("environment_name", environment_name).limit(1).execute().data or []
    )
    if not install_rows or install_rows[0].get("play_key") != play.get("play_key"):
        return None
    metadata = play.get("metadata") if isinstance(play.get("metadata"), dict) else {}
    source_ids = metadata.get("source_run_ids")
    opportunity_id = str(metadata.get("opportunity_id") or "")
    source_verified = False
    if opportunity_id and isinstance(source_ids, dict) and set(source_ids) == {"crm", "analytics"}:
        crm_id = str(source_ids.get("crm") or "")
        analytics_id = str(source_ids.get("analytics") or "")
        if crm_id and analytics_id and crm_id != analytics_id:
            from app.workflows.sales_growth_recipe import diagnose_authenticated_sales_run
            from app.services.analytics_metric_evidence import diagnose_ga4_run
            try:
                crm = diagnose_authenticated_sales_run(
                    client=client, org_id=org_id, environment_name=environment_name,
                    run_id=crm_id,
                )
                analytics = diagnose_ga4_run(
                    client=client, org_id=org_id, environment_name=environment_name,
                    run_id=analytics_id,
                )
                source_verified = bool(
                    isinstance(crm, dict)
                    and isinstance(crm.get("diagnosis"), dict)
                    and crm["diagnosis"].get("status") == "OBSERVATIONS_AVAILABLE"
                    and isinstance(analytics, dict)
                    and analytics.get("status") == "GA4_DAILY_ROWS_OBSERVED_NOT_AGGREGATED"
                    and analytics.get("rows")
                )
            except ValueError:
                source_verified = False

    recorded_ids = play.get("workflow_run_ids")
    if not isinstance(recorded_ids, list) or not recorded_ids:
        return {
            "status": "NO_CANONICAL_WORKFLOW_RUNS", "playRunId": play_run_id,
            "businessOutcome": "NOT_MEASURED", "certified": False, "workflowRuns": [],
        }
    if len(set(map(str, recorded_ids))) != len(recorded_ids):
        raise AcceptanceEvidenceBlocked("duplicate_workflow_run_identity")

    runs: list[dict[str, Any]] = []
    all_approved = True
    all_verified = True
    all_completed = True
    all_measured = True
    agent_lineage = metadata.get("agent_lineage")
    lineage_present = "agent_lineage" in metadata
    agent_lineage_verified = False
    scope_present = "opportunity_environment_id" in metadata
    scope = metadata.get("opportunity_environment_id")
    if scope_present:
        from app.services.opportunity_handoff_scope import require_opportunity_workspace
        if (not scope or not opportunity_id or len(recorded_ids) != 1
                or not play.get("created_by")
                or (lineage_present and not isinstance(agent_lineage, dict))):
            raise AcceptanceEvidenceBlocked("invalid_opportunity_workspace_scope")
        try:
            active_scope = require_opportunity_workspace(
                client, org_id=org_id, environment_name=environment_name,
                source_run_ids=source_ids,
                agent_run_id=agent_lineage.get("agent_run_id") if lineage_present else None,
            )
        except ValueError as exc:
            raise AcceptanceEvidenceBlocked("invalid_opportunity_workspace_scope") from exc
        if scope != active_scope:
            raise AcceptanceEvidenceBlocked("invalid_opportunity_workspace_scope")
    all_steps_complete = True
    for run_id_value in recorded_ids:
        run_id = str(run_id_value or "")
        run = get_run_with_steps(client, org_id, run_id, environment_name)
        if run is None or run.get("org_id") != org_id or run.get("environment") != environment_name:
            raise AcceptanceEvidenceBlocked("missing_or_cross_environment_workflow_run")
        params = run.get("parameters") or {}
        play_params = params.get("play") if isinstance(params, dict) else None
        if not isinstance(play_params, dict) or (
            str(play_params.get("run_id") or "") != play_run_id
            or str(play_params.get("installation_id") or "") != installation_id
            or play_params.get("key") != play.get("play_key")
            or play_params.get("execution_authority") != "canonical_workflow_runtime"
        ):
            raise AcceptanceEvidenceBlocked("unbound_canonical_play_run")
        if (
            str(play_params.get("opportunity_id") or "") != opportunity_id
            or play_params.get("source_run_ids") != source_ids
        ):
            raise AcceptanceEvidenceBlocked("play_source_lineage_mismatch")
        # A scoped handoff must agree across all three server-owned projections.
        if (("opportunity_environment_id" in play_params) != scope_present
                or ("_core_opportunity_environment" in params) != scope_present
                or (scope_present and (
                    play_params.get("opportunity_environment_id") != scope
                    or params.get("_core_opportunity_environment") != scope
                    or str(run.get("environment_id")) != scope
                    or str(run.get("triggered_by")) != str(play.get("created_by"))
                ))):
            raise AcceptanceEvidenceBlocked("opportunity_workspace_lineage_mismatch")
        # Both persisted projections must agree; neither is sufficient alone.
        if ("agent_lineage" in play_params) != lineage_present or play_params.get("agent_lineage") != agent_lineage:
            raise AcceptanceEvidenceBlocked("agent_play_lineage_mismatch")
        if lineage_present:
            from app.operators.agent_run_binding import resolve_completed_agent_play_lineage
            if (not isinstance(agent_lineage, dict) or set(agent_lineage) != {"agent_job_id", "agent_run_id", "authority"}
                    or agent_lineage.get("authority") != "advisory_only"
                    or not isinstance(source_ids, dict) or set(source_ids) != {"crm", "analytics"}
                    or not opportunity_id or not run.get("workflow_id")
                    or not play.get("created_by") or str(run.get("triggered_by")) != str(play["created_by"])
                    or str(agent_lineage.get("agent_run_id")) == run_id
                    or len(recorded_ids) != 1):
                raise AcceptanceEvidenceBlocked("invalid_agent_play_lineage")
            try:
                resolved = resolve_completed_agent_play_lineage(
                    client, org_id=org_id, actor_id=play["created_by"], environment=environment_name,
                    job_id=agent_lineage["agent_job_id"], opportunity_id=opportunity_id,
                    source_run_ids=source_ids, play_key=play["play_key"], installation_id=installation_id,
                    workflow_id=str(run["workflow_id"]))
            except ValueError as exc:
                raise AcceptanceEvidenceBlocked("invalid_agent_play_lineage") from exc
            if resolved != agent_lineage:
                raise AcceptanceEvidenceBlocked("invalid_agent_play_lineage")
            agent_lineage_verified = True
        approval_required = int(run.get("required_approvals") or 0)
        # This gate covers ACT WITH APPROVAL only. Mode and approval are read
        # from persisted records, never from model-suggested workflow metadata.
        if play.get("operating_mode") != "ACT WITH APPROVAL" or approval_required < 1:
            raise AcceptanceEvidenceBlocked("human_approval_gate_missing")
        approvals = (
            client.table("run_approvals").select("approver_id,status")
            .eq("run_id", run_id).eq("org_id", org_id).execute().data or []
        )
        approvers = {
            str(a.get("approver_id")) for a in approvals
            if a.get("status") == "approved" and a.get("approver_id")
        }
        declined = any(a.get("status") == "rejected" for a in approvals)
        approved = (run.get("approval_status") == "approved"
                    and len(approvers) >= approval_required and not declined)
        all_approved = all_approved and approved

        definition = run.get("definition_snapshot")
        defined = definition.get("steps") if isinstance(definition, dict) else None
        if not isinstance(defined, list) or not defined:
            raise AcceptanceEvidenceBlocked("immutable_workflow_step_definition_required")
        defined_by_id = {
            str(item.get("id")): item
            for item in defined
            if isinstance(item, dict) and str(item.get("id") or "").strip()
        }
        if len(defined_by_id) != len(defined):
            raise AcceptanceEvidenceBlocked("invalid_immutable_workflow_step_identity")
        step_records = run.get("steps") or []
        if not isinstance(step_records, list) or any(not isinstance(step, dict) for step in step_records):
            raise AcceptanceEvidenceBlocked("invalid_persisted_workflow_steps")
        recorded_step_ids = [str(step.get("step_id") or "") for step in step_records]
        if len(set(recorded_step_ids)) != len(recorded_step_ids):
            raise AcceptanceEvidenceBlocked("duplicate_persisted_workflow_step")
        if set(recorded_step_ids) - set(defined_by_id):
            raise AcceptanceEvidenceBlocked("unrecognized_persisted_workflow_step")
        steps_complete = (set(recorded_step_ids) == set(defined_by_id)
                          and all(step.get("status") == "completed" for step in step_records))
        all_steps_complete = all_steps_complete and steps_complete
        if not steps_complete:
            all_verified = False
        verified_writes = []
        for step in step_records:
            if step.get("org_id") != org_id or str(step.get("run_id")) != run_id:
                raise AcceptanceEvidenceBlocked("cross_tenant_step")
            step_def = defined_by_id.get(str(step.get("step_id") or ""))
            if not isinstance(step_def, dict):
                raise AcceptanceEvidenceBlocked("unrecognized_persisted_workflow_step")
            if step_def.get("type") != step.get("step_type"):
                raise AcceptanceEvidenceBlocked("workflow_step_type_mismatch")
            snapshot = step.get("output_snapshot")
            if not isinstance(snapshot, dict) or snapshot.get("simulated") is True:
                all_verified = False
                continue
            action = str(snapshot.get("invoke_action") or "")
            if step_def.get("type") == "invoke_tool":
                config = step_def.get("config")
                if not isinstance(config, dict) or str(config.get("action") or "") != action:
                    all_verified = False
                    continue
            if not action:
                continue
            from app.services.outcome_verification import is_write_action
            if not is_write_action(action):
                continue
            evidence = snapshot.get("verification")
            if (
                step.get("status") != "completed"
                or not isinstance(evidence, dict)
                or evidence.get("verified") is not True
                or not str(evidence.get("method") or evidence.get("read_action") or "").strip()
                or not str(evidence.get("resource_id") or evidence.get("entity_id") or "").strip()
                or not _timestamp(evidence.get("verified_at"))
                or snapshot.get("outcome_verified") is not True
            ):
                all_verified = False
                continue
            verified_writes.append({
                "stepId": step.get("step_id"), "action": action,
                "resourceId": str(evidence.get("resource_id") or evidence.get("entity_id")),
                "method": evidence.get("method"), "verifiedAt": evidence["verified_at"],
            })
        # No verified external effect means that no causal business impact can
        # be attributed to this execution, even if read steps completed.
        if not verified_writes:
            all_verified = False
        completed = run.get("run_type") == "execute" and run.get("status") == "completed" and steps_complete
        all_completed = all_completed and completed

        outcome_rows = (
            client.table("agent_action_outcomes").select("*")
            .eq("workflow_run_id", run_id).eq("org_id", org_id).execute().data or []
        )
        observed_outcomes = []
        for row in outcome_rows:
            before, after = row.get("metric_value_before"), row.get("metric_value_after")
            measured_at = _timestamp(row.get("measured_at"))
            action_at = _timestamp(row.get("action_taken_at"))
            if not (measured_at and action_at and measured_at >= action_at):
                continue
            if type(before) not in (float, int) or type(after) not in (float, int):
                continue
            if not (math.isfinite(float(before)) and math.isfinite(float(after))):
                continue
            if not any(
                receipt["action"] == row.get("action_type")
                and receipt["resourceId"] == str(row.get("target_entity_id") or "")
                # A stale or post-measurement verification cannot establish
                # that the recorded provider action produced the observation.
                and action_at <= _timestamp(receipt["verifiedAt"]) <= measured_at
                for receipt in verified_writes
            ):
                continue
            observed_outcomes.append({
                "metric": row.get("metric_name"), "entityId": row.get("target_entity_id"),
                "before": before, "after": after,
                "delta": float(after) - float(before),
                "measuredAt": measured_at.isoformat(),
                "interpretation": "OBSERVED_CORRELATION_NOT_CAUSAL",
            })
        measured = bool(observed_outcomes)
        all_measured = all_measured and measured
        runs.append({
            "runId": run_id, "status": run.get("status"), "approvalVerified": approved,
            "verifiedWrites": verified_writes, "observedOutcomes": observed_outcomes,
            "sourceReadbacksVerified": bool(verified_writes) and steps_complete, "outcomeMeasured": measured,
            "allDefinedStepsCompleted": steps_complete,
        })
    # A complete evidence report is NOT a promise of positive business lift.
    play_not_failed = play.get("status") not in {"failed", "cancelled", "partial_success"}
    certified = (
        source_verified and play_not_failed and all_approved and all_completed
        and all_verified and all_measured
    )
    return {
        "status": "OBSERVED_CHAIN_COMPLETE" if certified else "ACCEPTANCE_INCOMPLETE",
        "playRunId": play_run_id, "playKey": play.get("play_key"),
        "orgId": org_id, "environment": environment_name,
        "workflowRuns": runs,
        "sourceEvidenceVerified": source_verified,
        "workspaceScopeVerified": True if scope_present else None,
        "agentLineageVerified": agent_lineage_verified if lineage_present else None,
        "allDefinedStepsCompleted": all_steps_complete,
        "opportunityId": opportunity_id or None,
        "sourceRuns": source_ids if source_verified else None,
        "playNotFailed": play_not_failed,
        "humanApprovalVerified": all_approved,
        "executionVerified": all_completed,
        "independentWriteReadbackVerified": all_verified,
        "measurableOutcomeObserved": all_measured,
        "businessOutcome": "MEASURED_CORRELATIONAL_ONLY" if certified else "NOT_MEASURED",
        "causalAttribution": "NOT_ESTABLISHED",
        "certified": certified,
    }
