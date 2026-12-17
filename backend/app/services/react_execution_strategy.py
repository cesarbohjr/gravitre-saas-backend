"""Phase E5.6 — ReAct as execution strategy beneath canonical ExecutionPlan."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from app.services.execution_plan_service import (
    ExecutionObservation,
    ExecutionPlan,
    ExecutionStep,
    apply_observations_to_plan,
    mark_plan_terminal,
    reconcile_execution_plan,
    replan_execution_plan,
)


from app.services.f2_read_repair import RepairBudget


@dataclass
class ReactPlanRuntime:
    plan: ExecutionPlan
    observations: list[ExecutionObservation] = field(default_factory=list)
    step_index: int = 0
    repair_budget: RepairBudget = field(default_factory=RepairBudget.fresh)
    task_state: dict[str, Any] = field(default_factory=dict)
    dispatched_steps: dict[tuple[int, str], list[str]] = field(default_factory=dict)
    started_at: float = field(default_factory=time.monotonic)
    iteration_budget: int = 8
    autonomous_task: Any | None = None  # Explicit trusted runtime opt-in only.

    def next_step_id(
        self, tool_name: str, iteration: int, *, is_write: bool = False,
        fresh_permission_granted: bool = False, fresh_approval_granted: bool = False,
        tenant_id: str | None = None, actor_id: str | None = None,
    ) -> str:
        # Gate new tool dispatch through the bounded observation policy. This
        # policy does not grant approval or execute tools; it can only stop or
        # pause a ReAct step when durable state prohibits continuation.
        from app.services.autonomous_execution_loop import decide_execution_loop
        from app.services.execution_plan_authority import is_terminal_write_plan

        # A terminal write receipt is not dispatch authority, even when a
        # previously stopped write still has a pending/running step. Readback
        # can still be attempted through the existing verification policy.
        if is_write and is_terminal_write_plan(self.plan):
            reason = ("steps_not_terminal" if self.plan.terminal_status == "verification_inconclusive"
                      and any(step.status == "running" for step in self.plan.steps)
                      else self.plan.terminal_status)
            raise RuntimeError(f"react_dispatch_blocked:{reason}")

        decision = decide_execution_loop(
            plan=self.plan,
            task_state=self.task_state,
            observations=[o.as_dict() for o in self.observations],
            iterations_used=iteration,
            iteration_budget=self.iteration_budget,
            tools_used=len(self.observations),
            elapsed_ms=int((time.monotonic() - self.started_at) * 1000),
        )
        self.plan = decision.plan
        if decision.action in {"stop", "wait_approval", "wait_user"} or (decision.action == "verify" and is_write):
            raise RuntimeError(f"react_dispatch_blocked:{decision.reason}")
        pending = [
            s
            for s in self.plan.steps
            if s.kind in {
                "read",
                "write",
                "clarify",
                "compose",
                "workflow",
                "agent_delegation",
                "hypothesis",
                "evidence",
            }
            and s.status == "pending"
        ]
        executable = [s for s in pending if s.kind in {"evidence", "read", "write"}]
        if executable:
            step_id = executable[0].step_id
            self._admit_autonomous_step(
                step_id, tool_name, is_write=is_write, tenant_id=tenant_id, actor_id=actor_id,
                fresh_permission_granted=fresh_permission_granted,
                fresh_approval_granted=fresh_approval_granted,
            )
            self.dispatched_steps.setdefault((iteration, tool_name), []).append(step_id)
            return step_id
        if pending:
            step = pending[0]
            step_id = step.step_id
            self._admit_autonomous_step(
                step_id, tool_name, is_write=is_write, tenant_id=tenant_id, actor_id=actor_id,
                fresh_permission_granted=fresh_permission_granted,
                fresh_approval_granted=fresh_approval_granted,
            )
            # The bootstrap composition placeholder is not an in-flight effect.
            # Materialize the first actual tool step only after bounded admission.
            # A write must retain its verification obligation from dispatch,
            # even if the tool later returns no usable action/effect evidence.
            if (
                self.autonomous_task is None
                and step.step_id == "react_compose"
                and step.kind == "compose"
                and step.meta.get("strategy") == "REACT"
            ):
                from dataclasses import replace

                self.plan.steps = [
                    replace(
                        item,
                        title=f"ReAct: {tool_name.replace('_', ' ')}",
                        kind="write" if is_write else "read",
                        action_key=tool_name,
                        meta={**item.meta, "react_iteration": iteration, "dynamic": True},
                    ) if item.step_id == step_id else item
                    for item in self.plan.steps
                ]
            self.dispatched_steps.setdefault((iteration, tool_name), []).append(step_id)
            return step_id
        if self.autonomous_task is not None:
            raise RuntimeError("react_dispatch_blocked:unplanned_autonomous_step")
        step_id = f"react_{iteration}_{tool_name}"
        self.plan.steps.append(
            ExecutionStep(
                step_id=step_id,
                title=f"ReAct: {tool_name.replace('_', ' ')}",
                kind="write" if is_write else "read",
                action_key=tool_name,
                status="pending",
                meta={"react_iteration": iteration, "dynamic": True},
            )
        )
        self.dispatched_steps.setdefault((iteration, tool_name), []).append(step_id)
        return step_id

    def _admit_autonomous_step(
        self, step_id: str, tool_name: str, *, is_write: bool,
        tenant_id: str | None, actor_id: str | None,
        fresh_permission_granted: bool, fresh_approval_granted: bool,
    ) -> None:
        if self.autonomous_task is None:
            return
        from app.services.autonomous_task_contract import (
            AutonomousTask, InvalidAutonomousTask, authorize_step_admission,
        )
        if not isinstance(self.autonomous_task, AutonomousTask):
            raise RuntimeError("react_dispatch_blocked:invalid_autonomous_task")
        completed = frozenset(
            step.step_id for step in self.plan.steps if step.status == "completed"
        )
        try:
            admitted = authorize_step_admission(
                self.autonomous_task,
                step_id=step_id,
                tenant_id=tenant_id or "",
                actor_id=actor_id or "",
                completed_step_ids=completed,
                fresh_permission_granted=fresh_permission_granted,
                fresh_approval_granted=fresh_approval_granted,
            )
            if admitted.capability != tool_name or (admitted.action_type == "write") != is_write:
                raise InvalidAutonomousTask("action_mismatch")
        except InvalidAutonomousTask as exc:
            raise RuntimeError(f"react_dispatch_blocked:{exc}") from exc

    def record_tool_observation(
        self,
        *,
        step_id: str,
        tool_name: str,
        observation: dict[str, Any],
        elapsed_ms: int | None = None,
    ) -> ExecutionObservation:
        success = bool(observation.get("success", True)) and not observation.get("error")
        obs = ExecutionObservation(
            observation_id=str(uuid4()),
            step_id=step_id,
            connector_id=str(observation.get("integration") or tool_name),
            success=success,
            summary=str(observation.get("error") or observation.get("message") or "ok")[:500],
            structured=dict(observation),
            error=str(observation.get("error") or "") or None,
            source="react",
            capability_id=self.plan.capability_id,
            resource=str(observation.get("action") or tool_name),
            latency_ms=elapsed_ms,
            plan_id=self.plan.plan_id,
        )
        self._classify_dynamic_step(step_id, str(observation.get("action") or ""))
        self.observations.append(obs)
        self.plan = apply_observations_to_plan(self.plan, self.observations)
        return obs

    def _classify_dynamic_step(self, step_id: str, action: str) -> None:
        """A dynamic ReAct step that turned out to be a catalog write needs proof."""
        if not action:
            return
        from app.services.outcome_verification import is_write_action

        if not is_write_action(action):
            return
        from dataclasses import replace

        self.plan.steps = [
            replace(step, kind="write", action_key=action)
            if step.step_id == step_id and (step.meta or {}).get("dynamic") and step.kind in {"read", "write"}
            else step
            for step in self.plan.steps
        ]


def prepare_react_execution_plan(
    *,
    message: str,
    task_state: dict[str, Any] | None,
    capability_id: str | None = None,
    connected_integrations: list[str] | None = None,
    turn_id: str | None = None,
    conversation_id: str | None = None,
) -> ReactPlanRuntime:
    plan = reconcile_execution_plan(
        message=message,
        task_state=task_state,
        capability_id=capability_id,
        connected_integrations=connected_integrations,
        turn_id=turn_id,
        conversation_id=conversation_id,
    )
    if not plan.execution_strategy or plan.execution_strategy in {"ANSWER_ONLY", "DIRECT"}:
        plan.execution_strategy = "REACT"
    if plan.terminal_status == "pending":
        plan.terminal_status = "running"
    if not plan.steps or all(s.kind == "compose" for s in plan.steps):
        plan.steps = [
            ExecutionStep(
                step_id="react_compose",
                title="ReAct reasoning loop",
                kind="compose",
                # No tool has crossed the dispatch boundary yet.
                status="pending",
                meta={"strategy": "REACT"},
            )
        ]
    return ReactPlanRuntime(plan=plan, task_state=dict(task_state or {}))


def react_observation_from_tool_call(
    runtime: ReactPlanRuntime,
    *,
    iteration: int,
    tool_name: str,
    observation: dict[str, Any],
    elapsed_ms: int | None = None,
) -> ExecutionObservation:
    allocated = runtime.dispatched_steps.get((iteration, tool_name), [])
    if allocated:
        step_id = allocated.pop(0)
    elif observation.get("error_code") == "execution_loop_blocked":
        # A denied dispatch has no allocated step. Record the denial without
        # asking the dispatch gate to execute/allocate again.
        step_id = f"react_denied_{iteration}_{tool_name}"
    else:
        step_id = runtime.next_step_id(tool_name, iteration)
        runtime.dispatched_steps[(iteration, tool_name)].pop(0)
    return runtime.record_tool_observation(
        step_id=step_id,
        tool_name=tool_name,
        observation=observation,
        elapsed_ms=elapsed_ms,
    )


def finalize_react_execution_plan(
    runtime: ReactPlanRuntime,
    *,
    react_status: str,
    answer: str = "",
    force_replan: bool = False,
    replan_reason: str | None = None,
) -> tuple[ExecutionPlan, list[ExecutionObservation]]:
    plan = runtime.plan
    status = str(react_status or "").lower()
    from app.services.execution_plan_authority import is_terminal_write_plan

    if plan.terminal_status == "cancelled" or is_terminal_write_plan(plan):
        return plan, runtime.observations
    if force_replan and replan_reason:
        remaining = [s for s in plan.steps if s.status == "pending"]
        plan = replan_execution_plan(plan, new_steps=remaining or plan.steps, reason=replan_reason)
        plan.execution_strategy = "REACT"
        return plan, runtime.observations

    if status in {"needs_human_input", "needs_human"}:
        plan = mark_plan_terminal(plan, "clarification_required")
    elif status in {"error"}:
        plan = mark_plan_terminal(plan, "failed")
    elif status in {"max_iterations_reached"}:
        if runtime.observations and any(o.success for o in runtime.observations):
            plan = mark_plan_terminal(plan, "partial")
        else:
            plan = mark_plan_terminal(plan, "blocked")
    elif runtime.observations and all(o.success for o in runtime.observations):
        consequential = [
            step for step in plan.steps
            if step.kind in {"write", "workflow", "agent_delegation"}
        ]
        from app.services.outcome_verification import evidence_is_verified

        verified_steps = {
            o.step_id for o in runtime.observations
            if evidence_is_verified(o.structured)
        }
        if consequential and not all(step.step_id in verified_steps for step in consequential):
            plan = mark_plan_terminal(plan, "verification_inconclusive")
        else:
            plan = mark_plan_terminal(plan, "completed")
    elif runtime.observations:
        plan = mark_plan_terminal(plan, "partial")
    elif answer.strip():
        # An answer can complete an answer-only plan, but it cannot prove an
        # external side effect. Consequential plans require observations.
        consequential = any(
            step.kind in {"write", "workflow", "agent_delegation"} for step in plan.steps
        )
        plan = mark_plan_terminal(plan, "verification_inconclusive" if consequential else "completed")
    else:
        plan = mark_plan_terminal(plan, "failed")
    plan.execution_strategy = "REACT"
    if plan.source == "multi_source_diagnostic":
        from app.services.multi_source_diagnostic import conclude_diagnostic

        verdict = conclude_diagnostic(plan, runtime.observations)
        plan.replan_reason = str(verdict.get("status") or "")
        runtime.plan = plan
    return plan, runtime.observations


def execution_plan_patch_from_react_runtime(
    runtime: ReactPlanRuntime,
    *,
    react_status: str,
    answer: str = "",
) -> dict[str, Any]:
    plan, observations = finalize_react_execution_plan(
        runtime,
        react_status=react_status,
        answer=answer,
    )
    from app.services.execution_plan_service import execution_plan_patch, observations_patch

    patch: dict[str, Any] = {**execution_plan_patch(plan), **observations_patch(observations)}
    patch["react_execution_plan_id"] = plan.plan_id
    if plan.source == "multi_source_diagnostic":
        from app.services.multi_source_diagnostic import conclude_diagnostic

        verdict = conclude_diagnostic(plan, observations)
        patch["diagnostic_conclusion"] = verdict
        # A successful evidence read is not evidence of causation. The
        # deterministic verdict is the authoritative answer, even when it
        # includes observations. The model draft may contain unsupported
        # counts, hypotheses or causal claims and must not replace it.
        patch["diagnostic_answer"] = verdict.get("message")
    return patch
