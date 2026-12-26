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

from postgrest.exceptions import APIError

from app.connectors.freshservice_webhooks import STATUS_NAMES
from app.connectors.repository import ACTIVE_CONNECTOR_STATUSES, get_connector
from app.services.approval_action_binding import digest_plan_args
from app.services.managed_service_desk_tools import _freshservice_tickets_get, freshservice_account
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
    account: str = ""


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
    # The original Freshservice account. The ticket read below goes through the
    # shared connector contract, which refuses if Nango reports another account;
    # the connector revision pins this value from here to the pre-write check.
    account = freshservice_account(config.get("freshservice_subdomain"))
    if account is None:
        raise CapabilityBindingRequired("Select a Freshservice connection pinned to its original account")
    return _ConnectorScope(revision, workspace_id, client_id, account)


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
    # This read calls the executor directly, so it needs the check invoke_tool makes.
    from app.services.hipaa_service import HipaaComplianceError, enforce_hipaa_for_tool_invoke

    try:
        enforce_hipaa_for_tool_invoke(client, scope.org_id, "freshservice.tickets.get", connector_id)
    except HipaaComplianceError as exc:
        raise CapabilityBindingRequired(str(exc)) from exc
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
    try:
        result = client.rpc("confirm_objective_capability_binding", {
            "p_org": scope.org_id, "p_actor": scope.actor_id, "p_env": scope.environment_id,
            "p_env_name": scope.environment_name, "p_objective": scope.objective_id, "p_expected": scope.revision_id,
            "p_connector": selected.connector_id, "p_selection": selection,
            "p_binding": binding.seal() if binding is not None else None,
        }).execute().data
    except APIError as exc:
        # A concurrent replan may win the same predecessor's successor slot.
        # Do not claim a binding was saved or retry against a different revision.
        if exc.code == "23505" and "goal_plans_one_revision_successor" in str(exc):
            return None
        raise
    if not isinstance(result, dict) or result.get("status") not in {"prepared", "replayed"}:
        return None
    try:
        revision_id = _uuid(result.get("revisionId"))
    except CapabilityBindingRequired:
        return None
    return {"status": result["status"], "revisionId": revision_id}


# --------------------------------------------------------------------------
# Connector-neutral binding (version 2, D08 / C06)
#
# Version 1 above stays the typed Freshservice ticket form the frozen SLA path and
# its qualification evidence use. Version 2 binds any governed write that has a
# capability contract (``objective_write_contract``): it never names a provider.


@dataclass(frozen=True)
class GovernedWriteInput:
    connector_id: str
    action: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class GovernedWriteBinding:
    scope: BindingScope
    action: str
    connector_id: str
    connector_revision: str
    arguments: dict[str, Any]
    record_id: str | None
    read_action: str | None
    observed_digest: str | None

    def seal(self) -> dict[str, Any]:
        """Serialisable metadata: the arguments the admin confirmed, never record content."""
        body = {"version": 2, **asdict(self)}
        return {**body, "digest": digest_plan_args(body)}

    def reviewed_arguments(self) -> dict[str, Any]:
        return dict(self.arguments)


def _contract(action: Any):
    from app.services.objective_write_contract import WriteContractUnavailable, resolve_write_contract

    try:
        return resolve_write_contract(action)
    except WriteContractUnavailable as exc:
        raise CapabilityBindingRequired(str(exc)) from exc


# The deal write may only add a next step to a deal HubSpot reports open (founder ruling 2026-12-21).
OPEN_RECORD_WRITE_ACTIONS = frozenset({"hubspot.deals.update"})


# HubSpot's default deal read omits the closed flags, so the governed re-read asks for them.
OPEN_RECORD_READ_PROPERTIES = ("dealstage", "hs_is_closed", "hs_is_closed_won")


def _record_read_params(contract: Any, connector_id: str, record: Any) -> dict[str, Any]:
    params: dict[str, Any] = {"connector_id": connector_id, contract.read_record_param: record}
    if contract.action in OPEN_RECORD_WRITE_ACTIONS:
        params["properties"] = list(OPEN_RECORD_READ_PROPERTIES)
    return params


