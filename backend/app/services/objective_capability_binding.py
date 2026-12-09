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
            return stamp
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
    bound_scope = binding.get("scope") if isinstance(binding, dict) else None
    action = "freshservice.tickets.update_status"
    if (
        not isinstance(bound_scope, dict) or binding.get("version") != 1
        or binding.get("action") != action or prepared_plan.get("id") != scope.revision_id
        or prepared_plan.get("org_id") != scope.org_id or prepared_plan.get("goal_id") != scope.objective_id
        or impact.get("bindingDispatchable") is not False
        or impact.get("environmentId") != scope.environment_id
        or impact.get("bindingParentId") != bound_scope.get("revision_id")
        or any(bound_scope.get(key) != val for key, val in asdict(scope).items() if key != "revision_id")
    ):
        raise CapabilityBindingRequired("Prepared binding does not match the exact Objective revision")
    _uuid(bound_scope["revision_id"])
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
    for step in nodes:
        config = step.get("config")
        if (not isinstance(config, dict) or config.get("params") or config.get("args")
                or config.get("connector_id") or config.get("paramSources")
                or config.get("param_sources") != {"ticket_id": "$TICKET_ID", "status": "$TARGET_STATUS"}):
            raise CapabilityBindingRequired("The workflow changed its required write inputs")
        config.pop("param_sources")
        config["params"] = dict(args)
        config["connector_id"] = args["connector_id"]

    # The existing SLA Rescue workflow reads the same ticket before its
    # approved write. Do not leave those reads to ambient parameters or the
    # provider's default connector selection.
    read_actions = {"freshservice.tickets.get", "freshservice.tickets.activities"}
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
                or config.get("connector_id")):
            raise CapabilityBindingRequired("The workflow changed its required ticket read inputs")
        config["params"] = {"connector_id": args["connector_id"], "ticket_id": record}
        if "include" in sources:
            config["params"]["include"] = "stats"
        config["connector_id"] = args["connector_id"]
        config.pop("param_sources")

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


def _verify_bound_freshservice_state(
    ctx: ToolContext, *, approved_definition: dict[str, Any], invoke_args: dict[str, Any], after_write: bool,
):
    """Check the current provider record under the live, sealed run authority."""
    from app.services.canvas_write_gate import require_approved_authority_run
    from app.services.outcome_verification import VerificationEvidence
    from app.services.workflow_approval_scope import require_unchanged_objective_write_scope

    action = "freshservice.tickets.update_status"
    read_action = "freshservice.tickets.get"

    def unverified(reason: str, *, attempted: bool = False) -> VerificationEvidence:
        return VerificationEvidence(False, "entity_get+field_assert", action=action, read_action=read_action,
                                    detail=reason, follow_up_attempted=attempted)

    attempted = False
    try:
        marker = approved_definition["_core_objective_binding"]
        scope = BindingScope(**marker["scope"])
        if (scope.org_id, scope.actor_id, scope.environment_name) != (ctx.org_id, ctx.actor_id, ctx.environment_name):
            return unverified("scope_changed")
        connector = _uuid(invoke_args.get("connector_id"))
        record = _provider_id(invoke_args.get("ticket_id"))
        status = invoke_args.get("status")
        if type(status) is not int or status not in STATUS_NAMES:
            return unverified("invalid_target_status")
        if ctx.connector_id and ctx.connector_id != connector:
            return unverified("scope_changed")

        def check_authority() -> _ConnectorScope:
            live_run = require_approved_authority_run(
                client=ctx.client, org_id=ctx.org_id, run_id=ctx.run_id, authority_ref=str(ctx.run_id or ""),
            )
            require_unchanged_objective_write_scope(
                original_definition=approved_definition, fresh_run=live_run, invoke_action=action,
                invoke_params=invoke_args,
            )
            return _scope_for_freshservice(ctx.client, scope, connector)

        expected = _ConnectorScope(_stamp(marker["connectorRevision"]).isoformat(),
                                   _provider_id(marker["providerWorkspaceId"]), _provider_id(marker["providerClientId"]))
        if check_authority() != expected:
            return unverified("scope_changed")
        attempted = True
        result = _freshservice_tickets_get(ctx, {"connector_id": connector, "ticket_id": record})
        ticket = result.data.get("ticket") if isinstance(result.data, dict) else None
        if (not result.success or result.connector_id != connector or not isinstance(ticket, dict)
                or _provider_id(ticket.get("id")) != record
                or _provider_id(ticket.get("workspace_id")) != expected.workspace_id
                or _provider_id(ticket.get("client_id")) != expected.client_id):
            return unverified("entity_id_mismatch", attempted=True)
        expected_status = status if after_write else _provider_id(marker["observedStatus"])
        if _provider_id(ticket.get("status")) != expected_status:
            return unverified("field_value_mismatch", attempted=True)
        if not after_write and canonical_sla_deadline(ticket.get("due_by")) != canonical_sla_deadline(marker.get("dueBy")):
            return unverified("deadline_changed", attempted=True)
        if check_authority() != expected:
            return unverified("scope_changed", attempted=True)
    except Exception:
        # An uncertain or malformed readback must never fall back to the PUT response.
        return unverified("scoped_readback_unavailable", attempted=attempted)
    return VerificationEvidence(True, "entity_get+field_assert", action=action, read_action=read_action,
                                resource_id=str(record), field="status", expected=str(expected_status),
                                observed=str(expected_status), effect="updated" if after_write else None,
                                follow_up_attempted=True)


def readback_bound_freshservice_write(
    ctx: ToolContext, *, approved_definition: dict[str, Any], invoke_args: dict[str, Any],
):
    """Return scoped source evidence, never a receipt or an execution permit."""
    return _verify_bound_freshservice_state(
        ctx, approved_definition=approved_definition, invoke_args=invoke_args, after_write=True,
    )


def require_bound_freshservice_dispatch_precondition(
    ctx: ToolContext, *, approved_definition: dict[str, Any], invoke_args: dict[str, Any],
) -> None:
    from app.services.tool_types import ToolValidationError

    evidence = _verify_bound_freshservice_state(
        ctx, approved_definition=approved_definition, invoke_args=invoke_args, after_write=False,
    )
    if not evidence.verified:
        raise ToolValidationError(
            "The approved Objective or source state changed before dispatch",
            code="objective_binding_precondition_failed",
        )

def compile_current_fixture_objective(
    client: Any, settings: Any, *, scope: BindingScope, definition: dict[str, Any],
) -> dict[str, Any]:
    """Compile only from current server-owned state in the existing isolated test lane."""
    from app.services.core_trusted_play_delivery import eligible

    if not eligible(settings):
        raise CapabilityBindingRequired("Prepared Objective execution is not enabled here")
    objective = load_objective(client, scope.org_id, scope.objective_id)
    plan = (objective or {}).get("plan") or {}
    candidate = compile_objective_approval_candidate(scope=scope, prepared_plan=plan, definition=definition)
    marker = candidate["definition"]["_core_objective_binding"]
    current = _scope_for_freshservice(client, scope, marker["arguments"]["connector_id"])
    if current != _ConnectorScope(
        _stamp(marker["connectorRevision"]).isoformat(),
        marker["providerWorkspaceId"], marker["providerClientId"],
    ):
        raise CapabilityBindingRequired("The selected connector or provider scope changed")
    return candidate
