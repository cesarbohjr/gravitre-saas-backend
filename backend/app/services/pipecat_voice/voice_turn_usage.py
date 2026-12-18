"""Privacy-safe usage counters for one spoken turn.

Counts what a turn cost, never what it said: model calls split into large and
small model classes, provider-reported input / cached / output tokens (with
estimated tokens counted separately), tool and retrieval calls, STT and TTS
audio seconds, and work that was thrown away (a speculative run that was not
adopted, model calls that finished after the turn was cancelled).

One ``TurnUsage`` is bound to the running turn through a context variable, so
every model call made by the turn's own tasks and worker threads is counted
wherever it is made (``ModelRouter`` and the provider tool router call
``note_model_call``). Outside a bound turn the hooks do nothing.

Nothing here stores text, prompts, ids or hashes: only integers, floats and
fixed labels.
"""

from __future__ import annotations

import contextlib
import contextvars
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

# Model ids that belong to the small class even when not listed in MODEL_TIERS.
_SMALL_MODEL_RE = re.compile(
    r"(?i)(?:^|[-_.])(?:mini|nano|haiku|flash|lite|small)(?:$|[-_.\d])"
)

_CURRENT: contextvars.ContextVar[TurnUsage | None] = contextvars.ContextVar(
    "gravitre_voice_turn_usage", default=None
)


def is_small_model(model: str | None) -> bool:
    """True for the low tier of ``MODEL_TIERS`` and other small-class ids."""
    name = str(model or "").strip()
    if not name:
        return False
    # Classification must never break a call.
    with contextlib.suppress(Exception):
        from app.config import MODEL_TIERS

        if name in set((MODEL_TIERS.get("low") or {}).values()):
            return True
    return bool(_SMALL_MODEL_RE.search(name))


@dataclass
class TurnUsage:
    """Counters for one turn (or one speculative run)."""

    large_model_calls: int = 0
    small_model_calls: int = 0
    # Answered from the router's own in-process cache: no provider call.
    cache_hit_calls: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    # Calls whose token counts the provider did not report (router estimate).
    estimated_token_calls: int = 0
    tool_calls: int = 0
    retrieval_calls: int = 0
    # Model calls recorded after the turn's work was cancelled.
    post_cancel_model_calls: int = 0
    # A speculative run's calls, folded in when this turn adopted it.
    adopted_speculative_model_calls: int = 0
    # The lane the turn ran on (voice_low_usage_route_v1); "current" when off.
    lane: str = "current"
    lane_reason: str | None = None
    # A small-lane turn that had to run again on the current path.
    lane_fallbacks: int = 0
    # Large-model calls by brain phase label when known (fixed labels only).
    large_by_task: dict[str, int] = field(default_factory=dict)
    is_cancelled: Callable[[], bool] | None = field(
        default=None, repr=False, compare=False
    )
    # Set by the simulator harness; a real turn leaves it False.
    simulated: bool = False

    @property
    def model_calls(self) -> int:
        return self.large_model_calls + self.small_model_calls

    def record_model_call(
        self,
        *,
        model: str | None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        cached_tokens: int | None = None,
        estimated: bool = False,
        cache_hit: bool = False,
        task: str | None = None,
    ) -> None:
        if cache_hit:
            self.cache_hit_calls += 1
            return
        if is_small_model(model):
            self.small_model_calls += 1
        else:
            self.large_model_calls += 1
            label = _task_label(task)
            if label:
                self.large_by_task[label] = self.large_by_task.get(label, 0) + 1
        self.input_tokens += max(0, int(input_tokens or 0))
        self.output_tokens += max(0, int(output_tokens or 0))
        self.cached_input_tokens += max(0, int(cached_tokens or 0))
        if estimated:
            self.estimated_token_calls += 1
        cancelled = self.is_cancelled
        if cancelled is not None:
            with contextlib.suppress(Exception):
                if cancelled():
                    self.post_cancel_model_calls += 1

    def absorb(self, other: TurnUsage | None, *, adopted: bool = False) -> None:
        """Fold another meter's counts into this one (an adopted speculative run)."""
        if other is None or other is self:
            return
        for name in (
            "large_model_calls",
            "small_model_calls",
            "cache_hit_calls",
            "input_tokens",
            "cached_input_tokens",
            "output_tokens",
            "estimated_token_calls",
            "tool_calls",
            "retrieval_calls",
            "post_cancel_model_calls",
        ):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        for key, value in other.large_by_task.items():
            self.large_by_task[key] = self.large_by_task.get(key, 0) + value
        if adopted:
            self.adopted_speculative_model_calls += other.model_calls

    def as_dict(self) -> dict[str, Any]:
        """Counters only, for the turn's critical-path record."""
        return {
            "large_model_calls": self.large_model_calls,
            "small_model_calls": self.small_model_calls,
            "model_calls": self.model_calls,
            "cache_hit_calls": self.cache_hit_calls,
            "input_tokens": self.input_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "output_tokens": self.output_tokens,
            "estimated_token_calls": self.estimated_token_calls,
            "token_basis": "simulator"
            if self.simulated
            else (
                "mixed_estimate" if self.estimated_token_calls else "provider_reported"
            ),
            "tool_calls": self.tool_calls,
            "retrieval_calls": self.retrieval_calls,
            "post_cancel_model_calls": self.post_cancel_model_calls,
            "adopted_speculative_model_calls": self.adopted_speculative_model_calls,
            "large_by_task": dict(self.large_by_task),
            "lane": self.lane,
            "lane_reason": self.lane_reason,
            "lane_fallbacks": self.lane_fallbacks,
        }


