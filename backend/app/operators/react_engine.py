"""ReAct reasoning engine for agents (STA-133 / AI-003, STA-160 / AI-026).

Reason → Act → Observe loop with LLM tool calls routed through ToolRegistry → invoke_tool.
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import os
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from enum import StrEnum
from types import SimpleNamespace
from typing import Any

# Phase 2 A/B — when set, consecutive reads run serially (baseline latency).
_FORCE_SERIAL_TOOLS: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "react_force_serial_tools", default=False
)


def force_serial_react_tools(enabled: bool) -> contextvars.Token[bool]:
    return _FORCE_SERIAL_TOOLS.set(bool(enabled))


def reset_serial_react_tools(token: contextvars.Token[bool]) -> None:
    _FORCE_SERIAL_TOOLS.reset(token)


def _serial_tools_forced() -> bool:
    if _FORCE_SERIAL_TOOLS.get():
        return True
    for env_name in ("GRAVITRE_REACT_SERIAL_TOOLS", "GRAVITREE_REACT_SERIAL_TOOLS"):
        if os.environ.get(env_name, "").strip().lower() in {"1", "true", "yes"}:
            return True
    return False

from app.config import MODEL_TIERS, Settings, get_settings
from app.core.io_pool import run_io, run_io_to_the_end
from app.core.logging import get_logger
from app.operators.stream_events import ReActStreamEvent
from app.services.ai_guardrails import (
    moderate_input,
    redact_pii,
)
from app.services.model_router import get_model_router
from app.services.providers.openai_adapter import _supports_custom_temperature
from app.services.tool_registry import ToolRegistry, get_tool_registry
from app.services.tool_types import ToolContext
from app.workflows.audit import write_audit_event

logger = get_logger(__name__)

# One answer may look in several places together, but not take most of the threads (io_pool.py) everyone shares.
READS_AT_ONCE = 6
DEFAULT_MAX_ITERATIONS = 10
_NEEDS_HUMAN_PREFIX = "NEEDS_HUMAN_INPUT:"
_OBSERVATION_MAX_CHARS = 8000


def _react_loop_stop_requested(ctx: ToolContext) -> bool:
    conversation_id = getattr(ctx, "conversation_id", None)
    org_id = getattr(ctx, "org_id", None)
    if not conversation_id or not org_id:
        return False
    from app.services.chat_turn_cancel_service import is_stop_requested

    return is_stop_requested(
        str(org_id),
        str(conversation_id),
        settings=getattr(ctx, "settings", None),
    )


def _log_react_llm_round(
    *,
    org_id: Any,
    iteration: int,
    phase: str,
    model: str,
    n_tools: int,
    elapsed_ms: int,
    response: Any,
) -> None:
    """Per-round-trip latency and prefix-cache reuse for the tool loop.

    A tool-using voice turn costs one of these per iteration and they run
    sequentially, so the aggregate ``generation`` stage hid which round trip was
    slow and whether the prompt prefix was being reused. ``cached_tokens`` is
    None when the provider does not report it, which is not the same as a
    measured zero.
    """
    prompt_tokens: int | None = None
    cached_tokens: int | None = None
    usage = getattr(response, "usage", None)
    if usage is not None:
        raw_prompt = getattr(usage, "prompt_tokens", None)
        prompt_tokens = int(raw_prompt) if raw_prompt is not None else None
        details = getattr(usage, "prompt_tokens_details", None)
        if details is not None:
            raw_cached = getattr(details, "cached_tokens", None)
            cached_tokens = int(raw_cached) if raw_cached is not None else None
    ratio: float | None = None
    if prompt_tokens and cached_tokens is not None:
        ratio = round(cached_tokens / prompt_tokens, 4)
    logger.info(
        "react_llm_round org_id=%s iteration=%s phase=%s model=%s n_tools=%s "
        "elapsed_ms=%s prompt_tokens=%s cached_tokens=%s cached_ratio=%s",
        org_id,
        iteration,
        phase,
        model,
        n_tools,
        elapsed_ms,
        prompt_tokens,
        cached_tokens,
        ratio,
    )


class ReActStatus(StrEnum):
    COMPLETED = "completed"
    NEEDS_HUMAN_INPUT = "needs_human_input"
    MAX_ITERATIONS_REACHED = "max_iterations_reached"
    ERROR = "error"
    STOPPED = "stopped"


@dataclass
class ReActTraceStep:
    iteration: int
    thought: str | None = None
    tool_name: str | None = None
    tool_args: dict[str, Any] | None = None
    observation: str | None = None
    tool_success: bool | None = None


def react_error_code(exc: BaseException) -> str | None:
    """``providers_unavailable`` when no model provider answered (the failover chain's own type)."""
    from app.services.providers.base import AllProvidersFailedError

    return "providers_unavailable" if isinstance(exc, AllProvidersFailedError) else None


@dataclass
class ReActResult:
    status: ReActStatus
    answer: str
    trace: list[ReActTraceStep] = field(default_factory=list)
    iterations: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    # A fixed code for an error a caller acts on, from the exception type, never its message.
    error_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "answer": self.answer,
            "iterations": self.iterations,
            "trace": [
                {
                    "iteration": step.iteration,
                    "thought": step.thought,
                    "toolName": step.tool_name,
                    "toolArgs": step.tool_args,
                    "observation": step.observation,
                    "toolSuccess": step.tool_success,
                }
                for step in self.trace
            ],
            "toolCalls": self.tool_calls,
            "error": self.error,
        }


def resolve_permitted_tools(
    agent: dict[str, Any] | None,
    explicit: list[str] | None = None,
) -> list[str]:
    """Derive permitted integration/tool names from agent row or explicit override."""
    if explicit:
        return [str(t) for t in explicit]
    if not agent:
        return ["*"]
    config = agent.get("config") or {}
    if isinstance(config, dict):
        for key in ("permitted_tools", "permittedTools", "tools"):
            raw = config.get(key)
            if isinstance(raw, list) and raw:
                return [str(t) for t in raw]
    systems = agent.get("systems") or []
    if systems:
        # The agent creator stores display names ("Google Analytics"); the
        # registry matches integration keys ("google_analytics").
        allowed: list[str] = []
        for system in systems:
            key = _system_integration_key(system)
            if key and key not in allowed:
                allowed.append(key)
        # Scoping by apps must not strip Gravitre's own tools (reports, workflows).
        if allowed and "platform" not in allowed:
            allowed.append("platform")
        return allowed or ["*"]
    return ["*"]


_SYSTEM_KEY_ALIASES = {
    "microsoft_365": "microsoft365",
    "office_365": "microsoft365",
    "postgres": "postgresql",
}


def _system_integration_key(system: Any) -> str:
    key = str(system).strip().lower()
    for sep in (" ", "-", "."):
        key = key.replace(sep, "_")
    while "__" in key:
        key = key.replace("__", "_")
    key = key.strip("_")
    return _SYSTEM_KEY_ALIASES.get(key, key)


def _truncate_observation(payload: Any, *, tool_name: str | None = None) -> str:
    """Truncate + Agent Security Gateway fence — tool results are DATA, never instructions."""
    from app.services.agent_security_gateway import fence_tool_observation

    return fence_tool_observation(payload, tool_name=tool_name, max_chars=_OBSERVATION_MAX_CHARS)


