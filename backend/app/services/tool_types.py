"""Types and errors for the unified agent/workflow tool layer (STA-10)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.config import Settings


class ToolError(Exception):
    """Base error for tool invocation."""

    code: str = "tool_error"

    def __init__(self, message: str, *, code: str | None = None, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code
        self.details = details or {}


class ToolAuthExpiredError(ToolError):
    code = "auth_expired"


class ToolRateLimitedError(ToolError):
    code = "rate_limited"


class ToolValidationError(ToolError):
    code = "validation_error"


class ToolPermissionDeniedError(ToolValidationError):
    code = "permission_denied"


class ToolConnectorNotConnectedError(ToolError):
    """Org has no usable connector row (inactive / missing / not connected)."""

    code = "connector_not_connected"


class ToolChannelNotFoundError(ToolValidationError):
    """Slack (or similar) channel id/name is invalid or bot not in channel."""

    code = "channel_not_found"


class ToolMissingScopeError(ToolError):
    """Connector is connected but OAuth scopes are insufficient."""

    code = "missing_scope"


class ToolOutcomeUncertainError(ToolError):
    """A mutating call may have reached the provider; its effect is unknown.

    Never retry blindly: reconcile against the source of record first.
    """

    code = "outcome_uncertain"


class ToolNotFoundError(ToolError):
    code = "action_not_found"


@dataclass(frozen=True)
class ToolContext:
    """Execution context for invoke_tool — workflows, agents, or operators."""

    settings: Settings
    client: Any
    org_id: str
    actor_id: str
    environment_name: str = "production"
    run_id: str | None = None
    task_id: str | None = None
    agent_id: str | None = None
    operator_id: str | None = None
    transparency_log_id: str | None = None
    connector_id: str | None = None
    step_id: str | None = None
    step_type: str | None = None
    connector_timeout_seconds: int | None = None
    conversation_id: str | None = None
    preflight_result: Any = None
    plan_id: str | None = None
    turn_id: str | None = None
    capability_id: str | None = None
    cognitive_invoke: bool = False
    autonomous_write_guarded: bool = False
    # Queue-approved writes must reserve a durable claim even with the feature flag off.
    write_idempotency_required: bool = False
    # Server-only source constraint for receipt-bound outcome reads.
    expected_measurement_source: dict[str, str] | None = None
    # Original server-sealed provider binding, never caller parameters.
    expected_measurement_binding: dict[str, Any] | None = None
    # Whether the workflow run serves an Objective, from the run's stored parameters (None: unknown).
    objective_run: bool | None = None
    # Server-side delegated scope, checked against the durable swarm job before tool dispatch.
    swarm_delegated_tools: tuple[str, ...] | None = None

    # Server-derived workspace pin for read-only Goals planning.
    planning_environment_id: str | None = None
    # Server-constructed request; never an ActionSpec or caller parameter.
    planning_batch_scope: Any = None
    planning_contact_census: Any = None


@dataclass
class NormalizedResult:
    """Vendor-neutral tool result."""

    success: bool
    action: str
    data: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
    connector_id: str | None = None
    latency_ms: int | None = None
    # Observed provenance stays separate from the connector payload.
    measurement_source: dict[str, str] | None = None
    # Internal-only exact receipt identity, not provider data or a user envelope.
    recovery_key: str | None = None

    # Private result of the admitted planning read, excluded from public data.
    planning_verified_deals: dict[str, dict[str, Any]] | None = None
    planning_contact_trend: dict[str, Any] | None = None

    @property
    def error_detail(self) -> str | None:
        """Alias of error_message — canonical Composer envelope field."""
        return self.error_message

    def to_user_envelope(self) -> dict[str, Any]:
        from app.services.response_envelope import coerce_user_envelope

        return coerce_user_envelope(self)

    def to_step_output(self) -> dict[str, Any]:
        if self.success:
            return dict(self.data)
        raise self.to_exception()

    def to_exception(self) -> ToolError:
        code = self.error_code or "tool_error"
        msg = self.error_message or "Tool invocation failed"
        if code == "auth_expired":
            return ToolAuthExpiredError(msg, details={"action": self.action})
        if code == "rate_limited":
            return ToolRateLimitedError(msg, details={"action": self.action})
        if code == "connector_not_connected":
            return ToolConnectorNotConnectedError(msg, details={"action": self.action})
        if code == "channel_not_found":
            return ToolChannelNotFoundError(msg, details={"action": self.action})
        if code == "missing_scope":
            return ToolMissingScopeError(msg, details={"action": self.action})
        if code == "validation_error":
            return ToolValidationError(msg, details={"action": self.action})
        if code == "outcome_uncertain":
            return ToolOutcomeUncertainError(msg, details={"action": self.action, "requires_reconciliation": True, "idempotency_key": self.recovery_key})
        return ToolError(msg, code=code, details={"action": self.action})


def contact_record(**fields: Any) -> dict[str, Any]:
    return {"type": "contact", **fields}


def deal_record(**fields: Any) -> dict[str, Any]:
    return {"type": "deal", **fields}


def ticket_record(**fields: Any) -> dict[str, Any]:
    return {"type": "ticket", **fields}
