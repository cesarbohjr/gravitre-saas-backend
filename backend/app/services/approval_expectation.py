"""Which approval a "yes" answers: an explicit contract, not the shape of the last sentence.

A staged write carries an approval identity (``approval_action_id``, minted by
``approval_action_binding.bind_plan_dict``). Every revision of the draft (a new
subject, message or recipient) mints a new one. A spoken or typed "yes" is an
answer to the version the user was shown or read, so the turn that carries it
binds that version here, and both the spoken-approval classifier and the write
claim refuse a pending write whose identity differs:

* the draft was revised after it was read back (another device, an older
  connection, a correction that landed first);
* the draft was cancelled and a new one staged since;
* no version was read back on this connection at all (reconnect during the
  readback): ``ExpectedApproval("")`` matches nothing, so the voice layer re-reads
  the current version first.

Unbound (no voice turn, text chat's Approve button) keeps the existing
behavior: the staged binding (``assert_plan_matches_binding``) still protects
the arguments.

The same is true of the environment. What is prepared in Staging is saved with
"staging" on it, and a yes given in Production never runs it, in Voice or Chat.
"""
from __future__ import annotations

import contextvars
import functools
import inspect
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from app.connectors.constants import DEFAULT_ENVIRONMENT, normalize_environment_name

#: Why something waiting may not run here: it was prepared in another environment.
OTHER_ENVIRONMENT = "pending_other_environment"
OTHER_ENVIRONMENT_MESSAGE = (
    "This was prepared in your other environment, so I haven't run it here. "
    "Switch back to that environment to approve or cancel it, or start a new chat here."
)
#: What a conversation keeps for the person's next answer.
_WAITING_KEYS = ("pending_task", "offered_action")

#: Error code when a confirmation is for a different version than the staged one.
APPROVAL_REVISION_STALE = "APPROVAL_REVISION_STALE"

_AWAITING = frozenset({"awaiting_confirm", "awaiting_admin_approval", "awaiting_user"})


@dataclass(frozen=True)
class ExpectedApproval:
    """The approval version this turn's confirmation answers ("" = none was read back)."""

    approval_action_id: str


@dataclass(frozen=True)
class PendingApproval:
    """The staged write waiting on the user's go-ahead, as stored in task_state."""

    approval_action_id: str
    args_digest: str
    status: str
    label: str
    invoke_action: str


_expected: contextvars.ContextVar[ExpectedApproval | None] = contextvars.ContextVar(
    "gravitre_expected_approval", default=None
)


def approval_revision_id(pending: dict[str, Any] | None) -> str:
    """The approval identity of a pending_task (its params carry the binding)."""
    row = pending if isinstance(pending, dict) else {}
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    return str(params.get("approval_action_id") or row.get("approval_action_id") or "").strip()


def pending_approval_from_state(task_state: dict[str, Any] | None) -> PendingApproval | None:
    """The staged write awaiting approval, or None (nothing staged here, or still collecting details)."""
    state = task_state if isinstance(task_state, dict) else {}
    pending = state.get("pending_task") if isinstance(state.get("pending_task"), dict) else None
    if not pending or from_other_environment(pending):
        return None
    status = str(pending.get("status") or "").strip().lower()
    if status not in _AWAITING:
        return None
    approval_id = approval_revision_id(pending)
    if not approval_id:
        return None
    params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
    return PendingApproval(
        approval_action_id=approval_id,
        args_digest=str(params.get("bound_args_digest") or ""),
        status=status,
        label=str(params.get("label") or pending.get("label") or ""),
        invoke_action=str(params.get("invoke_action") or pending.get("invoke_action") or ""),
    )


@contextmanager
def bind_expected_approval(approval_action_id: str | None) -> Iterator[None]:
    """Bind the approval version a confirmation answers, for the work it starts.

    ``None`` binds nothing (legacy behavior); ``""`` binds "no version read back".
    Follows the turn into tasks, ``asyncio.to_thread`` and ``run_io`` (they copy
    the context).
    """
    if approval_action_id is None:
        yield
        return
    token = _expected.set(ExpectedApproval(str(approval_action_id)))
    try:
        yield
    finally:
        _expected.reset(token)