def _objective_run(ctx: Any) -> bool:
    """Whether the dispatching run serves an Objective. An unreadable run is treated as one."""
    known = getattr(ctx, "objective_run", None)
    if isinstance(known, bool):  # set from the run's stored parameters when the step context was built
        return known
    try:
        rows = (ctx.client.table("workflow_runs").select("parameters").eq("id", str(ctx.run_id))
                .eq("org_id", str(ctx.org_id)).limit(1).execute().data)
    except Exception:  # noqa: BLE001 - fail closed
        return True
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return True
    parameters = rows[0].get("parameters")
    play = parameters.get("play") if isinstance(parameters, dict) else None
    return isinstance(play, dict) and bool(play.get("objective_id"))


def refuse_unprepared_objective_write(ctx: Any, action: str, params: dict[str, Any]) -> None:
    """An Objective run's deal write without a v2 prepared binding meets the same contract.

    The prepared path is checked by ``verify_governed_write_before_dispatch``. An ordinary Play
    step on a Goal run may still only add the approved next step: never a stage or another field
    (founder ruling 2026-12-21). Runs before the dispatch commit, so a refusal sends nothing.
    """
    from app.services.objective_write_contract import (
        WriteContractUnavailable,
        validate_arguments,
    )
    from app.services.tool_types import ToolValidationError

    if action not in OPEN_RECORD_WRITE_ACTIONS or not _objective_run(ctx):
        return
    arguments = {key: value for key, value in (params or {}).items()
                 if not (isinstance(key, str) and key.startswith("_"))}
    try:
        validate_arguments(_contract(action), arguments, connector_id=str((params or {}).get("connector_id") or ""))
    except (CapabilityBindingRequired, WriteContractUnavailable) as exc:
        raise ToolValidationError("This Goal write may only add the approved next step; nothing was sent",
                                  code="objective_write_contract") from exc


def _record_open(contract: Any, data: dict[str, Any]) -> bool:
    """For the deal write: HubSpot affirmatively reports the deal open. Anything else refuses."""
    if contract.action not in OPEN_RECORD_WRITE_ACTIONS:
        return True
    deal = data.get("deal") if isinstance(data, dict) else None
    props = deal.get("properties") if isinstance(deal, dict) else None
    return (isinstance(props, dict) and str(props.get("hs_is_closed")).lower() == "false"
            and str(props.get("hs_is_closed_won") or "false").lower() == "false"
            and str((deal or {}).get("id") or "") != "")


def _scope_for_governed_write(client: Any, scope: BindingScope, connector_id: str, contract: Any) -> str:
    """The connector revision this binding pins, after every authority check."""
    actor = _one(client.table("organization_members").select("org_id,user_id,role")
                 .eq("org_id", scope.org_id).eq("user_id", scope.actor_id))
    if (actor.get("org_id") != scope.org_id or actor.get("user_id") != scope.actor_id
            or actor.get("role") not in {"owner", "admin"}):
        raise CapabilityBindingRequired("An active organization administrator must confirm these inputs")
    objective = load_objective(client, scope.org_id, scope.objective_id)
    plan = (objective or {}).get("plan") or {}
    selected = [step for step in plan.get("proposed_steps") or [] if step.get("playKey") == scope.play_key]
    if (not objective or objective.get("id") != scope.objective_id or objective.get("org_id") != scope.org_id
            or plan.get("id") != scope.revision_id
            or objective_environment_id(client, scope.org_id, scope.environment_name, objective) != scope.environment_id
            or len(selected) != 1
            or not any(
                candidate == contract.action and (selected[0].get("capabilityVendors") or {}).get(key) == contract.vendor
                for key, candidate in (selected[0].get("capabilityActions") or {}).items()
            )):
        raise CapabilityBindingRequired("Select a write the plan revision proposes, in its original workspace")
    environment = _one(client.table("environments").select("id,org_id,name,created_at")
                       .eq("id", scope.environment_id).eq("org_id", scope.org_id)
                       .eq("name", scope.environment_name).eq("is_active", True))
    connector = get_connector(client, scope.org_id, connector_id, environment_name=scope.environment_name)
    if (environment.get("id") != scope.environment_id or environment.get("org_id") != scope.org_id
            or environment.get("name") != scope.environment_name
            or not connector or connector.get("id") != connector_id or connector.get("org_id") != scope.org_id
            or connector.get("environment") != scope.environment_name
            or (connector.get("vendor") or connector.get("type")) != contract.vendor
            or connector.get("status") not in ACTIVE_CONNECTOR_STATUSES
            or _stamp(connector.get("created_at")) < _stamp(environment.get("created_at"))):
        raise CapabilityBindingRequired("Select a connected account for this write in this workspace")
    config = connector.get("config")
    if not isinstance(config, dict) or config.get("auth_provider") != "managed":
        raise CapabilityBindingRequired("Select an authorized managed connector")
    return _stamp(connector.get("updated_at")).isoformat()


