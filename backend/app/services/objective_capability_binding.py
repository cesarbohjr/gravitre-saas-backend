"""Verify reusable capability inputs before an objective run can be claimed.

This service only reads. The immutable result is a candidate for canonical
revision/approval persistence, not an execution permit or a provider receipt.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import re
from typing import Any
from uuid import UUID

from app.connectors.freshservice_webhooks import STATUS_NAMES
from app.connectors.repository import ACTIVE_CONNECTOR_STATUSES, get_connector
from app.services.approval_action_binding import digest_plan_args
from app.services.managed_service_desk_tools import _freshservice_tickets_get
from app.services.objective_capability_composer import load_objective
from app.services.objective_execution_scope import objective_environment_id
from app.services.tool_types import ToolContext, ToolError


class CapabilityBindingRequired(ValueError):
    """No eligible input proof is available for this plan revision."""


_DEADLINE = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})"
    r"(?:\.([0-9]+))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def canonical_sla_deadline(value: Any) -> str:
    """Normalize the offset without rounding the provider's fractional seconds."""
    match = _DEADLINE.fullmatch(value) if isinstance(value, str) else None
    if match is None or match[3] == "-00:00":
        raise CapabilityBindingRequired("Freshservice deadline is missing or invalid")
    try:
        seconds = datetime.fromisoformat(match[1] + match[3]).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise CapabilityBindingRequired("Freshservice deadline is invalid") from exc
    fraction = (match[2] or "").rstrip("0")
    return seconds.isoformat(timespec="seconds")[:-6] + ("." + fraction if fraction else "") + "Z"


@dataclass(frozen=True)
class BindingScope:
    org_id: str
    environment_name: str
    environment_id: str
    actor_id: str
    objective_id: str
    revision_id: str
    play_key: str


@dataclass(frozen=True)
class FreshserviceTicketInput:
    connector_id: str
    ticket_id: int
    target_status: int


@dataclass(frozen=True)
class CapabilityInputBinding:
    scope: BindingScope
    action: str
    connector_id: str
    connector_revision: str
    provider_workspace_id: int
    provider_client_id: int | None
    record_id: int
    observed_status: int
    target_status: int
    due_by: str

    def seal(self) -> dict[str, Any]:
        """Serialisable metadata without source content or provider credentials."""
        body = {"version": 1, **asdict(self)}
        return {**body, "digest": digest_plan_args(body)}

    def reviewed_arguments(self) -> dict[str, Any]:
        return {"connector_id": self.connector_id, "ticket_id": self.record_id, "status": self.target_status}


@dataclass(frozen=True)
class _ConnectorScope:
    revision: str
    workspace_id: int
    client_id: int | None


def _uuid(value: Any) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError) as exc:
        raise CapabilityBindingRequired("Select a valid scoped record") from exc


def _provider_id(value: Any) -> int:
    if type(value) is int and 0 < value <= 2**63 - 1:
        return value
    if isinstance(value, str) and 0 < len(value) <= 19 and value.isascii() and value.isdigit():
        return _provider_id(int(value))
    raise CapabilityBindingRequired("Confirm a valid provider record or workspace")


def _stamp(value: Any) -> datetime:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.utcoffset() is not None:
            return stamp.astimezone(timezone.utc)
    except ValueError:
        pass
    raise CapabilityBindingRequired("Connector revision or workspace lifetime is unavailable")


def _one(query: Any) -> dict[str, Any]:
    rows = query.limit(2).execute().data
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise CapabilityBindingRequired("Required authorization or workspace is unavailable")
    return rows[0]


def _scope_for_freshservice(client: Any, scope: BindingScope, connector_id: str) -> _ConnectorScope:
    actor = _one(client.table("organization_members").select("org_id,user_id,role")
                 .eq("org_id", scope.org_id).eq("user_id", scope.actor_id))
    if (actor.get("org_id") != scope.org_id or actor.get("user_id") != scope.actor_id
            or actor.get("role") not in {"owner", "admin"}):
        raise CapabilityBindingRequired("An active organization administrator must confirm these inputs")
    objective = load_objective(client, scope.org_id, scope.objective_id)
    plan = (objective or {}).get("plan") or {}
    action = "freshservice.tickets.update_status"
    selected = [step for step in plan.get("proposed_steps") or []
                if step.get("playKey") == scope.play_key]
    if (not objective or objective.get("id") != scope.objective_id or objective.get("org_id") != scope.org_id
            or plan.get("id") != scope.revision_id
            or objective_environment_id(client, scope.org_id, scope.environment_name, objective) != scope.environment_id
            or len(selected) != 1
            or not any(
                candidate == action and (selected[0].get("capabilityVendors") or {}).get(key) == "freshservice"
                for key, candidate in (selected[0].get("capabilityActions") or {}).items()
            )):
        raise CapabilityBindingRequired("Select an eligible plan revision in its original workspace")

    environment = _one(client.table("environments").select("id,org_id,name,created_at")
                       .eq("id", scope.environment_id).eq("org_id", scope.org_id)
                       .eq("name", scope.environment_name).eq("is_active", True))
    connector = get_connector(client, scope.org_id, connector_id, environment_name=scope.environment_name)
    if (environment.get("id") != scope.environment_id or environment.get("org_id") != scope.org_id
            or environment.get("name") != scope.environment_name
            or not connector or connector.get("id") != connector_id or connector.get("org_id") != scope.org_id
            or connector.get("environment") != scope.environment_name
            or (connector.get("vendor") or connector.get("type")) != "freshservice"
            or connector.get("status") not in ACTIVE_CONNECTOR_STATUSES
            or _stamp(connector.get("created_at")) < _stamp(environment.get("created_at"))):
        raise CapabilityBindingRequired("Select a connected Freshservice account in this workspace")
    config = connector.get("config")
    if not isinstance(config, dict) or config.get("auth_provider") != "managed":
        raise CapabilityBindingRequired("Select an authorized managed connector")
    revision = _stamp(connector.get("updated_at")).isoformat()
    workspace_id = _provider_id(config.get("freshservice_workspace_id"))
    client_id = _provider_id(config.get("freshservice_client_id"))
    return _ConnectorScope(revision, workspace_id, client_id)