def expected_approval() -> ExpectedApproval | None:
    return _expected.get()


_environment: contextvars.ContextVar[str | None] = contextvars.ContextVar("gravitre_turn_environment", default=None)


@contextmanager
def bind_environment(environment_name: str | None) -> Iterator[None]:
    """The environment this work is for. Follows it as :func:`bind_expected_approval` does."""
    token = _environment.set(normalize_environment_name(environment_name) if environment_name else None)
    try:
        yield
    finally:
        _environment.reset(token)


def bound_environment() -> str | None:
    return _environment.get()


def current_environment() -> str:
    """The environment this turn reads and acts in; Production when the work isn't a turn's."""
    return _environment.get() or DEFAULT_ENVIRONMENT


def environment_refusal(asked_in: Any, decided_in: str | None, *, decision: str = "change") -> str | None:
    """Why a request made in one environment can't be decided from another. Unmarked is Production."""
    if normalize_environment_name(asked_in) == normalize_environment_name(decided_in):
        return None
    return f"This request came from your other environment. Switch to that environment to {decision} it."


def in_its_environment(turn: Callable[..., Any]) -> Callable[..., Any]:
    """Bind a turn's or a job's ``environment_name`` while it runs, streamed or not.

    Not named, it works where the work that started it does; Production when that isn't known either.

    Bound again for each step: Voice runs every step in a new task, whose context doesn't carry over to the next.
    """

    if inspect.iscoroutinefunction(turn):

        @functools.wraps(turn)
        async def whole(*args: Any, environment_name: str | None = None, **kwargs: Any) -> Any:
            environment_name = normalize_environment_name(environment_name or current_environment())
            with bind_environment(environment_name):
                return await turn(*args, environment_name=environment_name, **kwargs)

        return whole

    @functools.wraps(turn)
    async def bound(*args: Any, environment_name: str | None = None, **kwargs: Any) -> AsyncIterator[Any]:
        environment_name = normalize_environment_name(environment_name or current_environment())
        steps = turn(*args, environment_name=environment_name, **kwargs)
        try:
            while True:
                with bind_environment(environment_name):
                    try:
                        event = await steps.__anext__()
                    except StopAsyncIteration:
                        return
                yield event
        finally:
            with bind_environment(environment_name):
                await steps.aclose()

    return bound


def with_environment(state: dict[str, Any]) -> dict[str, Any]:
    """Mark what is waiting with the environment it was prepared in, unless it is marked already."""
    here = _environment.get()
    for key in _WAITING_KEYS:
        waiting = state.get(key)
        if here and isinstance(waiting, dict) and waiting and not waiting.get("environment_name"):
            state[key] = {**waiting, "environment_name": here}
    return state


def from_other_environment(waiting: Any) -> bool:
    """Whether ``waiting`` was prepared in an environment other than this turn's. Unmarked is from before marking: Production."""
    here = _environment.get()
    if not here or not isinstance(waiting, dict) or not waiting:
        return False
    return normalize_environment_name(waiting.get("environment_name")) != here


def approval_mismatch_reason(pending: dict[str, Any] | None) -> str | None:
    """Why a bound confirmation may not approve ``pending`` (None when it may)."""
    if from_other_environment(pending):
        return OTHER_ENVIRONMENT
    expected = _expected.get()
    if expected is None:
        return None
    current = approval_revision_id(pending)
    if not expected.approval_action_id:
        return "approval_not_read_back"
    if not current or current != expected.approval_action_id:
        return "approval_revised"
    return None


def set_expected_approval(approval_action_id: str) -> contextvars.Token[ExpectedApproval | None]:
    """Bind for the rest of the current task; pair with :func:`reset_expected_approval`."""
    return _expected.set(ExpectedApproval(str(approval_action_id)))


def reset_expected_approval(token: contextvars.Token[ExpectedApproval | None]) -> None:
    _expected.reset(token)