def bind_governed_write_input(
    client: Any, settings: Any, *, scope: BindingScope, selected: GovernedWriteInput,
) -> GovernedWriteBinding:
    """Bind one governed write through its capability contract, re-reading its record once.

    The arguments must satisfy the catalog input schema. When the write changes an
    existing record, that record is read through the governed catalog read on the
    selected connector; a read that fails, or that another connector answered,
    withholds the binding. Authority is checked again after the read.
    """
    from app.services.objective_write_contract import WriteContractUnavailable, record_id, validate_arguments
    from app.services.sealed_read_execution import invoke_compiled_read

    for value in (scope.org_id, scope.environment_id, scope.actor_id, scope.objective_id, scope.revision_id):
        if _uuid(value) != value:
            raise CapabilityBindingRequired("Select a canonical scope")
    connector_id = _uuid(selected.connector_id)
    contract = _contract(selected.action)
    try:
        arguments = validate_arguments(contract, selected.arguments, connector_id=connector_id)
        record = record_id(contract, arguments)
    except WriteContractUnavailable as exc:
        raise CapabilityBindingRequired(str(exc)) from exc
    revision = _scope_for_governed_write(client, scope, connector_id, contract)
    observed = None
    if record is not None:
        ctx = ToolContext(client=client, settings=settings, org_id=scope.org_id, actor_id=scope.actor_id,
                          environment_name=scope.environment_name, connector_id=connector_id)
        try:
            result = invoke_compiled_read(ctx, contract.read_action,
                                          _record_read_params(contract, connector_id, record))
        except ToolError as exc:
            raise CapabilityBindingRequired("The connected system did not confirm the selected record") from exc
        if (not getattr(result, "success", False) or getattr(result, "connector_id", None) != connector_id
                or not isinstance(getattr(result, "data", None), dict) or not result.data):
            raise CapabilityBindingRequired("The connected system did not confirm the selected record")
        if not _record_open(contract, result.data):
            raise CapabilityBindingRequired("The connected system did not confirm the selected record is open")
        observed = digest_plan_args({"read_action": contract.read_action, "data": result.data})
    if _scope_for_governed_write(client, scope, connector_id, contract) != revision:
        raise CapabilityBindingRequired("Connector authority changed during verification")
    return GovernedWriteBinding(scope, contract.action, connector_id, revision, arguments, record,
                                contract.read_action, observed)


def persist_confirmed_governed_write(
    client: Any, *, scope: BindingScope, selected: GovernedWriteInput, binding: GovernedWriteBinding | None,
) -> dict[str, str] | None:
    """Commit a version 2 binding through the existing Objective store, or read an exact replay."""
    if binding is not None and (binding.scope != scope or binding.connector_id != selected.connector_id
                                or binding.action != selected.action):
        raise CapabilityBindingRequired("Verified input does not match the confirmation")
    selection = digest_plan_args({"version": 2, "scope": asdict(scope), "selected": asdict(selected)})
    try:
        result = client.rpc("confirm_objective_governed_write_binding", {
            "p_org": scope.org_id, "p_actor": scope.actor_id, "p_env": scope.environment_id,
            "p_env_name": scope.environment_name, "p_objective": scope.objective_id, "p_expected": scope.revision_id,
            "p_connector": selected.connector_id, "p_selection": selection,
            "p_binding": binding.seal() if binding is not None else None,
        }).execute().data
    except APIError as exc:
        # As for version 1: a concurrent replan may win the predecessor's successor slot.
        if exc.code == "23505" and "goal_plans_one_revision_successor" in str(exc):
            return None
        raise
    if not isinstance(result, dict) or result.get("status") not in {"prepared", "replayed"}:
        return None
    try:
        revision_id = _uuid(result.get("revisionId"))
    except CapabilityBindingRequired:
        return None
    return {"status": result["status"], "revisionId": revision_id}


_INPUT_KEYS = ("params", "args", "paramSources", "param_sources")