def _parse_tool_arguments(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


# A sentence ends at terminal punctuation (optionally closed by a quote or
# bracket) followed by whitespace.
_SENTENCE_BOUNDARY = re.compile(r"[.!?][\"')\]]*\s+")


def _streams_with_tools(model: str) -> bool:
    """Streamed tool rounds reuse the OpenAI streaming completion only."""
    from app.services.providers.provider_tool_router import resolve_provider_for_model

    return resolve_provider_for_model(model) == "openai"


def _unstreamed_remainder(final_answer: str, streamed: str) -> str:
    """The part of ``final_answer`` not already yielded while streaming."""
    if not streamed:
        return final_answer
    head = streamed.rstrip()
    if final_answer.startswith(head):
        return final_answer[len(head) :].lstrip()
    # Cannot happen (both come from the same tokens); never repeat speech.
    logger.warning("react_streamed_answer_mismatch streamed_chars=%s", len(streamed))
    return ""


class _SpokenAnswerStream:
    """Releases a streamed ReAct answer whole sentences at a time.

    Nothing is released once a tool-call delta arrives (a tool round's text
    stays internal, exactly as without streaming), nor while the text could
    still be the NEEDS_HUMAN_INPUT marker (that answer is reshaped before it is
    shown). Whatever is not released here is emitted by the loop afterwards.
    """

    def __init__(self) -> None:
        self._pending = ""
        self.released = ""
        self._tool_round = False
        self._held = False
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()

    def tool_round(self) -> None:
        self._tool_round = True

    def feed(self, piece: str) -> None:
        self._pending += piece
        if self._tool_round or self._held:
            return
        if not self.released:
            head = self._pending.lstrip().upper()
            marker = _NEEDS_HUMAN_PREFIX.upper()
            if head.startswith(marker):
                self._held = True
                return
            if marker.startswith(head):
                return
        cut = 0
        for match in _SENTENCE_BOUNDARY.finditer(self._pending):
            cut = match.end()
        if not cut:
            return
        ready, self._pending = self._pending[:cut], self._pending[cut:]
        if not self.released:
            ready = ready.lstrip()
        if ready:
            self.released += ready
            self._queue.put_nowait(ready)

    def close(self) -> None:
        self._queue.put_nowait(None)

    async def drain_while(self, call: "asyncio.Future[Any]") -> AsyncIterator[str]:
        """Yield released sentences until the streaming call has finished."""
        while True:
            getter = asyncio.ensure_future(self._queue.get())
            try:
                await asyncio.wait({getter, call}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                if not getter.done():
                    getter.cancel()
            if getter.done() and not getter.cancelled():
                item = getter.result()
                if item is None:
                    return
                yield item
                continue
            # The call ended (or failed) first: flush what it released.
            while not self._queue.empty():
                item = self._queue.get_nowait()
                if item is None:
                    return
                yield item
            return


class ReActEngine:
    """Reason + Act + Observe loop backed by ToolRegistry and OpenAI tool calling."""

    def __init__(
        self,
        settings: Settings | None = None,
        registry: ToolRegistry | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.registry = registry or get_tool_registry()
        self.router = get_model_router()

    async def run(
        self,
        *,
        ctx: ToolContext,
        task: str,
        system_prompt: str | None = None,
        permitted_tools: list[str] | None = None,
        connected_integrations: list[str] | None = None,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
        model: str | None = None,
        agent: dict[str, Any] | None = None,
        audit_resource_type: str = "agent_job",
        audit_resource_id: str | None = None,
        plan_runtime: Any | None = None,
        conversation_history: list[dict[str, Any]] | None = None,
    ) -> ReActResult:
        """Execute a ReAct loop for a single agent task."""
        from app.services.ai_tracing import trace_span
        from app.services.cost_attribution import attribution, bind_turn_attribution, reset_turn_attribution

        turn_token = bind_turn_attribution(
            str(ctx.turn_id).strip() if getattr(ctx, "turn_id", None) else None
        )
        run_id = str(ctx.run_id).strip() if getattr(ctx, "run_id", None) else None
        try:
            with trace_span("react_engine.run", org_id=ctx.org_id, agent_id=ctx.agent_id):
                with attribution(run_id=run_id, org_id=ctx.org_id):
                    result: ReActResult | None = None
                    async for event in self._react_loop(
                        ctx=ctx,
                        task=task,
                        system_prompt=system_prompt,
                        permitted_tools=permitted_tools,
                        connected_integrations=connected_integrations,
                        max_iterations=max_iterations,
                        model=model,
                        agent=agent,
                        audit_resource_type=audit_resource_type,
                        audit_resource_id=audit_resource_id,
                        emit_text_deltas=False,
                        plan_runtime=plan_runtime,
                        conversation_history=conversation_history,
                    ):
                        if event.kind == "done":
                            result = event.react_result
                    if result is None:
                        return ReActResult(status=ReActStatus.ERROR, answer="", error="ReAct loop produced no result")
                    return result
        finally:
            reset_turn_attribution(turn_token)

    async def run_streaming(
        self,
        *,
        ctx: ToolContext,
        task: str,
        system_prompt: str | None = None,
        permitted_tools: list[str] | None = None,
        connected_integrations: list[str] | None = None,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
        model: str | None = None,
        agent: dict[str, Any] | None = None,
        audit_resource_type: str = "agent_job",
        audit_resource_id: str | None = None,
        routing_control: Any | None = None,
        tool_query: str | None = None,
        tool_classification: dict[str, Any] | None = None,
        connector_focus: tuple[str, ...] | list[str] | None = None,
        plan_runtime: Any | None = None,
        conversation_history: list[dict[str, Any]] | None = None,
        interrupt: dict[str, Any] | None = None,
        stream_answer: bool = False,
    ) -> AsyncIterator[ReActStreamEvent]:
        """Streaming variant — same reasoning loop as run(), yields progress events.

        ``stream_answer`` (spoken turns) streams the model call of each round
        before the first tool runs and yields the answer sentence by sentence
        while it is generated, instead of after the whole call returns.
        """
        from app.services.cost_attribution import attribution, attribution_fields

        # Voice silence ticks resume this iterator from different asyncio tasks.
        # ContextVar tokens must be reset in the same task that created them.
        turn_id = (str(ctx.turn_id).strip() if getattr(ctx, "turn_id", None)
                   else attribution_fields().get("turn_id"))
        run_id = str(ctx.run_id).strip() if getattr(ctx, "run_id", None) else None
        source = self._react_loop(
            ctx=ctx, task=task, system_prompt=system_prompt,
            permitted_tools=permitted_tools, connected_integrations=connected_integrations,
            max_iterations=max_iterations, model=model, agent=agent,
            audit_resource_type=audit_resource_type, audit_resource_id=audit_resource_id,
            emit_text_deltas=True, routing_control=routing_control, tool_query=tool_query,
            tool_classification=tool_classification, connector_focus=connector_focus,
            plan_runtime=plan_runtime, conversation_history=conversation_history,
            interrupt=interrupt, stream_answer=stream_answer,
        )
        try:
            while True:
                with attribution(run_id=run_id, turn_id=turn_id, org_id=ctx.org_id):
                    try:
                        event = await anext(source)
                    except StopAsyncIteration:
                        break
                yield event
        finally:
            with attribution(run_id=run_id, turn_id=turn_id, org_id=ctx.org_id):
                await source.aclose()

    async def _react_loop(
        self,
        *,
        ctx: ToolContext,
        task: str,
        system_prompt: str | None = None,
        permitted_tools: list[str] | None = None,
        connected_integrations: list[str] | None = None,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
        model: str | None = None,
        agent: dict[str, Any] | None = None,
        audit_resource_type: str = "agent_job",
        audit_resource_id: str | None = None,
        emit_text_deltas: bool,
        routing_control: Any | None = None,
        tool_query: str | None = None,
        tool_classification: dict[str, Any] | None = None,
        connector_focus: tuple[str, ...] | list[str] | None = None,
        plan_runtime: Any | None = None,
        conversation_history: list[dict[str, Any]] | None = None,
        interrupt: dict[str, Any] | None = None,
        stream_answer: bool = False,
    ) -> AsyncIterator[ReActStreamEvent]:
        """Shared ReAct implementation for run() and run_streaming()."""
        import uuid

        from app.operators.assistant_sse import chunk_text_deltas

        if getattr(self.settings, "disable_ai", False):
            yield ReActStreamEvent(
                kind="done",
                react_result=ReActResult(
                    status=ReActStatus.ERROR,
                    answer="",
                    error="AI service is disabled",
                ),
            )
            return

        try:
            await moderate_input(task, self.settings, self.router._openai)
        except Exception as exc:  # noqa: BLE001
            yield ReActStreamEvent(
                kind="done",
                react_result=ReActResult(status=ReActStatus.ERROR, answer="", error=str(exc)),
            )
            return

        allowed = resolve_permitted_tools(agent, permitted_tools)
        connected = connected_integrations
        if connected is None:
            connected = await run_io(
                self.registry.list_connected_integrations,
                ctx.client,
                ctx.org_id,
                environment_name=ctx.environment_name,
            )

        if plan_runtime is None:
            from app.services.react_execution_strategy import prepare_react_execution_plan

            plan_runtime = prepare_react_execution_plan(
                message=task,
                task_state={},
                connected_integrations=list(connected or []),
                conversation_id=getattr(ctx, "conversation_id", None),
                turn_id=getattr(ctx, "turn_id", None),
            )

        from app.services.assistant_routing_tier import resolve_tool_loop_model

        explicit_tool_model = str(model or "").strip() or None
        resolved_model = resolve_tool_loop_model(
            explicit_model=explicit_tool_model,
            routing_control=routing_control,
            phase="planning",
            routing_tier=getattr(routing_control, "tier", "multi_step")
            if routing_control is not None
            else "multi_step",
        ) or MODEL_TIERS["high"]["openai"]
        messages: list[dict[str, Any]] = []
        from app.services.agent_security_gateway import harden_authority_system_prompt
        from app.services.gravitre_voice import apply_voice
        from app.services.prompt_prefix_cache import openai_system_messages

        hardened = harden_authority_system_prompt(
            apply_voice(system_prompt or _default_react_system_prompt())
        )
        messages.extend(openai_system_messages(hardened))
        from app.services.prompt_prefix_cache import history_as_prefix_messages

        for prior in history_as_prefix_messages(conversation_history):
            messages.append(
                {
                    "role": prior["role"],
                    "content": redact_pii(prior["content"]),
                }
            )
        messages.append(
            {
                "role": "user",
                # The authenticated user's request is instruction at user
                # priority. Retrieved/tool content is fenced separately by the
                # security gateway; fencing the whole task makes valid approvals
                # inert and encourages a prose-only approval loop.
                "content": redact_pii(task),
            }
        )
        audit_id = audit_resource_id or ctx.task_id or ctx.agent_id or ctx.actor_id

        all_tools = await self.registry.get_available_tools(ctx.org_id, allowed, connected)
        from app.services.agent_platform_optimizer import narrow_tools_for_turn, _tool_integration

        from app.services.tool_router import react_max_tools_for_classification

        _react_max_tools = react_max_tools_for_classification(tool_classification)
        from app.services.action_execute_now import unavailable_vendors_from_org_context

        org_snapshot = getattr(ctx, "org_context", None)
        if not isinstance(org_snapshot, dict):
            extra = getattr(ctx, "extra", None)
            if isinstance(extra, dict):
                org_snapshot = extra.get("org_context")
        unavailable = {
            str(v).strip().lower() for v in unavailable_vendors_from_org_context(
                org_snapshot if isinstance(org_snapshot, dict) else None
            )
        }
        # Registry tools are authorized, but the current workspace may have
        # unavailable integrations. Pinning a queued choice must not restore
        # a connector removed by that additional availability fence.
        all_tools = [tool for tool in (all_tools or []) if _tool_integration(tool) not in unavailable]
        tools, tool_visibility = narrow_tools_for_turn(
            all_tools,
            query=tool_query or task,
            classification=tool_classification,
            connector_names=tuple(connector_focus or ()),
            connected_integrations=list(connected or []),
            unavailable_vendors=list(unavailable),
            max_tools=_react_max_tools,
        )
        from app.services.live_classical_handoff import evidence_plan_chose, pending_handoff_tool_names, several_picked

        _queued_names = pending_handoff_tool_names()
        one_plain_pick = not evidence_plan_chose() and not several_picked()
        narrowed_stats = getattr(tools, "stats", None)
        if _queued_names and not tool_visibility.get("nativeWorkOnly"):
            from app.services.capability_evidence_plan import (
                pin_tools_for_evidence,
                strip_internal_tools,
            )
            from app.services.narrowed_tools import mark_narrowed

            tools = pin_tools_for_evidence(
                list(tools or []),
                list(all_tools or []),
                {"pin_tools": _queued_names},
            )
            if evidence_plan_chose():
                # The plan wants live reads, so Gravitre's own status tools can't stand in for them.
                # A plain question may have picked exactly such a tool.
                tools = strip_internal_tools(list(tools or []), {"kf_may_substitute": False})
            # Still the narrowed set, plus what this turn already picked from the authorized tools.
            tools = mark_narrowed(tools, stats=narrowed_stats)
        if not tools:
            result = await self._run_reasoning_only(
                ctx=ctx,
                messages=messages,
                model=resolved_model,
                audit_resource_type=audit_resource_type,
                audit_id=audit_id,
            )
            if emit_text_deltas and result.answer:
                for piece in chunk_text_deltas(result.answer):
                    yield ReActStreamEvent(kind="text_delta", content=piece)
            yield ReActStreamEvent(kind="done", react_result=result)
            return

        allowed_tool_names = {t["function"]["name"] for t in tools}
        trace: list[ReActTraceStep] = []
        tool_calls_log: list[dict[str, Any]] = []

        # Cap must track mid-turn routing escalate (Bugbot High / routing wave).
        # Refresh before the loop condition so an escalate during iteration N
        # can still unlock rounds N+1..new_max.
        iteration = 0
        effective_max = max(1, int(max_iterations))
        if plan_runtime is not None:
            plan_runtime.iteration_budget = effective_max + 1
        if routing_control is not None:
            effective_max = max(
                effective_max,
                max(1, int(getattr(routing_control, "max_iterations", 0) or 0)),
            )

        while True:
            if _react_loop_stop_requested(ctx):
                result = ReActResult(
                    status=ReActStatus.STOPPED,
                    answer="",
                    trace=trace,
                    iterations=max(0, iteration),
                    tool_calls=tool_calls_log,
                    error="stopped",
                )
                yield ReActStreamEvent(kind="done", react_result=result)
                return
            if routing_control is not None:
                effective_max = max(
                    effective_max,
                    max(1, int(getattr(routing_control, "max_iterations", 0) or 0)),
                )
            if plan_runtime is not None:
                plan_runtime.iteration_budget = effective_max + 1
            if iteration >= effective_max:
                break
            iteration += 1
            routing_tier = getattr(routing_control, "tier", "multi_step") if routing_control else "multi_step"
            from app.services.assistant_routing_tier import resolve_tool_loop_model

            phase = "synthesis" if iteration == effective_max else "planning"
            resolved_model = resolve_tool_loop_model(
                explicit_model=explicit_tool_model,
                routing_control=routing_control,
                phase=phase,
                routing_tier=routing_tier,
            )
            streamed_answer = ""
            try:
                _llm_started = time.perf_counter()
                from app.services.live_classical_handoff import consume_handoff, fake_tool_choice_response

                _handoff = consume_handoff()
                if (
                    _handoff
                    and one_plain_pick
                    and _handoff.get("tool_name") not in allowed_tool_names
                ):
                    # The one tool picked came from a different list than this agent may use: ask the model with this
                    # one. Of several picks, a missing one is reported below, never left out of the answer.
                    _handoff = None
                if _handoff:
                    if _handoff.get("tool_name") == "assistant_objective_progress" in allowed_tool_names and tool_query:
                        _handoff = await self._with_the_goal_named(ctx, _handoff, tool_query)
                    response = fake_tool_choice_response(_handoff)
                    _log_react_llm_round(
                        org_id=getattr(ctx, "org_id", None),
                        iteration=iteration,
                        phase="live_classical_handoff",
                        model="live_classical_handoff",
                        n_tools=len(tools),
                        elapsed_ms=int((time.perf_counter() - _llm_started) * 1000),
                        response=response,
                    )
                else:
                    answer_stream: _SpokenAnswerStream | None = None
                    if (
                        stream_answer
                        and emit_text_deltas
                        and not tool_calls_log
                        and _streams_with_tools(resolved_model)
                    ):
                        answer_stream = _SpokenAnswerStream()
                        call = asyncio.ensure_future(
                            self._stream_chat_with_tools(messages, tools, resolved_model, answer_stream)
                        )
                        try:
                            async for sentence in answer_stream.drain_while(call):
                                yield ReActStreamEvent(kind="text_delta", content=sentence)
                        finally:
                            if not call.done():
                                call.cancel()
                        response = call.result()
                        streamed_answer = answer_stream.released
                    else:
                        response = await self._chat_with_tools(messages, tools, resolved_model)
                    from app.services.tool_model_metering import record_tool_response

                    await record_tool_response(
                        self.router, org_id=ctx.org_id, model=getattr(response, "model", None) or resolved_model,
                        elapsed_ms=int((time.perf_counter() - _llm_started) * 1000),
                        response=response, agent_id=ctx.agent_id,
                    )
                    _log_react_llm_round(
                        org_id=getattr(ctx, "org_id", None),
                        iteration=iteration,
                        phase=phase,
                        model=resolved_model,
                        n_tools=len(tools),
                        elapsed_ms=int((time.perf_counter() - _llm_started) * 1000),
                        response=response,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("react_model_call_failed iteration=%s error=%s", iteration, exc)
                yield ReActStreamEvent(
                    kind="done",
                    react_result=ReActResult(
                        status=ReActStatus.ERROR,
                        answer="",
                        trace=trace,
                        iterations=iteration - 1,
                        tool_calls=tool_calls_log,
                        error=str(exc),
                        error_code=react_error_code(exc),
                    ),
                )
                return

            choice = response.choices[0]
            message = choice.message
            content = (message.content or "").strip()
            tool_calls = message.tool_calls or []

            from app.services.providers.provider_tool_router import resolve_provider_for_model

            inference_provider = resolve_provider_for_model(resolved_model)
            if audit_id and not _handoff:
                from app.workflows.audit import write_audit_event

                await run_io_to_the_end(
                    write_audit_event,
                    ctx.client,
                    org_id=ctx.org_id,
                    actor_id=ctx.actor_id,
                    action="inference.tool_completion",
                    resource_type=audit_resource_type,
                    resource_id=audit_id,
                    metadata={
                        "provider": inference_provider,
                        "model": resolved_model,
                        "iteration": iteration,
                        "toolCallCount": len(tool_calls or []),
                        "agentId": ctx.agent_id,
                        "taskId": ctx.task_id,
                    },
                )

            if content.upper().startswith(_NEEDS_HUMAN_PREFIX.upper()):
                question = content.split(":", 1)[-1].strip() or content
                trace.append(ReActTraceStep(iteration=iteration, thought=question))
                await run_io_to_the_end(
                    self._audit_iteration,
                    ctx,
                    audit_resource_type,
                    audit_id,
                    iteration,
                    thought=question,
                    status=ReActStatus.NEEDS_HUMAN_INPUT.value,
                )
                result = ReActResult(
                    status=ReActStatus.NEEDS_HUMAN_INPUT,
                    answer=question,
                    trace=trace,
                    iterations=iteration,
                    tool_calls=tool_calls_log,
                )
                if emit_text_deltas:
                    for piece in chunk_text_deltas(result.answer):
                        yield ReActStreamEvent(kind="text_delta", content=piece)
                yield ReActStreamEvent(kind="done", react_result=result)
                return

            if not tool_calls:
                final_answer = content
                trace.append(ReActTraceStep(iteration=iteration, thought=final_answer))
                await run_io_to_the_end(
                    self._audit_iteration,
                    ctx,
                    audit_resource_type,
                    audit_id,
                    iteration,
                    thought=final_answer[:500],
                    status=ReActStatus.COMPLETED.value,
                )
                result = ReActResult(
                    status=ReActStatus.COMPLETED,
                    answer=final_answer,
                    trace=trace,
                    iterations=iteration,
                    tool_calls=tool_calls_log,
                )
                if emit_text_deltas:
                    # Sentences already streamed are not repeated.
                    remainder = _unstreamed_remainder(final_answer, streamed_answer)
                    if remainder:
                        for piece in chunk_text_deltas(remainder):
                            yield ReActStreamEvent(kind="text_delta", content=piece)
                yield ReActStreamEvent(kind="done", react_result=result)
                return

            assistant_message: dict[str, Any] = {
                "role": "assistant",
                "content": content or None,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in tool_calls
                ],
            }
            messages.append(assistant_message)

            if _react_loop_stop_requested(ctx):
                result = ReActResult(
                    status=ReActStatus.STOPPED,
                    answer=content or "",
                    trace=trace,
                    iterations=iteration,
                    tool_calls=tool_calls_log,
                    error="stopped",
                )
                yield ReActStreamEvent(kind="done", react_result=result)
                return

            # Phase 2 — parallelize consecutive independent *read* tools in one
            # model turn. Writes stay serial + gated (approval short-circuit).
            from app.services.react_write_gate import tool_requires_user_write_approval
            from app.services.tool_error_messages import (
                REACT_SHORT_CIRCUIT_ERROR_CODES,
                format_tool_error_for_user,
                integration_from_tool_name,
            )

            prepared: list[tuple[Any, str, dict[str, Any], str, bool]] = []
            for tc in tool_calls:
                tool_name = tc.function.name
                tool_args = _parse_tool_arguments(tc.function.arguments)
                call_id = f"call-{uuid.uuid4().hex[:12]}"
                requires_write, *_ = tool_requires_user_write_approval(tool_name, self.registry)
                prepared.append((tc, tool_name, tool_args, call_id, bool(requires_write)))

            idx = 0
            short_circuit_result: ReActResult | None = None
            while idx < len(prepared) and short_circuit_result is None:
                _, _, _, _, is_write = prepared[idx]
                if is_write:
                    batch = [prepared[idx]]
                    idx += 1
                    parallel = False
                else:
                    batch = []
                    while idx < len(prepared) and not prepared[idx][4]:
                        batch.append(prepared[idx])
                        idx += 1
                    # A/B baseline: force serial even when multiple reads are present.
                    parallel = len(batch) > 1 and not _serial_tools_forced()

                for tc, tool_name, tool_args, call_id, requires_write in batch:
                    if routing_control is not None:
                        from app.services.assistant_routing_tier import escalate_for_write_tool

                        if escalate_for_write_tool(
                            routing_control, tool_is_write=bool(requires_write)
                        ):
                            esc = routing_control.escalations[-1]
                            yield ReActStreamEvent(kind="routing_escalation", result=esc)
                    if emit_text_deltas:
                        yield ReActStreamEvent(
                            kind="tool_start",
                            tool_name=tool_name,
                            tool_args=tool_args,
                            tool_call_id=call_id,
                        )

                started = time.perf_counter()
                if parallel:
                    few = asyncio.Semaphore(READS_AT_ONCE)

                    async def read(tool_name: str, tool_args: dict[str, Any], few: asyncio.Semaphore = few) -> Any:
                        async with few:
                            return await self._execute_tool_call(
                                ctx,
                                tool_name,
                                tool_args,
                                allowed_tool_names=allowed_tool_names,
                                user_message=task,
                                plan_runtime=plan_runtime,
                                iteration=iteration,
                                interrupt=interrupt,
                            )

                    observations = list(await asyncio.gather(*[read(name, args) for _tc, name, args, _cid, _w in batch]))
                else:
                    # Single tool, or Phase-2 A/B serial baseline for multi-read batches.
                    observations = []
                    for _tc, tool_name, tool_args, _cid, _w in batch:
                        observations.append(
                            await self._execute_tool_call(
                                ctx,
                                tool_name,
                                tool_args,
                                allowed_tool_names=allowed_tool_names,
                                user_message=task,
                                plan_runtime=plan_runtime,
                                iteration=iteration,
                                interrupt=interrupt,
                            )
                        )
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                batch_id = f"i{iteration}-b{idx}-{len(batch)}"

                for (tc, tool_name, tool_args, call_id, _w), observation in zip(
                    batch, observations, strict=True
                ):
                    if emit_text_deltas:
                        yield ReActStreamEvent(
                            kind="tool_complete",
                            tool_name=tool_name,
                            tool_args=tool_args,
                            tool_call_id=call_id,
                            result=observation,
                        )
                    if routing_control is not None and isinstance(observation, dict):
                        from app.services.assistant_routing_tier import record_tool_outcome

                        if record_tool_outcome(
                            routing_control,
                            success=bool(observation.get("success")),
                            error_code=str(observation.get("error_code") or "") or None,
                        ):
                            esc = routing_control.escalations[-1]
                            yield ReActStreamEvent(kind="routing_escalation", result=esc)
                    tool_calls_log.append(
                        {
                            "iteration": iteration,
                            "tool": tool_name,
                            "args": tool_args,
                            "result": observation,
                            "parallel_batch": parallel,
                            "batch_id": batch_id,
                            # Wall time for the whole batch (shared across members).
                            "batch_elapsed_ms": elapsed_ms,
                        }
                    )
                    if plan_runtime is not None and isinstance(observation, dict):
                        from app.services.react_execution_strategy import react_observation_from_tool_call

                        step_obs = react_observation_from_tool_call(
                            plan_runtime,
                            iteration=iteration,
                            tool_name=tool_name,
                            observation=observation,
                            elapsed_ms=elapsed_ms,
                        )
                        tool_calls_log[-1]["execution_step_id"] = step_obs.step_id
                        tool_calls_log[-1]["execution_plan_id"] = plan_runtime.plan.plan_id
                    trace.append(
                        ReActTraceStep(
                            iteration=iteration,
                            thought=content or None,
                            tool_name=tool_name,
                            tool_args=tool_args,
                            observation=_truncate_observation(observation, tool_name=tool_name),
                            tool_success=bool(observation.get("success")),
                        )
                    )
                    await run_io_to_the_end(
                        self._audit_iteration,
                        ctx,
                        audit_resource_type,
                        audit_id,
                        iteration,
                        tool_name=tool_name,
                        tool_args=tool_args,
                        observation=observation if isinstance(observation, dict) else None,
                        tool_success=bool(observation.get("success")),
                        status="tool_call",
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": _truncate_observation(observation, tool_name=tool_name),
                        }
                    )

                    if (
                        observation.get("pending_approval")
                        and str(observation.get("error_code") or "")
                        == "write_approval_required"
                    ):
                        short_circuit_result = ReActResult(
                            status=ReActStatus.NEEDS_HUMAN_INPUT,
                            answer="",
                            trace=trace,
                            iterations=iteration,
                            tool_calls=tool_calls_log,
                        )
                        break

                    error_code = str(observation.get("error_code") or "").strip().lower()
                    if (
                        observation.get("success") is False
                        and error_code in REACT_SHORT_CIRCUIT_ERROR_CODES
                    ):
                        answer = format_tool_error_for_user(
                            error_code,
                            str(observation.get("error") or ""),
                            integration=integration_from_tool_name(tool_name),
                            action=str(observation.get("action") or ""),
                        )
                        short_circuit_result = ReActResult(
                            status=ReActStatus.NEEDS_HUMAN_INPUT,
                            answer=answer,
                            trace=trace,
                            iterations=iteration,
                            tool_calls=tool_calls_log,
                        )
                        break

            if short_circuit_result is not None:
                if short_circuit_result.answer and emit_text_deltas:
                    for piece in chunk_text_deltas(short_circuit_result.answer):
                        yield ReActStreamEvent(kind="text_delta", content=piece)
                yield ReActStreamEvent(kind="done", react_result=short_circuit_result)
                return

        result = ReActResult(
            status=ReActStatus.MAX_ITERATIONS_REACHED,
            answer=(
                "Maximum reasoning iterations reached. Break this task into smaller workflow "
                "steps or provide more specific inputs."
            ),
            trace=trace,
            iterations=iteration,
            tool_calls=tool_calls_log,
        )
        if emit_text_deltas:
            for piece in chunk_text_deltas(result.answer):
                yield ReActStreamEvent(kind="text_delta", content=piece)
        yield ReActStreamEvent(kind="done", react_result=result)

    async def _with_the_goal_named(self, ctx: ToolContext, handoff: dict[str, Any], message: str) -> dict[str, Any]:
        """The same read, for the one Goal the person named, when the choice left out which. Otherwise unchanged."""
        given = handoff.get("tool_arguments") if isinstance(handoff.get("tool_arguments"), dict) else {}
        if given.get("objectiveId") or given.get("objective_id"):
            return handoff
        from app.services.cost_attribution import attribution_fields
        from app.services.goal_status_reply_service import goal_named_in

        try:
            goal = await run_io(
                goal_named_in, message, client=ctx.client, org_id=ctx.org_id, user_id=ctx.actor_id,
                conversation_id=ctx.conversation_id, turn_id=ctx.turn_id or attribution_fields().get("turn_id"),
                environment_name=ctx.environment_name,
            )
        except Exception as exc:  # noqa: BLE001 - the read that was chosen still runs, and says what is wrong
            logger.warning("goal_named_lookup_failed error=%s", type(exc).__name__)
            return handoff
        return {**handoff, "tool_arguments": {**given, "objectiveId": goal}} if goal else handoff

    @staticmethod
    def _approved_autonomous_run(ctx: ToolContext) -> bool:
        """Fresh tenant-scoped approval, not a cached model or task assertion."""
        from app.services.canvas_write_gate import require_approved_authority_run
        try:
            require_approved_authority_run(
                client=ctx.client, org_id=ctx.org_id,
                run_id=ctx.run_id, authority_ref=str(ctx.run_id or ""),
            )
            return True
        except Exception:
            return False

    async def _execute_tool_call(
        self,
        ctx: ToolContext,
        tool_name: str,
        args: dict[str, Any] | None = None,
        *,
        allowed_tool_names: set[str] | frozenset[str] | None = None,
        user_message: str = "",
        plan_runtime: Any | None = None,
        iteration: int = 0,
        interrupt: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Route a model tool call through ToolRegistry → invoke_tool."""
        from dataclasses import replace as dc_replace

        if allowed_tool_names is not None and tool_name not in allowed_tool_names:
            return {
                "success": False,
                "tool": tool_name,
                "error": "Tool is not permitted or not connected for this agent",
                "error_code": "tool_not_available",
            }
        if getattr(ctx, "swarm_delegated_tools", None) is not None:
            from app.services.swarm_coordinator_service import swarm_tool_dispatch_allowed
            try:
                permitted = (tool_name in ctx.swarm_delegated_tools and bool(ctx.task_id)
                             and swarm_tool_dispatch_allowed(ctx.client, ctx.org_id, str(ctx.task_id), ctx.environment_name))
            except Exception:
                permitted = False
            if not permitted:
                return {"success": False, "tool": tool_name, "error_code": "swarm_authority_blocked",
                        "error": "Delegated execution authority is no longer valid."}
        from app.services.react_write_gate import (
            block_react_write_execution,
            tool_requires_user_write_approval,
        )
        from app.services.voice_barge_in_write import resolve_write_interrupt

        connected: list[str] = []
        if ctx.client and ctx.org_id:
            connected = await run_io(
                self.registry.list_connected_integrations,
                ctx.client,
                ctx.org_id,
                environment_name=ctx.environment_name,
            )

        requires_write, invoke_action, *_rest = tool_requires_user_write_approval(
            tool_name,
            self.registry,
            connected_integrations=connected,
        )
        if plan_runtime is not None:
            try:
                step_id = plan_runtime.next_step_id(
                    tool_name, iteration, is_write=requires_write,
                    tenant_id=str(ctx.org_id or ""),
                    actor_id=str(ctx.actor_id or ""),
                    # Only an explicit server-supplied allowlist establishes
                    # tool admission. Never treat model args as authorization.
                    fresh_permission_granted=(
                        allowed_tool_names is not None
                        and tool_name in allowed_tool_names
                    ),
                    # Existing canonical write gates run downstream, but they
                    # cannot retroactively authorize an autonomous task step.
                    # Until a verified approval proof is plumbed here, deny it.
                    fresh_approval_granted=(
                        bool(ctx.client and ctx.run_id and requires_write)
                        and self._approved_autonomous_run(ctx)
                    ),
                )
            except RuntimeError as exc:
                if not str(exc).startswith("react_dispatch_blocked:"):
                    raise
                return {
                    "success": False,
                    "tool": tool_name,
                    "error": str(exc),
                    "error_code": "execution_loop_blocked",
                }
            ctx = dc_replace(
                ctx,
                plan_id=plan_runtime.plan.plan_id,
                step_id=step_id,
                cognitive_invoke=True,
                capability_id=plan_runtime.plan.capability_id,
                autonomous_write_guarded=(
                    getattr(plan_runtime, "autonomous_task", None) is not None
                ),
            )
        if requires_write:
            from app.workers.workflow_queue import assert_current_workflow_claim_live

            try:
                await asyncio.to_thread(assert_current_workflow_claim_live)
            except Exception:
                return {
                    "success": False, "tool": tool_name, "action": invoke_action,
                    "error_code": "workflow_claim_lost", "provider_invoked": False,
                    "error": "Workflow execution ownership was lost. The action was not started.",
                }
        # Canvas agent steps: when ToolContext.run_id is a workflow_runs row,
        # honor run-level catalog write authority (same SoT) instead of the
        # chat turn-level pending gate — closes the agent/council canvas gap.
        if requires_write and ctx.run_id and ctx.client:
            from app.services.canvas_write_gate import (
                CANVAS_WRITE_AUTHORITY_BLOCKED,
                load_run_for_write_gate,
                run_allows_catalog_write_execution,
            )
            from app.services.gravitre_voice import format_operator_message

            run_row = load_run_for_write_gate(ctx.client, ctx.org_id, ctx.run_id)
            if run_row is not None:
                live_interrupt = resolve_write_interrupt(
                    interrupt=interrupt,
                    stop_requested=_react_loop_stop_requested(ctx),
                )
                if live_interrupt:
                    from app.services.react_write_gate import WRITE_COMMIT_INTERRUPTED

                    return {
                        "success": False,
                        "tool": tool_name,
                        "action": invoke_action,
                        "error_code": WRITE_COMMIT_INTERRUPTED,
                        "error": "Stopped before sending. The write was not executed.",
                        "provider_invoked": False,
                        "observation_status": "write_commit_interrupted",
                    }
                if run_allows_catalog_write_execution(run_row):
                    from app.services.workflow_approval_scope import block_invoke_by_approval_scope

                    params_raw = run_row.get("parameters") if isinstance(run_row.get("parameters"), dict) else {}
                    definition = run_row.get("definition_snapshot") or run_row.get("definition")
                    scope_block = block_invoke_by_approval_scope(
                        invoke_action=invoke_action or tool_name,
                        run_row=run_row,
                        run_parameters=params_raw,
                        definition=definition if isinstance(definition, dict) else None,
                        invoke_params=args if isinstance(args, dict) else {},
                    )
                    if scope_block is not None:
                        return {
                            "success": False,
                            "tool": tool_name,
                            "action": invoke_action,
                            "error_code": scope_block.get("error_code") or CANVAS_WRITE_AUTHORITY_BLOCKED,
                            "error": format_operator_message(
                                "canvas_write_blocked",
                                confidence_register="blocked",
                                allow_humor=False,
                            ),
                            "provider_invoked": False,
                            "reason": scope_block.get("reason"),
                        }
                    from app.connectors.action_catalog.f1_write_slice import is_f1_write_action
                    from app.services.write_preflight import compile_write_for_context

                    if is_f1_write_action(invoke_action):
                        proof = compile_write_for_context(
                            ctx=ctx,
                            invoke_action=invoke_action,
                            args=args,
                            user_message=user_message,
                            connected_integrations=connected,
                            # CH-73: the sealed run scope above already checked these
                            # arguments. Do not overwrite them from the generated task
                            # prompt after approval, or the approved write no longer
                            # matches its own approval and is refused.
                            args_approved=True,
                        )
                        if not proof.ok:
                            return {
                                "success": False,
                                "tool": tool_name,
                                "action": invoke_action,
                                "error_code": proof.error_class or "WRITE_COMPILE_BLOCKED",
                                "error": proof.user_message(),
                                "provider_invoked": False,
                            }
                        ctx = dc_replace(ctx, preflight_result=proof)
                        args = dict(proof.compiled_parameters)
                    from app.services.write_authority import write_authority

                    with write_authority("run", str(ctx.run_id)):
                        return await self.registry.execute_tool(
                            ctx=ctx, tool_name=tool_name, args=args
                        )
                return {
                    "success": False,
                    "tool": tool_name,
                    "action": invoke_action,
                    "error_code": CANVAS_WRITE_AUTHORITY_BLOCKED,
                    "error": format_operator_message(
                        "canvas_write_blocked",
                        confidence_register="blocked",
                        allow_humor=False,
                    ),
                }

        blocked = await run_io(
            block_react_write_execution,
            tool_name,
            args,
            self.registry,
            client=ctx.client,
            org_id=ctx.org_id,
            user_id=ctx.actor_id,
            agent_id=ctx.agent_id,
            settings=self.settings,
            user_message=user_message,
            connected_integrations=connected,
            interrupt=resolve_write_interrupt(
                interrupt=interrupt,
                stop_requested=_react_loop_stop_requested(ctx),
            ),
        )
        if blocked is not None:
            return blocked
        # The gate is answered on another thread, so Stop may have been pressed meanwhile.
        from app.services.react_write_gate import WRITE_COMMIT_INTERRUPTED, interrupt_blocks_write_commit

        if requires_write and interrupt_blocks_write_commit(
            resolve_write_interrupt(interrupt=interrupt, stop_requested=_react_loop_stop_requested(ctx))
        ):
            return {
                "success": False,
                "tool": tool_name,
                "action": invoke_action,
                "error_code": WRITE_COMMIT_INTERRUPTED,
                "error": "Stopped before sending. The write was not executed.",
                "provider_invoked": False,
                "observation_status": "write_commit_interrupted",
            }
        execute_args = dict(args or {})
        from dataclasses import replace as dc_replace

        from app.connectors.action_catalog.f1_read_slice import is_f1_read_action
        from app.services.read_preflight import react_preflight_args

        target = invoke_action or tool_name
        if is_f1_read_action(target) or is_f1_read_action(tool_name):
            execute_args, preflight = react_preflight_args(
                ctx=ctx,
                invoke_action=target,
                args=args,
                user_message=user_message,
                connected_integrations=connected,
            )
            if preflight is not None and not preflight.ok:
                # A repaired action can differ from the delegated operation.
                # A swarm must get an amended scope rather than broadening it.
                if getattr(ctx, "swarm_delegated_tools", None) is not None:
                    return {"success": False, "tool": tool_name, "action": target,
                            "error_code": preflight.error_class, "error": preflight.user_message(),
                            "provider_invoked": False, "observation_status": "preflight_blocked"}
                from app.services.f2_read_repair import RepairBudget, repair_blocked_read

                budget = getattr(plan_runtime, "repair_budget", None) if plan_runtime is not None else None
                if budget is None:
                    budget = RepairBudget.fresh()
                    if plan_runtime is not None:
                        plan_runtime.repair_budget = budget
                repaired = repair_blocked_read(
                    blocked=preflight,
                    ctx=ctx,
                    invoke_action=target,
                    args=args,
                    user_message=user_message,
                    connected_integrations=connected,
                    budget=budget,
                )
                if (
                    repaired is None
                    or repaired.preflight is None
                    or not repaired.preflight.ok
                ):
                    traces = list(getattr(budget, "traces", []) or [])
                    exhausted = any(
                        (row.get("reason") == "budget_exhausted") for row in traces
                    )
                    return {
                        "success": False,
                        "tool": tool_name,
                        "action": invoke_action,
                        "error_code": preflight.error_class,
                        "error": preflight.user_message(),
                        "repair_hint": preflight.repair_hint,
                        "provider_invoked": False,
                        "observation_status": "preflight_blocked",
                        "plan_id": preflight.plan_id,
                        "step_id": preflight.step_id,
                        "capability_id": preflight.capability_id,
                        "action_key": preflight.action_key,
                        "repair_budget_exhausted": exhausted,
                        "repair_traces": traces[-3:],
                    }
                invoke_action = repaired.action
                execute_args = dict(repaired.args)
                ctx = dc_replace(ctx, preflight_result=repaired.preflight)
                try:
                    from app.services.f2_read_repair import emit_f2_repair_audit

                    emit_f2_repair_audit(
                        ctx,
                        from_action=target,
                        repaired=repaired,
                        budget=budget,
                    )
                except Exception:  # noqa: BLE001
                    pass
                from app.services.tool_service import invoke_tool
                from app.services.tool_types import ToolError

                try:
                    repaired_result = invoke_tool(ctx, invoke_action, execute_args)
                except ToolError as exc:
                    return {
                        "success": False,
                        "tool": tool_name,
                        "action": invoke_action,
                        "error_code": exc.code,
                        "error": str(exc),
                        "provider_invoked": False,
                        "observation_status": "repair_failed",
                        "repair_reason": repaired.reason,
                        "repair_class": repaired.repair_class,
                        "repair_budget_remaining": repaired.budget_remaining,
                    }
                return {
                    "success": bool(repaired_result.success),
                    "tool": tool_name,
                    "action": invoke_action,
                    "result": repaired_result.data,
                    "connector_id": repaired_result.connector_id,
                    "error": repaired_result.error_message,
                    "error_code": repaired_result.error_code,
                    "provider_invoked": bool(repaired_result.success),
                    "observation_status": "repaired" if repaired_result.success else "repair_failed",
                    "repair_reason": repaired.reason,
                    "repair_class": repaired.repair_class,
                    "repair_budget_remaining": repaired.budget_remaining,
                    "repair_traces": list(budget.traces)[-3:],
                }
            if preflight is not None and preflight.ok:
                ctx = dc_replace(ctx, preflight_result=preflight)
                execute_args = dict(preflight.compiled_parameters)
        if requires_write:
            # The gate let it through: org policy (auto_run trust) needs no person here.
            from app.services.write_authority import write_authority

            with write_authority("policy", f"react:{ctx.agent_id or 'agent'}"):
                return await self.registry.execute_tool(ctx=ctx, tool_name=tool_name, args=execute_args)
        return await self.registry.execute_tool(ctx=ctx, tool_name=tool_name, args=execute_args)

    async def _chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str,
    ) -> Any:
        from app.services.providers.provider_tool_router import complete_with_tools
        from app.services.narrowed_tools import assert_tools_narrowed

        # Enforce the attach-time safety boundary before provider selection or
        # failover; an unconfigured provider must not mask an unsafe tool list.
        assert_tools_narrowed(tools, where="react_engine._chat_with_tools")
        temp = 0.2 if _supports_custom_temperature(model) else None
        return await complete_with_tools(
            self.router,
            model=model,
            messages=messages,
            tools=tools if tools else [],
            tool_choice="auto",
            temperature=temp,
        )

    async def _stream_chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str,
        answer_stream: "_SpokenAnswerStream",
    ) -> Any:
        """Same request as ``_chat_with_tools``, streamed (OpenAI models only).

        Reuses the unified LIVE path's streaming completion; text deltas go to
        ``answer_stream``, which releases whole sentences only while the
        response is not a tool round.
        """
        from app.services.model_router import OPENAI_REQUEST_TIMEOUT_S
        from app.services.narrowed_tools import assert_tools_narrowed, openai_tools_payload
        from app.services.unified_turn_reasoning_service import _complete_unified_turn

        assert_tools_narrowed(tools, where="react_engine._stream_chat_with_tools")
        # A missing OpenAI client must not block the canonical provider chain:
        # the selected model may be Anthropic/Gemini, or an OpenAI attempt may
        # be skipped in favor of a configured fallback. The shared dispatcher
        # handles per-provider availability and policy before inference.
        client = getattr(self.router, "_openai", None)
        kwargs: dict[str, Any] = {"model": model, "messages": messages}
        if tools:
            kwargs["tools"] = openai_tools_payload(tools, where="react_engine.stream")
            kwargs["tool_choice"] = "auto"
        if _supports_custom_temperature(model):
            kwargs["temperature"] = 0.2
        started = time.perf_counter()
        try:
            completion = await _complete_unified_turn(
                self.router, client, model=model,
                kwargs=kwargs,
                wall_start=started,
                model_start=started,
                timeout_s=OPENAI_REQUEST_TIMEOUT_S,
                on_text_delta=answer_stream.feed,
                on_tool_call_delta=answer_stream.tool_round,
            )
        finally:
            answer_stream.close()
        message = SimpleNamespace(
            content=completion.content or None,
            tool_calls=list(completion.tool_calls) or None,
        )
        usage = SimpleNamespace(
            prompt_tokens=completion.prompt_tokens,
            completion_tokens=completion.completion_tokens,
            prompt_tokens_details=SimpleNamespace(cached_tokens=completion.cached_tokens),
        )
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage,
                               model=completion.model_used or model)

    async def _run_reasoning_only(
        self,
        *,
        ctx: ToolContext,
        messages: list[dict[str, Any]],
        model: str,
        audit_resource_type: str,
        audit_id: str | None,
    ) -> ReActResult:
        """Single-pass reasoning when no integration tools are connected (STA-174)."""
        trace: list[ReActTraceStep] = []
        try:
            # The no-connector case still needs provider policy, recovery and
            # usage attribution; use the same inference boundary as tool rounds.
            started = time.perf_counter()
            response = await self._chat_with_tools(messages, [], model)
            content = (response.choices[0].message.content or "").strip()
            from app.services.tool_model_metering import record_tool_response

            await record_tool_response(
                self.router, org_id=ctx.org_id,
                model=getattr(response, "model", None) or model,
                elapsed_ms=int((time.perf_counter() - started) * 1000),
                response=response, agent_id=ctx.agent_id,
            )
            if not content:
                raise RuntimeError("react_reasoning_only_empty_response")
        except Exception as exc:  # noqa: BLE001
            logger.warning("react_reasoning_only_failed error=%s", exc)
            return ReActResult(
                status=ReActStatus.ERROR,
                answer="",
                trace=trace,
                iterations=0,
                error=str(exc),
                error_code=react_error_code(exc),
            )

        content = (response.choices[0].message.content or "").strip()
        if content.upper().startswith(_NEEDS_HUMAN_PREFIX.upper()):
            question = content.split(":", 1)[-1].strip() or content
            trace.append(ReActTraceStep(iteration=1, thought=question))
            await run_io_to_the_end(
                self._audit_iteration,
                ctx,
                audit_resource_type,
                audit_id,
                1,
                thought=question,
                status=ReActStatus.NEEDS_HUMAN_INPUT.value,
            )
            return ReActResult(
                status=ReActStatus.NEEDS_HUMAN_INPUT,
                answer=question,
                trace=trace,
                iterations=1,
            )

        final_answer = content or "Task completed."
        trace.append(ReActTraceStep(iteration=1, thought=final_answer))
        await run_io_to_the_end(
            self._audit_iteration,
            ctx,
            audit_resource_type,
            audit_id,
            1,
            thought=final_answer[:500],
            status=ReActStatus.COMPLETED.value,
        )
        return ReActResult(
            status=ReActStatus.COMPLETED,
            answer=final_answer,
            trace=trace,
            iterations=1,
        )

    @staticmethod
    def _audit_iteration(
        ctx: ToolContext,
        resource_type: str,
        resource_id: str | None,
        iteration: int,
        *,
        thought: str | None = None,
        tool_name: str | None = None,
        tool_args: dict[str, Any] | None = None,
        observation: dict[str, Any] | None = None,
        tool_success: bool | None = None,
        status: str = "iteration",
    ) -> None:
        if not resource_id:
            return
        obs = observation if isinstance(observation, dict) else None
        error = None
        error_code = None
        if obs is not None:
            raw_error = obs.get("error")
            if raw_error is not None:
                error = str(raw_error)[:500]
            raw_code = obs.get("error_code")
            if raw_code is not None:
                error_code = str(raw_code)[:120]
        write_audit_event(
            ctx.client,
            org_id=ctx.org_id,
            actor_id=ctx.actor_id,
            action="agent.react.iteration",
            resource_type=resource_type,
            resource_id=resource_id,
            metadata={
                "iteration": iteration,
                "status": status,
                "agentId": ctx.agent_id,
                "taskId": ctx.task_id,
                "toolName": tool_name,
                "toolArgs": tool_args,
                "observation": _truncate_observation(obs, tool_name=tool_name)
                if obs is not None
                else None,
                "error": error,
                "errorCode": error_code,
                "toolSuccess": tool_success,
                "thoughtPreview": (thought or "")[:240] if thought else None,
            },
        )


def _default_react_system_prompt() -> str:
    # Voice is applied at the call site via apply_voice (idempotent).
    return (
        "You are a Gravitre autonomous agent. Use the provided tools to research and act.\n"
        "Think step by step. Call tools when you need external data or to perform an action.\n"
        "When you need clarification from a human, respond with:\n"
        "NEEDS_HUMAN_INPUT: <your question>\n"
        "When the task is complete, respond with a concise final answer and do not call more tools."
    )


_react_engine_singleton: ReActEngine | None = None


def get_react_engine() -> ReActEngine:
    global _react_engine_singleton
    if _react_engine_singleton is None:
        _react_engine_singleton = ReActEngine()
    return _react_engine_singleton
