"""P1 — one-shot LIVE → classical governed execute without a second tool-choice."""
from __future__ import annotations

import json
from contextvars import ContextVar
from types import SimpleNamespace
from typing import Any

HANDOFF_REASONS = frozenset(
    {
        "read_tool_classical",
        "defer_classical_tool_sse",
        "defer_connector_tool_proposal",
        "evidence_plan_required_read",
    }
)

_armed: ContextVar[dict[str, Any] | None] = ContextVar("live_classical_handoff", default=None)
_armed_queue: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "live_classical_handoff_queue", default=None
)


def p1_single_selection_enabled(settings: Any | None) -> bool:
    if settings is None:
        return True
    return bool(getattr(settings, "convergence_p1_single_selection_v1", True))


def stash_live_classical_handoff(
    task_state: dict[str, Any] | None,
    result: Any,
    *,
    reason: str,
    settings: Any | None = None,
) -> dict[str, Any] | None:
    if not p1_single_selection_enabled(settings):
        return None
    if reason not in HANDOFF_REASONS:
        return None
    if isinstance(task_state, dict) and task_state.get("live_classical_handoff_queue"):
        # Evidence-plan required reads own the execute queue; LIVE must not replace them.
        existing = task_state.get("live_classical_handoff")
        return dict(existing) if isinstance(existing, dict) else None
    tool_name = str(getattr(result, "tool_name", None) or "").strip()
    invoke = str(getattr(result, "tool_invoke_action", None) or "").strip()
    args = getattr(result, "tool_arguments", None)
    if not tool_name and not invoke:
        return None
    payload = {
        "tool_name": tool_name or invoke,
        "tool_invoke_action": invoke or tool_name,
        "tool_arguments": dict(args) if isinstance(args, dict) else {},
        "fallthrough_reason": reason,
        "single_selection": True,
    }
    if isinstance(task_state, dict):
        task_state["live_classical_handoff"] = payload
    return payload


def stash_handoff_queue(task_state: dict[str, Any] | None, queue: list[dict[str, Any]]) -> None:
    if not isinstance(task_state, dict) or not queue:
        return
    cleaned = [dict(item) for item in queue if isinstance(item, dict) and item.get("tool_name")]
    if not cleaned:
        return
    task_state["live_classical_handoff_queue"] = cleaned
    task_state["live_classical_handoff"] = dict(cleaned[0])
    task_state["evidence_plan_owns_tools"] = True


TURN_CHOICE_KEYS = ("live_classical_handoff", "live_classical_handoff_queue", "evidence_plan_owns_tools")


def carry_choice(this_turn: dict[str, Any] | None, reread: dict[str, Any]) -> dict[str, Any]:
    """The re-read conversation state, with the tool this turn already picked.

    It is only an answer to "which tool": permission, approval and evidence rules still apply when it
    is used. The choice is only ever in memory, so reading the saved state again would drop it, and the
    model would be asked a second time. One found in the saved state is an earlier turn's: it goes.
    """
    chosen = this_turn if isinstance(this_turn, dict) else {}
    return {
        **{k: v for k, v in reread.items() if k not in TURN_CHOICE_KEYS},
        **{k: chosen[k] for k in TURN_CHOICE_KEYS if k in chosen},
    }


def arm_handoff(payload: dict[str, Any] | None) -> None:
    """Arm one direct handoff, replacing *all* prior one-shot queue state.

    A standalone arming must not retain a prior turn's evidence-plan queue in
    the same context; that would execute the old queued choice instead of the
    newly selected tool. Multi-tool evidence queues are armed exclusively by
    arm_from_task_state below.
    """
    _armed_queue.set(None)
    if isinstance(payload, dict) and payload.get("tool_name"):
        _armed.set(dict(payload))
    else:
        _armed.set(None)


def arm_from_task_state(task_state: dict[str, Any] | None) -> None:
    """Transfer this turn's choices out of persistable conversation state.

    The ReAct context is the sole owner after arming. Leaving a copy in task
    state allowed a later turn (or a retry after interruption) to arm the same
    selection again, even after consume_handoff had exhausted the context.
    Approval and durable execution state remain owned by their existing gates;
    a tool-selection handoff is not a resumable execution checkpoint.
    """
    payload = None
    queue: list[dict[str, Any]] | None = None
    if isinstance(task_state, dict):
        raw_q = task_state.pop("live_classical_handoff_queue", None)
        raw = task_state.pop("live_classical_handoff", None)
        task_state.pop("evidence_plan_owns_tools", None)
        if isinstance(raw_q, list) and raw_q:
            queue = [dict(x) for x in raw_q if isinstance(x, dict)]
        if isinstance(raw, dict):
            payload = raw
        elif queue:
            payload = queue[0]
    _armed_queue.set(queue)
    # Preserve the current turn's intentional multi-tool evidence queue.
    # arm_handoff is the standalone one-shot API and clears a stale queue.
    _armed.set(dict(payload) if isinstance(payload, dict) and payload.get("tool_name") else None)


def peek_handoff() -> dict[str, Any] | None:
    return _armed.get()


def pending_handoff_tool_names() -> list[str]:
    """Snapshot all selected names for visibility, without consuming choices.

    These are candidates to pin from the already-authorized registry output,
    never additional authority to execute unavailable tools.
    """
    queue = _armed_queue.get()
    payloads = queue if queue else [_armed.get()]
    names: list[str] = []
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        for field in ("tool_name", "tool_invoke_action"):
            name = str(payload.get(field) or "").strip()
            if name and name not in names:
                names.append(name)
    return names


def several_picked() -> bool:
    """Whether the answer was to rest on more than one read. Then one that can't run has to be said, not skipped."""
    return len(_armed_queue.get() or []) > 1


def evidence_plan_chose() -> bool:
    """Whether the waiting reads are an evidence plan's, rather than the one tool this turn picked."""
    waiting = [*(_armed_queue.get() or []), _armed.get()]
    return any(isinstance(p, dict) and p.get("fallthrough_reason") == "evidence_plan_required_read" for p in waiting)


def consume_handoff() -> dict[str, Any] | None:
    queue = _armed_queue.get()
    if isinstance(queue, list) and queue:
        payload = dict(queue[0])
        rest = queue[1:]
        _armed_queue.set(rest if rest else None)
        _armed.set(dict(rest[0]) if rest else None)
        return payload
    payload = _armed.get()
    _armed.set(None)
    return dict(payload) if isinstance(payload, dict) else None


def fake_tool_choice_response(payload: dict[str, Any]) -> Any:
    """OpenAI-shaped response so ReAct executes LIVE's proposal without a model round."""
    name = str(payload.get("tool_name") or payload.get("tool_invoke_action") or "")
    args = payload.get("tool_arguments") if isinstance(payload.get("tool_arguments"), dict) else {}
    fn = SimpleNamespace(name=name, arguments=json.dumps(args))
    tc = SimpleNamespace(id="live_handoff_1", function=fn, type="function")
    message = SimpleNamespace(content="", tool_calls=[tc])
    choice = SimpleNamespace(message=message)
    return SimpleNamespace(choices=[choice], model="live_classical_handoff")