def _seal_graph_copies(
    compiled: dict[str, Any], reviewed_inputs: dict[Any, dict[str, Any]], *,
    bound_actions: set[str], foreign_connector: Any,
) -> None:
    """Give every ``graph.nodes`` copy of a bound step its reviewed step's sealed config.

    The runtime executes ``graph.nodes`` (``_graph_from_run``), and
    ``params_for_step`` lets ``param_sources`` win over ``params``. Builder and
    Marketplace graphs store these steps as ``connector`` nodes, which
    ``_iter_definition_steps`` does not classify, so sealing ``steps[]`` alone left
    ``$TICKET_ID`` in what actually runs. Fail closed when a graph copy differs from
    its reviewed step, has no reviewed step, or is a write the review did not see.
    """
    from app.core.safe_dict import safe_normalize_stored_dict
    from app.services.canvas_write_gate import _invoke_action_from_step
    from app.services.catalog_write_authority import (
        invoke_action_requires_write_approval,
    )

    graph = compiled.get("graph")
    nodes = graph.get("nodes") if isinstance(graph, dict) else None
    if not isinstance(nodes, list):
        return
    sealed = {
        step.get("id"): step["config"] for step in compiled.get("steps") or []
        if isinstance(step, dict) and isinstance(step.get("config"), dict)
        and _invoke_action_from_step(step) in bound_actions
    }
    for node in nodes:
        config = node.get("config") if isinstance(node, dict) else None
        if not isinstance(config, dict):
            continue
        node_action = str(config.get("action") or config.get("tool_action") or "").strip()
        if node_action not in bound_actions:
            if node_action and invoke_action_requires_write_approval(node_action):
                raise CapabilityBindingRequired("The workflow graph contains a write outside the reviewed step")
            continue
        reviewed = sealed.get(node.get("id"))
        if reviewed is None or str(reviewed.get("action") or reviewed.get("tool_action") or "").strip() != node_action:
            raise CapabilityBindingRequired("The workflow graph does not match its reviewed steps")
        if config is reviewed:
            continue
        if ({key: config.get(key) or None for key in _INPUT_KEYS} != reviewed_inputs.get(node.get("id"))
                or foreign_connector(config)):
            raise CapabilityBindingRequired("The workflow graph changed the reviewed step inputs")
        for key in _INPUT_KEYS:
            config.pop(key, None)
        config["params"] = safe_normalize_stored_dict(reviewed, key="params")
        config["connector_id"] = reviewed["connector_id"]


def _prepared_binding_scope(scope: BindingScope, prepared_plan: dict[str, Any], *, version: int) -> dict[str, Any]:
    """The prepared revision's sealed scope, when it is exactly this Objective revision's."""
    impact = prepared_plan.get("estimated_impact")
    binding = impact.get("capabilityInputBinding") if isinstance(impact, dict) else None
    bound_scope = binding.get("scope") if isinstance(binding, dict) else None
    if (
        not isinstance(bound_scope, dict) or binding.get("version") != version
        or prepared_plan.get("id") != scope.revision_id
        or prepared_plan.get("org_id") != scope.org_id or prepared_plan.get("goal_id") != scope.objective_id
        or impact.get("bindingDispatchable") is not False
        or impact.get("environmentId") != scope.environment_id
        or impact.get("bindingParentId") != bound_scope.get("revision_id")
        or any(bound_scope.get(key) != val for key, val in asdict(scope).items() if key != "revision_id")
    ):
        raise CapabilityBindingRequired("Prepared binding does not match the exact Objective revision")
    _uuid(bound_scope["revision_id"])
    return bound_scope