_TASK_LABEL_RE = re.compile(r"^[a-z_]{1,40}$")


def _task_label(task: Any) -> str | None:
    value = str(getattr(task, "value", task) or "").strip().lower()
    return value if _TASK_LABEL_RE.match(value) else None


def current_usage() -> TurnUsage | None:
    return _CURRENT.get()


@contextlib.contextmanager
def bound_turn_usage(usage: TurnUsage | None) -> Iterator[TurnUsage | None]:
    """Count every model call made under this block (and its child tasks)."""
    token = _CURRENT.set(usage)
    try:
        yield usage
    finally:
        _CURRENT.reset(token)


def bind_usage(usage: TurnUsage | None) -> None:
    """Bind for the rest of the current context (a task's own body)."""
    _CURRENT.set(usage)


def note_model_call(**kwargs: Any) -> None:
    """Hook for the model routers. No-op outside a bound turn; never raises."""
    usage = _CURRENT.get()
    if usage is None:
        return
    # Counting must never break a model call.
    with contextlib.suppress(Exception):
        usage.record_model_call(**kwargs)


def note_tool_call() -> None:
    usage = _CURRENT.get()
    if usage is not None:
        usage.tool_calls += 1


def note_retrieval_call() -> None:
    usage = _CURRENT.get()
    if usage is not None:
        usage.retrieval_calls += 1


def timing_split_ms(stage_durations_ms: dict[str, Any]) -> dict[str, int | None]:
    """Endpointing / context / model / rendered-audio split of one turn record.

    Each value is a sum of existing critical-path stages (same clock), so the
    split adds no new measurement, only a stable grouping:

    - endpointing: end of user speech -> turn committed;
    - context: durable context + prompt assembly + the brain's pre-model work;
    - model: pre-model done -> first model token;
    - rendered_audio: first speakable text -> TTS first audio -> audio out.
    """

    def _get(key: str) -> int | None:
        value = stage_durations_ms.get(key)
        return int(value) if isinstance(value, (int, float)) else None

    def _sum(*keys: str) -> int | None:
        values = [v for v in (_get(k) for k in keys) if v is not None]
        return int(sum(values)) if values else None

    return {
        "endpointing_ms": _get("eot_detection_ms"),
        "context_ms": _sum(
            "durable_context_ms", "prompt_assembly_ms", "brain_pre_llm_ms"
        ),
        "model_ms": _get("model_ttft_ms"),
        "rendered_audio_ms": _sum("tts_ttfb_ms", "server_audio_out_ms"),
    }