def bind_freshservice_ticket_input(
    client: Any, settings: Any, *, scope: BindingScope, selected: FreshserviceTicketInput,
) -> CapabilityInputBinding:
    """Read the exact ticket once and withhold evidence if authority changes.

    Standard status values are deliberately the only ones admitted until a
    provider-owned custom status registry can verify the selected transition.
    The selected connector must explicitly configure its provider workspace and client.
    """
    for value in (scope.org_id, scope.environment_id, scope.actor_id, scope.objective_id, scope.revision_id):
        if _uuid(value) != value:
            raise CapabilityBindingRequired("Select a canonical scope")
    connector_id = _uuid(selected.connector_id)
    ticket_id = _provider_id(selected.ticket_id)
    if type(selected.target_status) is not int or selected.target_status not in STATUS_NAMES:
        raise CapabilityBindingRequired("Explicitly select a supported Freshservice target status")
    pin = _scope_for_freshservice(client, scope, connector_id)
    ctx = ToolContext(client=client, settings=settings, org_id=scope.org_id, actor_id=scope.actor_id,
                      environment_name=scope.environment_name, connector_id=connector_id)
    try:
        result = _freshservice_tickets_get(ctx, {"connector_id": connector_id, "ticket_id": ticket_id})
    except ToolError as exc:
        raise CapabilityBindingRequired("Freshservice did not confirm the selected ticket") from exc
    if not result.success or result.connector_id != connector_id or not isinstance(result.data, dict):
        raise CapabilityBindingRequired("Freshservice did not confirm the selected connection")
    ticket = result.data.get("ticket")
    if (not isinstance(ticket, dict) or _provider_id(ticket.get("id")) != ticket_id
            or _provider_id(ticket.get("workspace_id")) != pin.workspace_id
            or _provider_id(ticket.get("client_id")) != pin.client_id):
        raise CapabilityBindingRequired("Freshservice did not confirm the ticket workspace or client")
    deadline = canonical_sla_deadline(ticket.get("due_by"))
    observed = _provider_id(ticket.get("status"))
    if observed == selected.target_status:
        raise CapabilityBindingRequired("The selected ticket already has the target status")
    if _scope_for_freshservice(client, scope, connector_id) != pin:
        raise CapabilityBindingRequired("Connector authority changed during verification")
    return CapabilityInputBinding(scope, "freshservice.tickets.update_status", connector_id, pin.revision,
                                  pin.workspace_id, pin.client_id, ticket_id, observed, selected.target_status, deadline)

def persist_confirmed_binding(
    client: Any, *, scope: BindingScope, selected: FreshserviceTicketInput,
    binding: CapabilityInputBinding | None,
) -> dict[str, str] | None:
    """Commit through the existing Objective store, or read an exact replay."""
    if binding is not None and (binding.scope != scope or binding.connector_id != selected.connector_id
                                or binding.record_id != selected.ticket_id
                                or binding.target_status != selected.target_status):
        raise CapabilityBindingRequired("Verified input does not match the confirmation")
    selection = digest_plan_args({"version": 1, "scope": asdict(scope), "selected": asdict(selected)})
    result = client.rpc("confirm_objective_capability_binding", {
        "p_org": scope.org_id, "p_actor": scope.actor_id, "p_env": scope.environment_id,
        "p_env_name": scope.environment_name, "p_objective": scope.objective_id, "p_expected": scope.revision_id,
        "p_connector": selected.connector_id, "p_selection": selection,
        "p_binding": binding.seal() if binding is not None else None,
    }).execute().data
    if not isinstance(result, dict) or result.get("status") not in {"prepared", "replayed"}:
        return None
    try:
        revision_id = _uuid(result.get("revisionId"))
    except CapabilityBindingRequired:
        return None
    return {"status": result["status"], "revisionId": revision_id}