def compile_objective_approval_candidate(
    *, scope: BindingScope, prepared_plan: dict[str, Any], definition: dict[str, Any],
) -> dict[str, Any]:
    """Materialize a prepared revision for the existing approval authority.

    The caller must load the current authorized revision from Core. This pure
    step grants no approval and does not allow a draft to dispatch.
    """
    from copy import deepcopy

    from app.services.canvas_write_gate import _iter_definition_steps, _invoke_action_from_step
    from app.services.workflow_approval_scope import seal_approval_scope
    from app.services.write_approval_fingerprints import write_target_fingerprint

    impact = prepared_plan.get("estimated_impact")
    binding = impact.get("capabilityInputBinding") if isinstance(impact, dict) else None
    if isinstance(binding, dict) and binding.get("version") == 2:
        return _compile_governed_write_candidate(scope=scope, prepared_plan=prepared_plan, definition=definition)
    bound_scope = _prepared_binding_scope(scope, prepared_plan, version=1)
    action = "freshservice.tickets.update_status"
    if binding.get("action") != action:
        raise CapabilityBindingRequired("Prepared binding does not match the exact Objective revision")
    _stamp(binding.get("connector_revision"))
    workspace = _provider_id(binding.get("provider_workspace_id"))
    provider_client = _provider_id(binding.get("provider_client_id"))
    record = _provider_id(binding.get("record_id"))
    status = binding.get("target_status")
    observed_status = _provider_id(binding.get("observed_status"))
    due_by = canonical_sla_deadline(binding.get("due_by"))
    if type(status) is not int or status not in STATUS_NAMES or status == observed_status:
        raise CapabilityBindingRequired("Prepared binding has no valid target transition")
    args = {"connector_id": _uuid(binding.get("connector_id")), "ticket_id": record, "status": status}

    compiled = deepcopy(definition)
    original = seal_approval_scope(compiled)
    if original["allowed_external_step_types"] or original["allowed_invoke_actions"] != [action]:
        raise CapabilityBindingRequired("The workflow does not contain exactly the bound write capability")
    nodes = [step for step in _iter_definition_steps(compiled) if _invoke_action_from_step(step) == action]
    step_ids = {step.get("id") for step in nodes if isinstance(step.get("id"), str) and step.get("id")}
    if len(step_ids) != 1 or any(step.get("id") not in step_ids for step in nodes):
        raise CapabilityBindingRequired("The workflow contains ambiguous copies of the bound write")
    graph = compiled.get("graph")
    graph_nodes = graph.get("nodes") or [] if isinstance(graph, dict) else []
    for representation in (compiled.get("steps") or [], graph_nodes):
        if sum(isinstance(step, dict) and step.get("id") in step_ids for step in representation) > 1:
            raise CapabilityBindingRequired("The workflow repeats the bound write")
    def foreign_connector(config: dict[str, Any]) -> bool:
        # Marketplace pre-wires the customer's connector on each ticket step; readiness
        # and ordinary runs need it. Only that exact connector may already be set.
        preset = config.get("connector_id")
        if preset is None or preset == "":
            return False
        try:
            return str(UUID(str(preset))) != args["connector_id"]
        except (TypeError, ValueError):
            return True

    read_actions = {"freshservice.tickets.get", "freshservice.tickets.activities"}
    # The reviewed steps' inputs before sealing; each graph copy must match them.
    reviewed_inputs = {
        step.get("id"): {key: step["config"].get(key) or None for key in _INPUT_KEYS}
        for step in compiled.get("steps") or []
        if isinstance(step, dict) and isinstance(step.get("config"), dict)
        and _invoke_action_from_step(step) in read_actions | {action}
    }

    for step in nodes:
        config = step.get("config")
        if (not isinstance(config, dict) or config.get("params") or config.get("args")
                or foreign_connector(config) or config.get("paramSources")
                or config.get("param_sources") != {"ticket_id": "$TICKET_ID", "status": "$TARGET_STATUS"}):
            raise CapabilityBindingRequired("The workflow changed its required write inputs")
        config.pop("param_sources")
        config["params"] = dict(args)
        config["connector_id"] = args["connector_id"]

    # The existing SLA Rescue workflow reads the same ticket before its
    # approved write. Do not leave those reads to ambient parameters or the
    # provider's default connector selection.
    for step in _iter_definition_steps(compiled):
        read_action = _invoke_action_from_step(step)
        if read_action not in read_actions:
            continue
        config = step.get("config")
        sources = config.get("param_sources") if isinstance(config, dict) else None
        allowed = {"ticket_id", "include"} if read_action == "freshservice.tickets.get" else {"ticket_id"}
        if (not isinstance(sources, dict) or not set(sources) <= allowed
                or sources.get("ticket_id") != "$TICKET_ID"
                or ("include" in sources and sources["include"] != "stats")
                or config.get("params") or config.get("args") or config.get("paramSources")
                or foreign_connector(config)):
            raise CapabilityBindingRequired("The workflow changed its required ticket read inputs")
        config["params"] = {"connector_id": args["connector_id"], "ticket_id": record}
        if "include" in sources:
            config["params"]["include"] = "stats"
        config["connector_id"] = args["connector_id"]
        config.pop("param_sources")

    _seal_graph_copies(compiled, reviewed_inputs, bound_actions=read_actions | {action},
                       foreign_connector=foreign_connector)

    # The existing approval digest covers this metadata and the materialized
    # definition. Posting the returned metadata is not a valid execute request.
    compiled["_core_objective_binding"] = {
        "version": 1, "scope": asdict(scope), "parentRevisionId": bound_scope["revision_id"],
        "action": action, "connectorRevision": binding["connector_revision"],
        "providerWorkspaceId": workspace, "providerClientId": provider_client,
        "observedStatus": observed_status, "dueBy": due_by, "arguments": args,
    }
    approval_scope = seal_approval_scope(compiled)
    fingerprint = write_target_fingerprint(invoke_action=action, payload=args)
    if not fingerprint or not approval_scope["allowed_write_targets"] or any(
        target != {"invoke_action": action, "fingerprint": fingerprint}
        for target in approval_scope["allowed_write_targets"]
    ):
        raise CapabilityBindingRequired("The existing approval authority could not seal the exact write")
    return {"definition": compiled, "approval_scope": approval_scope}


