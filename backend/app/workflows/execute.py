"""BE-20: Workflow execute entry façade (Decision 1 / STA-259 — 1A approved).

Graph runs delegate to ``execution_engine.execute_workflow_graph``; linear step lists
use the constrained handler registry in this module. Do not add alternate graph runtimes
without updating UNIVERSAL_INTELLIGENCE_LAYER_SPEC.md Decision 1.

DB-backed workflows without a snapshot graph are compiled via
``workflows.definition_resolver.resolve_executable_definition`` before entry here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.config import Settings
from app.connectors.rate_limit import RateLimitError
from app.core.async_bridge import call_with_resource_retry
from app.core.logging import get_logger, request_id_ctx
from app.core.safe_dict import safe_normalize_stored_dict
from app.services.agent_interrupt_service import (
    AgentExecutionInterrupted,
    enforce_interrupt,
)
from app.services.council_workflow_service import (
    resolve_active_branch,
    should_skip_for_branch,
)
from app.workflows import handlers as _handlers
from app.workflows.agent_dependency import AgentAnalysisFailed, uses_agent_output
from app.workflows.audit import write_audit_event
from app.workflows.constants import (
    ERROR_CODE_EMAIL_FAILED,
    ERROR_CODE_RAG_UNAVAILABLE,
    ERROR_CODE_RATE_LIMITED,
    ERROR_CODE_SLACK_FAILED,
    ERROR_CODE_STEP_FAILED,
    ERROR_CODE_VALIDATION,
    ERROR_CODE_WEBHOOK_FAILED,
    RESOURCE_TYPE_WORKFLOW_RUN,
    RUN_STATUS_CANCELLED,
    RUN_STATUS_COMPLETED,
    RUN_STATUS_FAILED,
    RUN_STATUS_PAUSED,
    STEP_STATUS_COMPLETED,
    STEP_STATUS_FAILED,
    STEP_STATUS_SKIPPED,
)
from app.workflows.registry import StepContext, get_handler
from app.workflows.repository import (
    create_step,
    emit_execute_step_completed,
    emit_execute_step_failed,
    get_run_with_steps,
    set_step_running,
    update_run,
    update_step,
)

logger = get_logger(__name__)


def execute_workflow_steps(
    settings: Settings,
    org_id: str,
    user_id: str,
    run_id: str,
    definition: dict[str, Any],
    parameters: dict[str, Any],
    client: Any,
    environment_name: str = "default",
    steps_exist: bool = False,
    outcome_source: str = "api",
) -> tuple[str, list[dict], list[str], bool]:
    """Run the steps with model calls attributed to this run, and record execution time.

    ``workflow_runs.duration_ms`` was never written (0 of 653 completed runs on
    2026-10-13). It now holds execution time, summed across a pause and resume;
    time spent waiting for approval is not included.
    """
    import time as _time

    from app.services.cost_attribution import attribution
    from app.workflows.audit import by_itself

    started = _time.monotonic()
    with attribution(run_id=run_id), by_itself():
        result = _execute_workflow_steps(
            settings,
            org_id,
            user_id,
            run_id,
            definition,
            parameters,
            client,
            environment_name,
            steps_exist,
            outcome_source,
        )
    _add_run_execution_time(client, run_id, int((_time.monotonic() - started) * 1000))
    return result


def _add_run_execution_time(client: Any, run_id: str, elapsed_ms: int) -> None:
    try:
        row = client.table("workflow_runs").select("duration_ms").eq("id", run_id).limit(1).execute()
        prior = int(((row.data or [{}])[0] or {}).get("duration_ms") or 0)
        client.table("workflow_runs").update({"duration_ms": prior + max(elapsed_ms, 0)}).eq("id", run_id).execute()
    except Exception as exc:  # noqa: BLE001  (timing must never fail a run)
        logger.warning("run_duration_record_failed run_id=%s error=%s", run_id, str(exc))


def _execute_workflow_steps(
    settings: Settings,
    org_id: str,
    user_id: str,
    run_id: str,
    definition: dict[str, Any],
    parameters: dict[str, Any],
    client: Any,
    environment_name: str = "default",
    steps_exist: bool = False,
    outcome_source: str = "api",
) -> tuple[str, list[dict], list[str], bool]:
    """
    Execute steps for an approved run. Only rag_retrieve and noop.
    If steps_exist=True, use existing step records (noop approval flow).
    Returns (final_status, step_rows, errors).
    """
    steps_def = definition.get("steps", [])
    graph_block = definition.get("graph")
    if isinstance(graph_block, dict):
        graph_nodes = graph_block.get("nodes")
        graph_edges = graph_block.get("edges")
        graph_ready = isinstance(graph_nodes, list) and graph_nodes and isinstance(graph_edges, list)
        if graph_ready:
            if isinstance(steps_def, list) and steps_def:
                from app.workflows.definition_resolver import (
                    _overlay_step_bindings_onto_graph_nodes,
                )

                graph_nodes = _overlay_step_bindings_onto_graph_nodes(graph_nodes, steps_def)
            from app.workflows.execution_engine import execute_workflow_graph

            return execute_workflow_graph(
                settings,
                org_id,
                user_id,
                run_id,
                graph_nodes,
                graph_edges,
                parameters,
                client,
                environment_name,
                steps_exist,
            )

    from app.workflows.recovery_continuation import (
        RECOVERY_CONTINUATION,
        hold_continuation,
    )

    if RECOVERY_CONTINUATION.get():
        # The step-list path below cannot skip completed steps; a recovery continuation is held instead.
        return hold_continuation(client, org_id, run_id)

    step_outputs: dict[str, Any] = {}
    errors: list[str] = []
    run_failed = False
    run_paused = False
    run_cancelled = False
    run_error_message: str | None = None
    rate_limited = False
    existing_steps: list[dict] = []
    if steps_exist:
        run_with = get_run_with_steps(client, org_id, run_id, environment_name)
        existing_steps = (run_with or {}).get("steps", [])

    for idx, sdef in enumerate(steps_def):
        try:
            enforce_interrupt(client, org_id, "workflow_run", run_id, actor_id=user_id)
        except AgentExecutionInterrupted as exc:
            if exc.signal == "pause":
                run_paused = True
            else:
                run_cancelled = True
                run_failed = True
                run_error_message = "Interrupted by operator"
                errors.append(run_error_message)
            break

        step_id = sdef["id"]
        step_name = sdef["name"]
        step_type = sdef["type"]
        config = safe_normalize_stored_dict(sdef, key='config')
        if isinstance(sdef.get("metadata"), dict):
            config["metadata"] = sdef["metadata"]
        if steps_exist and idx < len(existing_steps):
            step_uuid = str(existing_steps[idx]["id"])
        else:
            created = create_step(
                client=client,
                run_id=run_id,
                org_id=org_id,
                step_id=step_id,
                step_index=idx,
                step_name=step_name,
                step_type=step_type,
            )
            step_uuid = str(created["id"])
        step_started = datetime.now(timezone.utc).isoformat()
        set_step_running(client, step_uuid, step_started)

        active_branch = resolve_active_branch(step_outputs)
        if should_skip_for_branch(config, active_branch):
            skipped_output = {
                "skipped": True,
                "reason": "branch_mismatch",
                "when_branch": config.get("when_branch"),
                "active_branch": active_branch,
            }
            step_outputs[step_id] = skipped_output
            update_step(
                client=client,
                step_uuid=step_uuid,
                status=STEP_STATUS_SKIPPED,
                output_snapshot=skipped_output,
                completed_at=datetime.now(timezone.utc).isoformat(),
            )
            emit_execute_step_completed(client, org_id, user_id, run_id, idx, step_id)
            continue

        try:
            handler = get_handler(step_type)
            if not handler.supports_execute:
                raise ValueError(f"Invalid step type for execute: {step_type}")
            context = StepContext(
                settings=settings,
                org_id=org_id,
                user_id=user_id,
                run_id=run_id,
                environment_name=environment_name,
                step_id=step_id,
                step_type=step_type,
                step_index=idx,
                config=config,
                parameters=parameters,
                step_outputs=step_outputs,
                client=client,
                is_dry_run=False,
                plan_id=(parameters or {}).get("plan_id") or (parameters or {}).get("parent_plan_id"),
                conversation_id=(parameters or {}).get("conversation_id"),
                durable_checkpoint=(parameters or {}).get("durable_checkpoint"),
            )
            output = call_with_resource_retry(handler.execute, context)
            step_outputs[step_id] = output
            try:
                from app.services.workflow_execution_strategy import (
                    workflow_observation,
                )

                parent_plan = getattr(context, "plan_id", None)
                if parent_plan and bool(getattr(settings, "convergence_p5_workflow_child_identity_v1", True)):
                    obs = workflow_observation(
                        plan_id=str(parent_plan),
                        step_id=step_id,
                        workflow_id=str(run_id or ""),
                        result=output if isinstance(output, dict) else {"result": output},
                    )
                    write_audit_event(
                        client, org_id, user_id,
                        action="workflow.child.observation",
                        resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
                        resource_id=run_id,
                        metadata={
                            "plan_id": obs.plan_id,
                            "conversation_id": getattr(context, "conversation_id", None),
                            "durable_checkpoint": getattr(context, "durable_checkpoint", None),
                            "step_id": step_id,
                            "observation_id": obs.observation_id,
                            "success": obs.success,
                            "hmac_bypass": False,
                        },
                    )
                    conv_id = str(getattr(context, "conversation_id", None) or "").strip()
                    if conv_id and bool(getattr(settings, "convergence_p5_workflow_child_identity_v1", True)):
                        from uuid import uuid4 as _uuid4

                        draft = str(obs.summary or "This workflow step finished.")
                        client.table("conversation_messages").insert(
                            {
                                "id": str(_uuid4()),
                                "conversation_id": conv_id,
                                "role": "assistant",
                                "content": draft,
                                "created_at": datetime.now(timezone.utc).isoformat(),
                            }
                        ).execute()
                        write_audit_event(
                            client, org_id, user_id,
                            action="response.composer.completed",
                            resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
                            resource_id=run_id,
                            metadata={
                                "kind": "workflow_waiting",
                                "plan_id": obs.plan_id,
                                "conversation_id": conv_id,
                                "observation_id": obs.observation_id,
                                "composer_kind": "workflow_waiting",
                            },
                        )
            except Exception:  # noqa: BLE001
                pass
            completed_at = datetime.now(timezone.utc).isoformat()
            duration_ms = int((datetime.fromisoformat(completed_at) - datetime.fromisoformat(step_started)).total_seconds() * 1000)
            update_step(
                client=client,
                step_uuid=step_uuid,
                status=STEP_STATUS_COMPLETED,
                output_snapshot=output,
                completed_at=completed_at,
            )
            emit_execute_step_completed(client, org_id, user_id, run_id, idx, step_id)
            write_audit_event(
                client, org_id, user_id,
                action="workflow.execute.step_timing",
                resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
                resource_id=run_id,
                metadata={
                    "step_id": step_id,
                    "step_type": step_type,
                    "duration_ms": duration_ms,
                },
            )
            logger.info(
                "workflow_step_completed request_id=%s org_id=%s run_id=%s step_id=%s step_type=%s duration_ms=%s",
                request_id_ctx.get(),
                org_id,
                run_id,
                step_id,
                step_type,
                duration_ms,
            )
        except AgentAnalysisFailed as exc:
            required = any(uses_agent_output(step, step_id) for step in steps_def[idx + 1:])
            code = "agent_analysis_required" if required else "agent_analysis_optional"
            update_step(client=client, step_uuid=step_uuid, status=STEP_STATUS_FAILED,
                        error_code=code, error_message=str(exc), output_snapshot=exc.output,
                        completed_at=datetime.now(timezone.utc).isoformat())
            emit_execute_step_failed(client, org_id, user_id, run_id, idx, step_id, code)
            if required:
                run_failed = True
                run_error_message = str(exc)
                errors.append(run_error_message)
                break
        except RateLimitError as e:
            rate_limited = True
            run_failed = True
            run_error_message = "Rate limit exceeded"
            duration_ms = int((datetime.now(timezone.utc) - datetime.fromisoformat(step_started)).total_seconds() * 1000)
            update_step(
                client=client,
                step_uuid=step_uuid,
                status=STEP_STATUS_FAILED,
                error_code=ERROR_CODE_RATE_LIMITED,
                error_message=run_error_message,
                is_retryable=True,
                completed_at=datetime.now(timezone.utc).isoformat(),
            )
            emit_execute_step_failed(client, org_id, user_id, run_id, idx, step_id, ERROR_CODE_RATE_LIMITED)
            write_audit_event(
                client, org_id, user_id,
                action="workflow.execute.step_timing",
                resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
                resource_id=run_id,
                metadata={
                    "step_id": step_id,
                    "step_type": step_type,
                    "duration_ms": duration_ms,
                },
            )
            logger.info(
                "workflow_step_failed request_id=%s org_id=%s run_id=%s step_id=%s step_type=%s duration_ms=%s error=rate_limited",
                request_id_ctx.get(),
                org_id,
                run_id,
                step_id,
                step_type,
                duration_ms,
            )
            errors.append(str(e))
            break
        except ValueError as e:
            run_failed = True
            run_error_message = "Step validation failed"
            duration_ms = int((datetime.now(timezone.utc) - datetime.fromisoformat(step_started)).total_seconds() * 1000)
            err_msg = str(e)
            update_step(
                client=client,
                step_uuid=step_uuid,
                status=STEP_STATUS_FAILED,
                error_code=ERROR_CODE_VALIDATION,
                error_message=err_msg[:500],
                is_retryable=False,
                completed_at=datetime.now(timezone.utc).isoformat(),
            )
            emit_execute_step_failed(client, org_id, user_id, run_id, idx, step_id, ERROR_CODE_VALIDATION)
            write_audit_event(
                client, org_id, user_id,
                action="workflow.execute.step_timing",
                resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
                resource_id=run_id,
                metadata={
                    "step_id": step_id,
                    "step_type": step_type,
                    "duration_ms": duration_ms,
                },
            )
            logger.info(
                "workflow_step_failed request_id=%s org_id=%s run_id=%s step_id=%s step_type=%s duration_ms=%s error=validation",
                request_id_ctx.get(),
                org_id,
                run_id,
                step_id,
                step_type,
                duration_ms,
            )
            errors.append(err_msg)
            break
        except Exception as e:
            run_failed = True
            duration_ms = int((datetime.now(timezone.utc) - datetime.fromisoformat(step_started)).total_seconds() * 1000)
            is_rag = "rag" in step_type.lower()
            is_slack = "slack" in step_type.lower()
            is_email = "email" in step_type.lower()
            is_webhook = "webhook" in step_type.lower()
            from app.services.canvas_write_gate import (
                CANVAS_WRITE_AUTHORITY_BLOCKED,
                user_facing_message_from_write_authority_error,
            )

            write_gate_msg = user_facing_message_from_write_authority_error(e)
            if write_gate_msg:
                run_error_message = write_gate_msg
                code = CANVAS_WRITE_AUTHORITY_BLOCKED
            elif is_rag:
                run_error_message = "Retrieval temporarily unavailable"
                code = ERROR_CODE_RAG_UNAVAILABLE
            elif is_slack:
                run_error_message = "Slack send failed"
                code = ERROR_CODE_SLACK_FAILED
            elif is_email:
                run_error_message = "Email send failed"
                code = ERROR_CODE_EMAIL_FAILED
            elif is_webhook:
                run_error_message = "Webhook send failed"
                code = ERROR_CODE_WEBHOOK_FAILED
            else:
                run_error_message = "Step execution failed"
                code = ERROR_CODE_STEP_FAILED
            update_step(
                client=client,
                step_uuid=step_uuid,
                status=STEP_STATUS_FAILED,
                error_code=code,
                error_message=run_error_message,
                is_retryable=is_rag,
                completed_at=datetime.now(timezone.utc).isoformat(),
            )
            emit_execute_step_failed(client, org_id, user_id, run_id, idx, step_id, code)
            write_audit_event(
                client, org_id, user_id,
                action="workflow.execute.step_timing",
                resource_type=RESOURCE_TYPE_WORKFLOW_RUN,
                resource_id=run_id,
                metadata={
                    "step_id": step_id,
                    "step_type": step_type,
                    "duration_ms": duration_ms,
                },
            )
            logger.info(
                "workflow_step_failed request_id=%s org_id=%s run_id=%s step_id=%s step_type=%s duration_ms=%s error=step_failed",
                request_id_ctx.get(),
                org_id,
                run_id,
                step_id,
                step_type,
                duration_ms,
            )
            errors.append(run_error_message)
            break

    if run_paused:
        final_status = RUN_STATUS_PAUSED
    elif run_cancelled:
        final_status = RUN_STATUS_CANCELLED
    elif run_failed:
        final_status = RUN_STATUS_FAILED
    else:
        final_status = RUN_STATUS_COMPLETED
    run_with_steps = get_run_with_steps(client, org_id, run_id, environment_name)
    step_rows = run_with_steps["steps"] if run_with_steps else []
    workflow_id = None
    if run_with_steps:
        workflow_id = str(run_with_steps.get("workflow_id") or "") or None

    from app.services.execution_outcome import (
        VerifiedOutputRef,
        finalize_execution_outcome,
        require_workflow_terminal_outcome,
        is_terminal_run_status,
    )

    if is_terminal_run_status(final_status):
        params = parameters if isinstance(parameters, dict) else {}
        resolved_source = outcome_source
        if resolved_source == "api" and str(params.get("source") or "").lower() == "canvas":
            resolved_source = "canvas"
        meta: dict[str, Any] = {
            "path": "execute_workflow_steps",
            "environment": environment_name,
        }
        conversation_id = str(params.get("conversation_id") or "").strip()
        if conversation_id:
            meta["conversation_id"] = conversation_id
        from app.services.work_loop_links import play_run_work_object_id

        play_work_object_id = play_run_work_object_id(settings, params)
        if play_work_object_id:
            meta["work_object_id"] = play_work_object_id
        if params.get("integration"):
            meta["integration"] = params.get("integration")
        from app.services.connector_output_refs import (
            collect_connector_output_refs,
            primary_vendor_url,
        )
        from app.services.list_populate_honesty import apply_connector_run_honesty

        output_refs = collect_connector_output_refs(step_rows)
        vendor_url = primary_vendor_url(output_refs)
        meta["step_results"] = output_refs
        meta["connector_output_refs"] = output_refs
        coerced_status, honesty_reason = apply_connector_run_honesty(
            status=final_status,
            step_rows=step_rows,
            output_refs=output_refs,
            parameters=params,
            workflow_name=str(params.get("workflow_name") or "") or None,
            workflow_slug=str(params.get("workflow_slug") or "") or None,
        )
        if honesty_reason:
            meta["list_populate_honesty_reason"] = honesty_reason
            meta["outcome_honesty_reason"] = honesty_reason
        from app.workflows.step_outcome import status_from_rollup, step_outcome_rollup

        # Same per-step proof rule as the graph runtime.
        outcome = step_outcome_rollup(step_rows)
        coerced_status = status_from_rollup(coerced_status, outcome)
        meta["outcome_rollup"] = outcome.as_dict()
        meta["requires_outcome_verification"] = outcome.consequential > 0
        finalize_summary = (
            run_error_message
            if run_failed
            else (
                honesty_reason
                or "; ".join(str(ref.get("summary")) for ref in output_refs if ref.get("summary"))[:2000]
                or f"Run finished with status {coerced_status}."
            )
        )
        finalized_outcome = finalize_execution_outcome(
            client,
            org_id=org_id,
            status=coerced_status,
            source=resolved_source if resolved_source in {
                "chat_orch", "assistant_chat", "canvas", "api", "worker", "assignment"
            } else "api",
            actor_id=user_id,
            run_id=run_id,
            workflow_id=workflow_id,
            error_summary=run_error_message,
            verified_output=VerifiedOutputRef(
                result_url=f"/runs/{run_id}",
                external_url=vendor_url,
                entity_type="workflow_run",
                entity_id=run_id,
                integration=next(
                    (str(ref.get("integration")) for ref in output_refs if ref.get("integration")),
                    params.get("integration"),
                ),
                summary=finalize_summary[:2000] if finalize_summary else None,
            ),
            metadata=meta,
        )
        final_status = require_workflow_terminal_outcome(
            client, finalized_outcome, run_id=run_id,
        )
        if run_failed:
            try:
                from app.services.compensation_service import (
                    compensate_failed_autonomous_run,
                )

                compensate_failed_autonomous_run(
                    client,
                    settings,
                    org_id=org_id,
                    run_id=run_id,
                    actor_id=user_id,
                    parameters=parameters,
                    environment_name=environment_name,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "workflow compensation skipped org_id=%s run_id=%s error=%s",
                    org_id,
                    run_id,
                    str(exc),
                )
        try:
            from app.marketplace.adoption import maybe_record_workflow_adoption

            maybe_record_workflow_adoption(
                client,
                org_id=org_id,
                run_id=run_id,
                final_status=final_status,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "marketplace adoption hook skipped org_id=%s run_id=%s error=%s",
                org_id,
                run_id,
                str(exc),
            )
    else:
        # Non-terminal (e.g. paused): status stamp only — no outcome fanout.
        update_run(
            client=client,
            run_id=run_id,
            status=final_status,
            completed_at=None,
            error_message=run_error_message,
        )

    transparency_log_id = parameters.get("_transparency_log_id")
    if transparency_log_id:
        try:
            from app.services.transparency_service import finalize_decision_log_from_run

            finalize_decision_log_from_run(
                client,
                org_id=org_id,
                log_id=str(transparency_log_id),
                workflow_run_id=run_id,
                final_status=final_status,
                errors=errors,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "transparency log finalize skipped org_id=%s run_id=%s error=%s",
                org_id,
                run_id,
                str(exc),
            )
    return final_status, step_rows, errors, rate_limited