_PLACEHOLDER = re.compile(r"\$[A-Z][A-Z0-9_]{0,63}")


def _foreign_connector_check(connector_id: str):
    def foreign_connector(config: dict[str, Any]) -> bool:
        # Marketplace pre-wires the customer's connector on each step; only that exact one may be set.
        preset = config.get("connector_id")
        if preset is None or preset == "":
            return False
        try:
            return str(UUID(str(preset))) != connector_id
        except (TypeError, ValueError):
            return True
    return foreign_connector


def _placeholders(value: Any) -> set[str]:
    if isinstance(value, str):
        return {value} if _PLACEHOLDER.fullmatch(value) else set()
    if isinstance(value, dict):
        return set().union(*(_placeholders(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(_placeholders(v) for v in value)) if value else set()
    return set()


def _sealed_governed_write(binding: dict[str, Any]) -> tuple[Any, dict[str, Any], str | None]:
    """Re-check a stored version 2 binding against today's capability contract."""
    from app.services.objective_write_contract import WriteContractUnavailable, record_id, validate_arguments

    contract = _contract(binding.get("action"))
    connector_id = _uuid(binding.get("connector_id"))
    _stamp(binding.get("connector_revision"))
    try:
        arguments = validate_arguments(contract, binding.get("arguments"), connector_id=connector_id)
        record = record_id(contract, arguments)
    except WriteContractUnavailable as exc:
        raise CapabilityBindingRequired(str(exc)) from exc
    observed = binding.get("observed_digest")
    if (arguments != binding.get("arguments") or record != binding.get("record_id")
            or (record is None) != (binding.get("read_action") is None)
            or (record is not None and binding.get("read_action") != contract.read_action)
            or (record is None) != (observed is None)
            or (observed is not None and not (isinstance(observed, str) and re.fullmatch(r"[0-9a-f]{64}", observed)))):
        raise CapabilityBindingRequired("Prepared binding no longer satisfies the write's capability contract")
    return contract, arguments, record


def _compile_governed_write_candidate(
    *, scope: BindingScope, prepared_plan: dict[str, Any], definition: dict[str, Any],
) -> dict[str, Any]:
    """Version 2 of ``compile_objective_approval_candidate``: any write with a capability contract.

    The workflow's write step must take each confirmed argument from its own
    ``$PLACEHOLDER``; those placeholders are replaced by the confirmed literals. A
    step that reads the record the write changes, with the contract's read action,
    is bound to the same record and connector. Any other step that would consume a
    confirmed placeholder cannot be bound, so the candidate is refused.
    """
    from copy import deepcopy

    from app.services.canvas_write_gate import _iter_definition_steps, _invoke_action_from_step
    from app.services.workflow_approval_scope import seal_approval_scope
    from app.services.write_approval_fingerprints import write_target_fingerprint

    bound_scope = _prepared_binding_scope(scope, prepared_plan, version=2)
    binding = prepared_plan["estimated_impact"]["capabilityInputBinding"]
    contract, args, record = _sealed_governed_write(binding)
    action, connector_id = contract.action, args.get("connector_id") or _uuid(binding.get("connector_id"))
    foreign_connector = _foreign_connector_check(connector_id)
    read_action = contract.read_action if record is not None else None
    bound_actions = {action} | ({read_action} if read_action else set())

    compiled = deepcopy(definition)
    original = seal_approval_scope(compiled)
    if original["allowed_external_step_types"] or original["allowed_invoke_actions"] != [action]:
        raise CapabilityBindingRequired("The workflow does not contain exactly the bound write capability")
    nodes = [step for step in _iter_definition_steps(compiled) if _invoke_action_from_step(step) == action]
    step_ids = {step.get("id") for step in nodes if isinstance(step.get("id"), str) and step.get("id")}
    if len(step_ids) != 1 or any(step.get("id") not in step_ids for step in nodes):
        raise CapabilityBindingRequired("The workflow contains ambiguous copies of the bound write")
    graph = compiled.get("graph")
    graph_nodes = graph.get("nodes") or [] if isinstance(graph, dict) else []
    for representation in (compiled.get("steps") or [], graph_nodes):
        if sum(isinstance(step, dict) and step.get("id") in step_ids for step in representation) > 1:
            raise CapabilityBindingRequired("The workflow repeats the bound write")

    reviewed_inputs = {
        step.get("id"): {key: step["config"].get(key) or None for key in _INPUT_KEYS}
        for step in compiled.get("steps") or []
        if isinstance(step, dict) and isinstance(step.get("config"), dict)
        and _invoke_action_from_step(step) in bound_actions
    }

    confirmed = {key for key in args if key != "connector_id"}
    placeholder_for: dict[str, str] | None = None
    for step in nodes:
        config = step.get("config")
        sources = config.get("param_sources") if isinstance(config, dict) else None
        if (not isinstance(config, dict) or config.get("params") or config.get("args")
                or foreign_connector(config) or config.get("paramSources")
                or not isinstance(sources, dict) or set(sources) != confirmed
                or not all(isinstance(v, str) and _PLACEHOLDER.fullmatch(v) for v in sources.values())
                or len(set(sources.values())) != len(sources)
                or (placeholder_for is not None and placeholder_for != sources)):
            raise CapabilityBindingRequired("The workflow changed its required write inputs")
        placeholder_for = dict(sources)
        config.pop("param_sources")
        config["params"] = dict(args)
        config["connector_id"] = connector_id
    assert placeholder_for is not None
    confirmed_placeholders = set(placeholder_for.values())
    record_placeholder = placeholder_for.get(contract.record_param) if record is not None else None

    for step in _iter_definition_steps(compiled):
        step_action = _invoke_action_from_step(step)
        if step_action == action:
            continue
        config = step.get("config")
        if not isinstance(config, dict):
            continue
        consumed = set().union(*(_placeholders(config.get(key)) for key in _INPUT_KEYS))
        if step_action != read_action:
            if consumed & confirmed_placeholders:
                raise CapabilityBindingRequired("A workflow step uses a confirmed input it cannot be bound to")
            continue
        sources = config.get("param_sources")
        if (sources != {contract.read_record_param: record_placeholder}
                or config.get("params") or config.get("args") or config.get("paramSources")
                or foreign_connector(config)):
            raise CapabilityBindingRequired("The workflow changed its required record read inputs")
        config.pop("param_sources")
        config["params"] = {"connector_id": connector_id, contract.read_record_param: args[contract.record_param]}
        config["connector_id"] = connector_id

    _seal_graph_copies(compiled, reviewed_inputs, bound_actions=bound_actions, foreign_connector=foreign_connector)
    for node in graph_nodes:
        config = node.get("config") if isinstance(node, dict) else None
        if (isinstance(config, dict)
                and str(config.get("action") or config.get("tool_action") or "").strip() not in bound_actions
                and set().union(*(_placeholders(config.get(key)) for key in _INPUT_KEYS)) & confirmed_placeholders):
            raise CapabilityBindingRequired("A workflow step uses a confirmed input it cannot be bound to")

    compiled["_core_objective_binding"] = {
        "version": 2, "scope": asdict(scope), "parentRevisionId": bound_scope["revision_id"],
        "action": action, "connectorRevision": binding["connector_revision"],
        "arguments": args, "recordId": record, "readAction": read_action,
        "observedDigest": binding.get("observed_digest"),
    }
    approval_scope = seal_approval_scope(compiled)
    fingerprint = write_target_fingerprint(invoke_action=action, payload=args)
    if not fingerprint or not approval_scope["allowed_write_targets"] or any(
        target != {"invoke_action": action, "fingerprint": fingerprint}
        for target in approval_scope["allowed_write_targets"]
    ):
        raise CapabilityBindingRequired("The existing approval authority could not seal the exact write")
    return {"definition": compiled, "approval_scope": approval_scope}


def recheck_prepared_connector(client: Any, scope: BindingScope, marker: dict[str, Any]) -> None:
    """At execute: the sealed connector is still authorized and unchanged, for either binding version."""
    connector_id = _uuid((marker.get("arguments") or {}).get("connector_id"))
    if marker.get("version") == 2:
        revision = _scope_for_governed_write(client, scope, connector_id, _contract(marker.get("action")))
        if revision != _stamp(marker.get("connectorRevision")).isoformat():
            raise CapabilityBindingRequired("Prepared Objective approval snapshot changed")
        return
    connector = _scope_for_freshservice(client, scope, connector_id)
    if ((connector.revision, connector.workspace_id, connector.client_id)
            != (_stamp(marker.get("connectorRevision")).isoformat(),
                marker.get("providerWorkspaceId"), marker.get("providerClientId"))):
        raise CapabilityBindingRequired("Prepared Objective approval snapshot changed")


def verify_governed_write_before_dispatch(ctx: Any, params: dict[str, Any], marker: dict[str, Any]) -> None:
    """Re-verify a sealed version 2 write just before dispatch commits; a refusal sends nothing.

    * the same organization, environment and connector the write was sealed for;
    * the connector is still active, managed and at the sealed revision, for the
      action's own system;
    * the request carries exactly the sealed arguments;
    * when the write changes a record, the governed catalog read on that connector
      still finds it.
    """
    from app.services.sealed_read_execution import invoke_compiled_read
    from app.services.tool_types import ToolValidationError

    def refuse(code: str, message: str) -> ToolValidationError:
        return ToolValidationError(message, code=f"governed_binding_{code}")

    scope = marker.get("scope") if isinstance(marker, dict) else None
    args = marker.get("arguments") if isinstance(marker, dict) else None
    if not isinstance(scope, dict) or not isinstance(args, dict) or marker.get("version") != 2:
        raise refuse("tenant", "The sealed Objective write is incomplete")
    try:
        contract, sealed_args, record = _sealed_governed_write({
            "action": marker.get("action"), "connector_id": args.get("connector_id"),
            "connector_revision": marker.get("connectorRevision"), "arguments": args,
            "record_id": marker.get("recordId"), "read_action": marker.get("readAction"),
            "observed_digest": marker.get("observedDigest"),
        })
    except CapabilityBindingRequired as exc:
        raise refuse("contract", "The sealed write no longer satisfies its capability contract") from exc
    connector_id = _uuid(args.get("connector_id"))
    if (str(params.get("connector_id") or "") != connector_id
            or scope.get("org_id") != ctx.org_id or scope.get("environment_name") != ctx.environment_name):
        raise refuse("tenant", "This write is not for the organization, environment or connector that was approved")
    connector = get_connector(ctx.client, ctx.org_id, connector_id, environment_name=ctx.environment_name)
    config = (connector or {}).get("config")
    try:
        same_revision = _stamp((connector or {}).get("updated_at")) == _stamp(marker.get("connectorRevision"))
    except CapabilityBindingRequired:
        same_revision = False
    if (not connector or connector.get("id") != connector_id or connector.get("org_id") != ctx.org_id
            or connector.get("environment") != ctx.environment_name
            or (connector.get("vendor") or connector.get("type")) != contract.vendor
            or connector.get("status") not in ACTIVE_CONNECTOR_STATUSES
            or not isinstance(config, dict) or config.get("auth_provider") != "managed" or not same_revision):
        raise refuse("connector", "The approved connection changed after approval")
    if digest_plan_args({**params, "connector_id": connector_id}) != digest_plan_args(sealed_args):
        raise refuse("arguments", "This write is not the change that was approved")
    if record is None:
        return
    try:
        result = invoke_compiled_read(ctx, contract.read_action,
                                      _record_read_params(contract, connector_id, record))
    except ToolError as exc:
        raise refuse("record", "The connected system did not confirm the approved record before the write") from exc
    if (not getattr(result, "success", False) or getattr(result, "connector_id", None) != connector_id
            or not isinstance(getattr(result, "data", None), dict) or not result.data):
        raise refuse("record", "The connected system did not confirm the approved record before the write")
    if not _record_open(contract, result.data):
        raise refuse("record", "The approved record is no longer open")
