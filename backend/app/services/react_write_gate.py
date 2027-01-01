"""Block ReAct from executing connector writes without the chat approval gate.

Governed chat writes go through ``format_write_approval_message`` + ``awaiting_confirm``
before ``execute_plan`` → ``invoke_tool``. ReAct previously called ``execute_tool``
directly for writes (live 2026-07-10 apollo_lists_create), which is invoke_tool-governed
but not user-approval-governed. This module closes that gap.

Authority for “is this a write?” is the connector action catalog (kind + scopes +
destructive / requires_approval flags) — not a name-pattern early-return that treated
``kind=advanced`` as non-mutating and skipped the suffix fallback.
"""
from __future__ import annotations

from typing import Any
from uuid import uuid4

from app.services.chat_connector_models import ConnectorActionPlan
from app.services.catalog_write_authority import (
    action_name_indicates_write,
    catalog_action_requires_write_approval,
    catalog_scopes_indicate_mutation,
    find_matrix_entry_for_tool_registry_key,
    invoke_action_requires_write_approval,
    matrix_entry_requires_write_approval,
)
from app.services.connector_action_workflows import format_write_approval_message
from app.core.logging import get_logger
from app.core.safe_dict import safe_normalize_stored_dict
from app.services.spoken_write_approval import stamp_pending_write_binding

logger = get_logger(__name__)

WRITE_APPROVAL_REQUIRED = "write_approval_required"
WRITE_COMMIT_INTERRUPTED = "write_commit_interrupted"
_WRITE_INTERRUPT_SIGNALS = frozenset(
    {
        "stop",
        "cancel",
        "barge_in",
        "true_interrupt",
        "interrupt",
        "aborted",
        "hold_commit",
        "yes_wait",
    }
)


def interrupt_blocks_write_commit(
    interrupt: dict[str, Any] | None = None,
    task_state: dict[str, Any] | None = None,
) -> bool:
    """True when barge-in/stop arrived before WRITE commit. Never speculative-cancel READs."""
    payload: dict[str, Any] = interrupt if isinstance(interrupt, dict) else {}
    if not payload and isinstance(task_state, dict):
        nested = task_state.get("interrupt")
        payload = nested if isinstance(nested, dict) else {}
    signal = str(
        payload.get("signal") or payload.get("reason") or payload.get("type") or ""
    ).strip().lower()
    if signal in _WRITE_INTERRUPT_SIGNALS:
        return True
    if isinstance(task_state, dict):
        if str(task_state.get("last_pending_reply_intent") or "") == "hold_commit":
            return True
        if str(task_state.get("spoken_write_decision") or "") == "hold_commit":
            return True
    return False


# Platform writes that must use the same chat approval gate as connector writes.
# Explicit allowlist (Wave 1 / PR #90 pattern) — not a blanket assistant_* skip.
PLATFORM_WRITE_TOOLS = frozenset(
    {
        "assistant_create_workflow",
        "assistant_execute_workflow",
        "assistant_run_agent_task",
        "assistant_start_goal",
    }
)

PLATFORM_PENDING_TASK_TYPES = frozenset(
    {
        "create_agent",
        "create_assignment",
        "create_workflow",
        "execute_workflow",
        "run_agent_task",
        "start_goal",
    }
)

# Re-export for callers that imported helpers from this module.
__all__ = (
    "PLATFORM_PENDING_TASK_TYPES",
    "PLATFORM_WRITE_TOOLS",
    "WRITE_APPROVAL_REQUIRED",
    "WRITE_COMMIT_INTERRUPTED",
    "block_react_write_execution",
    "interrupt_blocks_write_commit",
    "catalog_action_requires_write_approval",
    "catalog_scopes_indicate_mutation",
    "first_structured_connector_plan_from_react",
    "invoke_action_is_write",
    "invoke_action_requires_write_approval",
    "materialize_react_platform_write_approval_turn",
    "materialize_react_write_approval_turn",
    "pending_write_from_react",
    "plan_from_react_tool_call",
    "plan_from_react_write",
    "resolve_user_write_approval_required",
    "tool_requires_user_write_approval",
)


def invoke_action_is_write(invoke_action: str) -> bool:
    """Backward-compatible alias — delegates to catalog_write_authority."""
    return action_name_indicates_write(invoke_action)


def tool_requires_user_write_approval(
    tool_name: str,
    registry: Any,
    *,
    connected_integrations: list[str] | None = None,
    query: str = "",
    classification: dict[str, Any] | None = None,
    args: dict[str, Any] | None = None,
) -> tuple[bool, str, str, str]:
    """Return (is_write_action, invoke_action, integration, label).

    Catalog classification only — use ``resolve_user_write_approval_required`` when
    deciding whether to block execution for a specific user/org.
    """
    name = str(tool_name or "").strip()
    if not name:
        return False, "", "", ""
    if name.startswith("mcp_"):
        meta = None
        if registry is not None and hasattr(registry, "get_mcp_tool_meta"):
            meta = registry.get_mcp_tool_meta(name)
        if not isinstance(meta, dict):
            return False, f"mcp.{name}", "mcp", name.replace("mcp_", "").replace("_", " ")
        from app.services.catalog_write_authority import mcp_tool_requires_write_approval

        requires = mcp_tool_requires_write_approval(
            capability_tier=str(meta.get("capability_tier") or "") or None,
            requires_approval=meta.get("requires_approval"),
            read_only_hint=meta.get("read_only_hint"),
            destructive_hint=meta.get("destructive_hint"),
            tool_name=str(meta.get("tool_name") or meta.get("remote_tool_name") or name.replace("mcp_", "", 1)),
        )
        label = str(meta.get("label") or meta.get("description") or name)
        return requires, f"mcp.{name}", "mcp", label

    from app.capability_ontology.registry import get_capability
    from app.capability_ontology.tool_bridge import is_capability_tool_name, resolve_capability_tool_execution
    from app.connectors.action_catalog.tool_aliases import catalog_tool_is_implemented
    from app.services.tool_service import list_registered_actions

    if is_capability_tool_name(name):
        from app.capability_ontology.conversational_grace import resolved_capability_label

        resolution = resolve_capability_tool_execution(
            name,
            connected_integrations=connected_integrations,
            query=query,
            classification=classification,
            args=args,
        )
        definition = get_capability(resolution.capability_id)
        label = (
            resolved_capability_label(definition, resolution)
            if definition
            else name.replace("_", " ")
        )
        if resolution.ok and resolution.resolved_action:
            invoke_action = resolution.resolved_action
            requires = invoke_action_requires_write_approval(invoke_action)
            return (
                requires,
                invoke_action,
                resolution.resolved_vendor or "capability",
                label,
            )
        if definition and definition.kind in {"write", "advanced"}:
            registered = set(list_registered_actions())
            connected = {str(c).strip().lower() for c in (connected_integrations or []) if str(c).strip()}
            for binding in definition.bindings:
                if connected and binding.vendor not in connected:
                    continue
                if catalog_tool_is_implemented(binding.action_key, registered):
                    if invoke_action_requires_write_approval(binding.action_key):
                        return True, binding.action_key, binding.vendor, label
        return False, f"capability.{resolution.capability_id}", "capability", label

    if name in {"web_search", "browser_agent_read", "browser_agent_interact", "knowledge_base"}:
        return False, "", "", ""

    spec = registry.get_spec(name) if registry is not None else None
    invoke_action = str(getattr(spec, "invoke_action", "") or "")
    integration = str(getattr(spec, "integration", "") or "")
    label = name.replace("_", " ")

    # Platform writes: explicit allowlist (do not rely on suffix heuristics —
    # assistant.create_workflow / .execute_workflow / .run_agent_task would miss).
    if name in PLATFORM_WRITE_TOOLS:
        if not invoke_action and spec is not None:
            invoke_action = str(getattr(spec, "invoke_action", "") or "")
        if not invoke_action:
            invoke_action = f"assistant.{name.removeprefix('assistant_')}"
        if not integration:
            integration = "platform"
        if name == "assistant_create_workflow":
            label = "Create workflow"
        elif name == "assistant_execute_workflow":
            label = "Execute workflow"
        elif name == "assistant_run_agent_task":
            label = "Run agent task"
        elif name == "assistant_start_goal":
            label = "Start goal"
        return True, invoke_action, integration, label

    # Remaining assistant_* tools are read/status helpers — never gated.
    if name.startswith("assistant_"):
        return False, "", "", ""

    entry = find_matrix_entry_for_tool_registry_key(name)
    if entry is not None:
        requires = matrix_entry_requires_write_approval(entry)
        return (
            requires,
            entry.registry_key or entry.action_key or invoke_action,
            entry.connector_id or integration,
            entry.display_name or label,
        )

    # Registry-only tools with no catalog row — last-resort via shared authority.
    if invoke_action and invoke_action_requires_write_approval(invoke_action):
        return True, invoke_action, integration, label
    return False, invoke_action, integration, label


def resolve_user_write_approval_required(
    client: Any,
    org_id: str,
    user_id: str,
    tool_name: str,
    registry: Any,
    *,
    settings: Any | None = None,
    agent_id: str | None = None,
) -> tuple[bool, str, str, str]:
    """Return (requires_user_approval, invoke_action, integration, label)."""
    connected: list[str] = []
    if client is not None and str(org_id or "").strip():
        try:
            from app.services.tool_registry import get_tool_registry

            connected = get_tool_registry().list_connected_integrations(client, org_id)
        except Exception:  # noqa: BLE001
            connected = []

    is_write, invoke_action, integration, label = tool_requires_user_write_approval(
        tool_name,
        registry,
        connected_integrations=connected,
    )
    if not is_write:
        return False, invoke_action, integration, label
    if client is None or not str(org_id or "").strip() or not str(user_id or "").strip():
        return True, invoke_action, integration, label

    from app.services.hitl_policy_service import classify_action_kind, get_hitl_policy_service

    action_kind = classify_action_kind(
        invoke_action=invoke_action,
        tool_name=tool_name,
        label=label,
    )
    from app.services.agent_as_started import approval_at_start
    from app.services.org_approval_rules import SETTINGS_KEY, load_approval_rules, rules_from_settings

    def asks(rules: Any, policies: list[dict[str, Any]] | None = None) -> tuple[Any, Any]:
        return rules, get_hitl_policy_service(settings).resolve(
            client,
            org_id=str(org_id),
            user_id=str(user_id),
            action_kind=action_kind,
            rules=rules,
            policies=policies,
            strict=True,
        )

    try:
        asked = [asks(load_approval_rules(client, str(org_id), strict=True))]
        then = approval_at_start(org_id)
        if then is not None:  # A run that waited: a rule removed since it started still holds, and so does one added since.
            asked.append(asks(rules_from_settings({SETTINGS_KEY: then.get("rules")}), list(then.get("policies") or [])))
    except Exception as exc:  # noqa: BLE001 - an agent's own leave to act is not used under rules that aren't known
        logger.warning("write_approval_rules_unreadable org_id=%s error=%s", org_id, type(exc).__name__)
        return True, invoke_action, integration, label

    from app.connectors.action_catalog.registry import get_action_spec
    from app.services.agent_identity_service import identities_to_satisfy
    from app.services.write_governance import resolve_write_user_approval

    identities = identities_to_satisfy(client, str(org_id), str(agent_id)) if agent_id else [None]
    spec = get_action_spec(invoke_action) if invoke_action else None
    risk_class = str(getattr(spec, "risk_class", "") or "") if spec is not None else ""
    requires = any(
        resolve_write_user_approval(
            is_write=True,
            invoke_action=invoke_action,
            action_kind=action_kind,
            hitl=decision,
            identity=identity,
            risk_class=risk_class,
            rules=rules,
        )[0]
        for identity in identities
        for rules, decision in asked
    )

    return requires, invoke_action, integration, label


def block_react_write_execution(
    tool_name: str,
    args: dict[str, Any] | None,
    registry: Any,
    *,
    client: Any = None,
    org_id: str | None = None,
    user_id: str | None = None,
    agent_id: str | None = None,
    settings: Any | None = None,
    user_message: str = "",
    connected_integrations: list[str] | None = None,
    task_state: dict[str, Any] | None = None,
    interrupt: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """If this ReAct tool call needs user approval per HITL policy, block execution."""
    from app.services.hitl_policy_service import classify_action_kind

    if interrupt_blocks_write_commit(interrupt, task_state):
        is_write_early, invoke_early, _, _ = tool_requires_user_write_approval(tool_name, registry)
        if is_write_early:
            return {
                "success": False,
                "tool": tool_name,
                "action": invoke_early,
                "error_code": WRITE_COMMIT_INTERRUPTED,
                "error": "Stopped before sending. The write was not executed.",
                "provider_invoked": False,
                "observation_status": "write_commit_interrupted",
            }

    is_write_probe, invoke_probe, _, label_probe = tool_requires_user_write_approval(
        tool_name, registry
    )
    action_kind = classify_action_kind(
        invoke_action=invoke_probe,
        tool_name=tool_name,
        label=label_probe,
    )
    if client is not None and org_id and agent_id and is_write_probe:
        from app.services.agent_identity_service import (
            AGENT_IDENTITY_DENIED,
            AGENT_SPEND_LIMIT_EXCEEDED,
            AgentIdentityDeniedError,
            AgentSpendLimitExceededError,
            enforce_agent_identity_before_tool,
        )

        try:
            enforce_agent_identity_before_tool(
                client,
                str(org_id),
                agent_id,
                tool_name=tool_name,
                invoke_action=invoke_probe,
                action_kind=action_kind,
                actor_id=user_id,
            )
        except AgentSpendLimitExceededError as exc:
            return {
                "success": False,
                "tool": tool_name,
                "action": invoke_probe,
                "error_code": AGENT_SPEND_LIMIT_EXCEEDED,
                "error": (
                    f"Agent spend limit exceeded ({exc.dimension}): "
                    f"daily limit {exc.limit}, current usage {exc.used}."
                ),
                "pending_approval": False,
            }
        except AgentIdentityDeniedError as exc:
            return {
                "success": False,
                "tool": tool_name,
                "action": invoke_probe,
                "error_code": AGENT_IDENTITY_DENIED,
                "error": str(exc),
                "pending_approval": False,
            }

    if client is not None and org_id and user_id:
        requires, invoke_action, integration, label = resolve_user_write_approval_required(
            client,
            org_id,
            user_id,
            tool_name,
            registry,
            settings=settings,
            agent_id=agent_id,
        )
    else:
        requires, invoke_action, integration, label = tool_requires_user_write_approval(
            tool_name, registry
        )
    from app.connectors.action_catalog.f1_write_slice import is_f1_write_action, requires_write_approval_always

    if requires_write_approval_always(invoke_action or invoke_probe):
        requires = True
        invoke_action = invoke_action or invoke_probe
    if not requires:
        return None
    raw_args = dict(args or {})
    # Explicit approval tokens are reserved for Approvals-queue / future wiring —
    # chat confirmation uses pending_task, not a model-supplied approval_id.
    raw_args.pop("approval_id", None)
    raw_args.pop("approvalId", None)
    compile_message = str(user_message or "")
    capability_user_message: str | None = None
    from app.capability_ontology.tool_bridge import is_capability_tool_name, resolve_capability_tool_execution

    if is_f1_write_action(invoke_action):
        from types import SimpleNamespace as _NS

        from app.services.approval_expectation import current_environment
        from app.services.tool_types import ToolContext
        from app.services.write_preflight import compile_write_for_context

        proof = compile_write_for_context(
            ctx=ToolContext(
                settings=settings or _NS(),
                client=client,
                org_id=str(org_id or ""),
                actor_id=str(user_id or ""),
                environment_name=current_environment(),
            ),
            invoke_action=invoke_action,
            args=raw_args,
            user_message=compile_message,
            connected_integrations=connected_integrations,
            task_state=task_state,
        )
        if not proof.ok:
            return {
                "success": False,
                "tool": tool_name,
                "action": invoke_action,
                "integration": integration,
                "label": label,
                "pending_approval": False,
                "error_code": proof.error_class or "WRITE_COMPILE_BLOCKED",
                "error": proof.user_message(),
                "repair_hint": proof.repair_hint,
                "provider_invoked": False,
                "args": raw_args,
            }
        raw_args = dict(proof.compiled_parameters)

    if is_capability_tool_name(tool_name):
        from app.capability_ontology.conversational_grace import (
            format_capability_resolved_user_message,
        )
        from app.capability_ontology.registry import get_capability

        connected_for_cap: list[str] = []
        if client is not None and org_id and registry is not None:
            try:
                connected_for_cap = registry.list_connected_integrations(client, org_id)
            except Exception:  # noqa: BLE001
                connected_for_cap = []
        cap_resolution = resolve_capability_tool_execution(
            tool_name,
            connected_integrations=connected_for_cap or None,
            args=raw_args,
        )
        cap_definition = get_capability(cap_resolution.capability_id)
        capability_user_message = format_capability_resolved_user_message(
            definition=cap_definition,
            resolution=cap_resolution,
            action_verb="create that after you confirm",
        )
    blocked = {
        "success": False,
        "tool": tool_name,
        "action": invoke_action,
        "integration": integration,
        "label": label,
        "pending_approval": True,
        "error_code": WRITE_APPROVAL_REQUIRED,
        "error": (
            "Write actions require explicit user approval before execution. "
            "Do not retry this tool; the user will confirm or edit the plan."
        ),
        "user_message": capability_user_message,
        "args": raw_args,
    }
    if isinstance(task_state, dict):
        from app.services.durable_work_session import attach_write_checkpoint

        checkpoint = attach_write_checkpoint(
            task_state,
            tool_name=tool_name,
            action=invoke_action,
            args=raw_args,
        )
        blocked["durable_checkpoint"] = checkpoint.as_dict()
    return blocked


def pending_write_from_react(react_result: Any | None) -> dict[str, Any] | None:
    """Return the first ReAct tool call blocked for write approval."""
    if react_result is None:
        return None
    for call in react_result.tool_calls or []:
        result = call.get("result") if isinstance(call.get("result"), dict) else {}
        if result.get("pending_approval") and result.get("error_code") == WRITE_APPROVAL_REQUIRED:
            return {
                "tool": str(call.get("tool") or call.get("name") or result.get("tool") or ""),
                "args": safe_normalize_stored_dict(call, key='args') or safe_normalize_stored_dict(result, key='args'),
                "result": result,
            }
    return None


def plan_from_react_tool_call(
    tool_name: str,
    args: dict[str, Any] | None,
    registry: Any,
    *,
    requires_approval: bool | None = None,
) -> ConnectorActionPlan | None:
    """Build a ConnectorActionPlan from a structured ReAct tool call (Wave 1).

    Prefer this over NL ``chat_action_mapper`` whenever ReAct already produced
    typed tool_calls with args.
    """
    name = str(tool_name or "").strip()
    if not name:
        return None
    requires, invoke_action, integration, label = tool_requires_user_write_approval(name, registry)
    if not invoke_action:
        spec = registry.get_spec(name) if registry is not None else None
        invoke_action = str(getattr(spec, "invoke_action", "") or "")
        integration = str(getattr(spec, "integration", "") or integration)
        label = label or name.replace("_", " ")
    if not invoke_action:
        return None
    if not integration and "." in invoke_action:
        integration = invoke_action.split(".", 1)[0]
    kind = "write" if (requires or invoke_action_is_write(invoke_action)) else "read"
    approval = bool(requires_approval) if requires_approval is not None else False
    return ConnectorActionPlan(
        tool_name=name,
        invoke_action=invoke_action,
        integration=integration or "connector",
        kind=kind,
        label=label or name.replace("_", " "),
        args=dict(args or {}),
        requires_approval=approval,
        approval_reason="react_structured_tool_call" if approval else None,
        destructive=False,
    )


def plan_from_react_write(pending: dict[str, Any], registry: Any | None = None) -> ConnectorActionPlan | None:
    result = pending.get("result") if isinstance(pending.get("result"), dict) else {}
    tool_name = str(pending.get("tool") or result.get("tool") or "").strip()
    args = safe_normalize_stored_dict(pending, key='args') or safe_normalize_stored_dict(result, key='args')
    if registry is not None:
        plan = plan_from_react_tool_call(tool_name, args, registry, requires_approval=True)
        if plan is not None:
            # Preserve gate metadata when present.
            invoke_action = str(result.get("action") or plan.invoke_action)
            integration = str(result.get("integration") or plan.integration)
            label = str(result.get("label") or plan.label)
            return ConnectorActionPlan(
                tool_name=plan.tool_name,
                invoke_action=invoke_action,
                integration=integration,
                kind="write",
                label=label,
                args=plan.args,
                requires_approval=True,
                approval_reason="react_write_gate",
                destructive=False,
            )
    # Fallback when registry is unavailable (unit tests / early boot).
    invoke_action = str(result.get("action") or "").strip()
    integration = str(result.get("integration") or "").strip()
    label = str(result.get("label") or "").strip() or tool_name.replace("_", " ")
    if not tool_name or not invoke_action:
        return None
    if not integration and "." in invoke_action:
        integration = invoke_action.split(".", 1)[0]
    return ConnectorActionPlan(
        tool_name=tool_name,
        invoke_action=invoke_action,
        integration=integration or "connector",
        kind="write",
        label=label,
        args=args,
        requires_approval=True,
        approval_reason="react_write_gate",
        destructive=False,
    )


def first_structured_connector_plan_from_react(
    react_result: Any | None,
    registry: Any,
) -> ConnectorActionPlan | None:
    """Prefer the first connector tool_call with args for governed fallback (no NL)."""
    if react_result is None:
        return None
    for call in react_result.tool_calls or []:
        if not isinstance(call, dict):
            continue
        tool_name = str(call.get("tool") or call.get("name") or "").strip()
        if not tool_name or tool_name.startswith("assistant_") or tool_name in {
            "web_search",
            "knowledge_base",
            "browser_agent_read",
            "browser_agent_interact",
        }:
            continue
        args = call.get("args") if isinstance(call.get("args"), dict) else {}
        result = call.get("result") if isinstance(call.get("result"), dict) else {}
        if not args and isinstance(result.get("args"), dict):
            args = safe_normalize_stored_dict(result, key="args")
        if not args and not result.get("pending_approval"):
            # No structured args to reuse — leave to NL mapper.
            continue
        plan = plan_from_react_tool_call(tool_name, args, registry)
        if plan is not None:
            return plan
    return None


def _resolve_workflow_for_approval(
    client: Any,
    org_id: str,
    *,
    query: str,
    workflow_id: str | None = None,
) -> dict[str, Any] | None:
    """Resolve a workflow row for execute approval copy (name/goal/id)."""
    from app.workflows.repository import list_workflows

    workflows = list_workflows(client, org_id)
    wf_id = str(workflow_id or "").strip()
    if wf_id:
        for row in workflows:
            if str(row.get("id") or "") == wf_id:
                return dict(row)
    needle = str(query or "").strip().lower()
    if not needle:
        return None
    for row in workflows:
        row_id = str(row.get("id") or "")
        name = str(row.get("name") or "").lower()
        if row_id == needle or (name and name in needle) or (needle and needle in name):
            return dict(row)
    return None


def _resolve_agent_for_approval(
    client: Any,
    org_id: str,
    *,
    task: str,
    agent_id: str | None = None,
) -> dict[str, Any] | None:
    from app.services.assistant_tools import _resolve_agent_for_task

    return _resolve_agent_for_task(client, org_id, task, agent_id=agent_id)


_WHAT_IT_ACTS_ON = {
    "create_agent": ("agent_name", "agent_purpose"),
    "create_assignment": ("assignment_task",),
    "create_workflow": ("workflow_name", "workflow_goal"),
    "execute_workflow": ("workflow_id",),
    "run_agent_task": ("task",),
    "start_goal": ("objective_id",),
}


def same_work(task_type: str, params: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether two requests of one type act on the same thing. When they can't be compared, they count as the same."""
    if task_type == "run_agent_task" and str(params.get("agent_id") or "") != str(other.get("agent_id") or ""):
        return False
    keys = _WHAT_IT_ACTS_ON.get(task_type, ())
    ours, theirs = ([" ".join(str(row.get(key) or "").split()).casefold() for key in keys] for row in (params, other))
    for mine, its in zip(ours, theirs):
        if mine and its:
            return mine in theirs  # A running workflow asked about by name: quoted words are read as the goal.
    return True


async def already_in_hand(
    state: Any, conversation_id: str, org_id: str, task_type: str, params: dict[str, Any], *, client: Any,
) -> dict[str, Any] | None:
    """The turn to give instead of asking, when this same work is running or may have run. Its record is never replaced."""
    from app.services.conversational_execution_service import ConversationalExecutionService

    saved = await state.get_task_state(conversation_id, org_id, client=client)
    claim = safe_normalize_stored_dict(saved, key="pending_task")
    if claim.get("type") != task_type or not same_work(task_type, params, safe_normalize_stored_dict(claim, key="params")):
        return None
    held = await ConversationalExecutionService.work_in_hand(
        claim, client=client, org_id=org_id, user_id=str(claim.get("actor_id") or ""), conversation_id=conversation_id)
    if held is None:
        return None
    return {
        "stop_pipeline": True, "dialogue_mode": "answer", "message": held.body, "task_state": saved,
        "pending_task": claim, "block_fabrication": True,
    }


async def stage_platform_write(
    state: Any, conversation_id: str, org_id: str, task_type: str, params: dict[str, Any], *, client: Any,
    also: dict[str, Any] | None = None, only_over: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Save a platform write that waits for a yes. Each question has its own identity, so a yes answers only the one asked."""
    params = {**params, "approval_action_id": str(uuid4())}
    staged = {"clarified_params": params, "only_these_params": True, "pending_task": {"type": task_type, "status": "awaiting_confirm", "params": params}}
    if only_over is None:
        await state.update_task_state(conversation_id, org_id, {**staged, **(also or {})}, client=client)
    else:  # Replace that task only: another device may have restarted it since it was read.
        await state.update_task_state_from(
            conversation_id, org_id,
            lambda now: {**staged, **(also or {})} if now.get("pending_task") == only_over else None, client=client)
    saved = await state.get_task_state(conversation_id, org_id, client=client)
    # A read that failed comes back empty. The question is still asked; its yes is checked against the saved state.
    if saved.get("pending_task"):
        return saved
    staged.pop("only_these_params")
    return {**saved, **staged}


async def materialize_react_platform_write_approval_turn(
    *,
    settings: Any,
    org_id: str,
    conversation_id: str,
    client: Any,
    react_result: Any,
    message: str = "",
    environment_name: str = "production",
    actor_id: str | None = None,
) -> dict[str, Any] | None:
    """Persist platform pending_task (create/execute/run) — not connector_action shape."""
    pending = pending_write_from_react(react_result)
    if not pending or not conversation_id:
        return None
    tool = str(pending.get("tool") or "").strip()
    if tool not in PLATFORM_WRITE_TOOLS:
        return None
    args = safe_normalize_stored_dict(pending, key='args')
    result = pending.get("result") if isinstance(pending.get("result"), dict) else {}
    if not args and isinstance(result.get("args"), dict):
        args = safe_normalize_stored_dict(result, key="args")

    from app.services.conversation_state_service import get_conversation_state_service

    state = get_conversation_state_service(settings)

    if tool == "assistant_create_workflow":
        goal = str(args.get("goal") or args.get("name") or message or "Assistant workflow").strip()
        name = str(args.get("name") or "").strip()
        clarified = {
            "workflow_goal": goal,
            **({"workflow_name": name} if name else {}),
            "source": "react_write_gate",
            "tool_name": tool,
            "invoke_action": "assistant.create_workflow",
        }
        task_type = "create_workflow"
        confirm_message = (
            f"I'll create a draft workflow for **{goal}**.\n\n"
            "Reply **yes** to create it now, or tell me what to adjust."
        )
    elif tool == "assistant_execute_workflow":
        query = str(args.get("query") or args.get("workflowId") or message or "").strip()
        workflow_id_arg = str(args.get("workflowId") or args.get("workflow_id") or "").strip() or None
        match = _resolve_workflow_for_approval(
            client, org_id, query=query, workflow_id=workflow_id_arg
        )
        if not match:
            return {
                "stop_pipeline": True,
                "dialogue_mode": "clarify",
                "message": (
                    "I need a specific workflow to execute. "
                    "Name the workflow exactly, or open Workflows and paste its id."
                ),
                "task_state": await state.get_task_state(conversation_id, org_id, client=client),
                "pending_task": None,
            }
        wf_id = str(match.get("id") or "")
        wf_name = str(match.get("name") or "Workflow")
        wf_goal = str(match.get("goal") or match.get("description") or "").strip()
        clarified = {
            "query": query or wf_name,
            "workflow_id": wf_id,
            "workflow_name": wf_name,
            "workflow_goal": wf_goal or None,
            "environment_name": environment_name,
            "source": "react_write_gate",
            "tool_name": tool,
            "invoke_action": "assistant.execute_workflow",
        }
        task_type = "execute_workflow"
        goal_line = f"\nGoal: {wf_goal}" if wf_goal else ""
        confirm_message = (
            f"I'll run **{wf_name}** now.{goal_line}\n\n"
            "It might send emails or update other tools. Okay to go ahead?\n\n"
            "Reply **yes** to run it, or **no** to cancel."
        )
    elif tool == "assistant_start_goal":
        from app.services.assistant_goal_start import resolve_goal_to_start

        goal = resolve_goal_to_start(
            client, org_id=org_id, environment_name=environment_name, actor_id=actor_id,
            objective_id=str(args.get("objectiveId") or args.get("objective_id") or "").strip() or None,
            query=str(args.get("query") or message or ""),
        )
        if goal.get("error"):
            # Asking for another Goal takes back the one that was waiting, so a later "yes" can't start it.
            waiting = safe_normalize_stored_dict(await state.get_task_state(conversation_id, org_id, client=client), key="pending_task")
            if waiting.get("type") == "start_goal" and waiting.get("status") == "awaiting_confirm":
                await state.update_task_state(conversation_id, org_id, {"pending_task": None, "clarified_params": {}}, client=client)
            return {
                "stop_pipeline": True,
                "dialogue_mode": "clarify",
                "message": goal["error"],
                "task_state": await state.get_task_state(conversation_id, org_id, client=client),
                "pending_task": None,
            }
        clarified = {
            "objective_id": goal["objectiveId"],
            "revision_id": goal["revisionId"],
            "goal_name": goal["statement"],
            "environment_name": environment_name,
            "source": "react_write_gate",
            "tool_name": tool,
            "invoke_action": "assistant.start_goal",
        }
        task_type = "start_goal"
        confirm_message = (
            f"I'll start the goal **{goal['statement']}**.\n\n"
            "Changes to connected apps still wait for approval in Gravitre.\n\n"
            "Reply **yes** to start it, or **no** to cancel."
        )
    else:  # assistant_run_agent_task
        task = str(args.get("task") or message or "").strip()
        agent_id_arg = str(args.get("agentId") or args.get("agent_id") or "").strip() or None
        agent = _resolve_agent_for_approval(client, org_id, task=task, agent_id=agent_id_arg)
        if not agent or not task:
            return {
                "stop_pipeline": True,
                "dialogue_mode": "clarify",
                "message": (
                    "I need an agent and a task before I can run anything. "
                    "Name the agent and describe the task."
                ),
                "task_state": await state.get_task_state(conversation_id, org_id, client=client),
                "pending_task": None,
            }
        agent_id = str(agent.get("id") or "")
        agent_name = str(agent.get("name") or "Agent")
        clarified = {
            "task": task,
            "agent_id": agent_id,
            "agent_name": agent_name,
            "source": "react_write_gate",
            "tool_name": tool,
            "invoke_action": "assistant.run_agent_task",
        }
        task_type = "run_agent_task"
        truncated = task if len(task) <= 240 else task[:237] + "..."
        confirm_message = (
            f"I'll run **{agent_name}** on this task:\n\n> {truncated}\n\n"
            "The agent may use its permitted tools and connected integrations "
            "(including writes).\n\n"
            "Reply **yes** to start, or **no** to cancel."
        )

    held = await already_in_hand(state, conversation_id, org_id, task_type, clarified, client=client)
    if held is not None:
        return held
    refreshed = await stage_platform_write(state, conversation_id, org_id, task_type, clarified, client=client)
    return {
        "stop_pipeline": True,
        "dialogue_mode": "confirm",
        "message": confirm_message,
        "task_state": refreshed,
        "pending_task": refreshed.get("pending_task"),
    }


async def materialize_react_write_approval_turn(
    *,
    settings: Any,
    org_id: str,
    conversation_id: str,
    client: Any,
    react_result: Any,
    message: str = "",
    task_state: dict[str, Any] | None = None,
    environment_name: str = "production",
    actor_id: str | None = None,
) -> dict[str, Any] | None:
    """Persist awaiting_confirm + return the same approval UX as governed chat writes."""
    pending = pending_write_from_react(react_result)
    if not pending or not conversation_id:
        return None
    from app.services.speculative_execution import block_if_speculative

    # Staging an approval on words the user has not finished saying is refused;
    # the run becomes non-adoptable and the confirmed turn stages it instead.
    block_if_speculative("approval.stage_react_write")

    tool = str(pending.get("tool") or "").strip()
    pending_args = safe_normalize_stored_dict(pending, key='args')
    pending_result = pending.get("result") if isinstance(pending.get("result"), dict) else {}
    pending_invoke = str(pending_result.get("action") or "").strip() or None
    from app.services.chat_write_intent import evaluate_connector_tool_proposal

    review = evaluate_connector_tool_proposal(
        message=message or "",
        tool_name=tool,
        invoke_action=pending_invoke,
        args=pending_args,
    )
    if review.action == "clarify":
        from app.services.conversation_state_service import get_conversation_state_service

        state = get_conversation_state_service(settings)
        refreshed = await state.get_task_state(conversation_id, org_id, client=client)
        return {
            "stop_pipeline": True,
            "dialogue_mode": "clarify",
            "message": review.clarify_message,
            "task_state": refreshed,
            "pending_task": None,
        }

    if tool in PLATFORM_WRITE_TOOLS:
        return await materialize_react_platform_write_approval_turn(
            settings=settings,
            org_id=org_id,
            conversation_id=conversation_id,
            client=client,
            react_result=react_result,
            message=message,
            environment_name=environment_name,
            actor_id=actor_id,
        )

    from app.services.tool_registry import get_tool_registry

    plan = plan_from_react_write(pending, get_tool_registry())
    if not plan:
        return None

    from app.connectors.action_catalog.f1_write_slice import is_f1_write_action
    from app.services.chat_connector_execution_service import (
        ChatConnectorExecutionService,
        enrich_plan_inference_metadata,
    )
    from app.services.connector_action_workflows import (
        format_write_approval_message,
        missing_params_stage_patch,
        scrub_gmail_write_plan,
    )
    from app.services.connector_parameter_inference import (
        ParameterInferenceContext,
        infer_missing_parameters,
    )
    from app.services.connector_session_state import load_connector_session
    from app.services.conversation_state_service import get_conversation_state_service
    from app.services.pack_common_intent_defaults import apply_pack_common_defaults
    from app.services.tool_types import ToolContext
    from app.services.write_preflight import compile_write_for_context

    # STA-305 — ReAct plans must carry the same inference metadata as governed chat.
    plan = enrich_plan_inference_metadata(plan, message=message or "")
    plan = apply_pack_common_defaults(plan, message=message or "")
    from app.services.recipient_resolution import (
        apply_resolution_to_stage,
        ground_email_recipient,
    )

    # The model may fill an address the user never gave; the recipient comes
    # from what the user typed or from their own mailbox, never a guess.
    plan, recipient_lookup = await ground_email_recipient(
        plan,
        message or "",
        task_state,
        org_id=org_id,
        client=client,
        settings=settings,
        connected_integrations=[plan.integration] if plan.integration else None,
        user_id=str((task_state or {}).get("actor_id") or "") or None,
        conversation_id=conversation_id,
    )
    looked_up = recipient_lookup is not None and recipient_lookup.status != "unavailable"
    if is_f1_write_action(plan.invoke_action):
        proof = compile_write_for_context(
            ctx=ToolContext(
                settings=settings,
                client=client,
                org_id=org_id,
                actor_id="",
                environment_name=environment_name,
            ),
            invoke_action=plan.invoke_action,
            args=plan.args,
            user_message=message or "",
            connected_integrations=[plan.integration] if plan.integration else None,
            task_state=task_state,
        )
        if not proof.ok:
            state = get_conversation_state_service(settings)
            staged_missing = apply_resolution_to_stage(
                missing_params_stage_patch(plan, message or "", task_state=task_state or {}),
                recipient_lookup,
            )
            if staged_missing:
                clarification, stage_patch = staged_missing
                await state.update_task_state(
                    conversation_id,
                    org_id,
                    {**stage_patch, "recent_user_messages": [message or ""]},
                    client=client,
                )
                refreshed = await state.get_task_state(conversation_id, org_id, client=client)
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": clarification.dialogue_mode or "clarify",
                    "message": (
                        clarification.message
                        if looked_up
                        else proof.user_message() or clarification.message
                    ),
                    "task_state": refreshed,
                    "pending_task": refreshed.get("pending_task"),
                    "workflow_status": clarification.status,
                }
            refreshed = await state.get_task_state(conversation_id, org_id, client=client)
            return {
                "stop_pipeline": True,
                "dialogue_mode": "clarify",
                "message": proof.user_message(),
                "task_state": refreshed,
                "pending_task": None,
            }
        from dataclasses import replace as _replace

        plan = _replace(plan, args={**dict(proof.compiled_parameters), "_user_message": message or ""})
    else:
        inference_context = ParameterInferenceContext(
            message=message or "",
            conversation_history=list((task_state or {}).get("recent_user_messages") or []),
            task_state=task_state or {},
            connector_session=load_connector_session(task_state or {}),
            client=client,
            org_id=org_id,
            settings=settings,
            environment_name=environment_name,
        )
        plan = infer_missing_parameters(plan, inference_context)
    plan = scrub_gmail_write_plan(plan)

    state = get_conversation_state_service(settings)
    # Dual-path SoT with classical chat / unified-turn: clarify before confirm.
    staged_missing = apply_resolution_to_stage(
        missing_params_stage_patch(plan, message or "", task_state=task_state or {}),
        recipient_lookup,
    )
    if staged_missing:
        clarification, stage_patch = staged_missing
        await state.update_task_state(
            conversation_id,
            org_id,
            {**stage_patch, "recent_user_messages": [message or ""]},
            client=client,
        )
        refreshed = await state.get_task_state(conversation_id, org_id, client=client)
        return {
            "stop_pipeline": True,
            "dialogue_mode": clarification.dialogue_mode or "clarify",
            "message": clarification.message,
            "task_state": refreshed,
            "pending_task": refreshed.get("pending_task"),
            "workflow_status": clarification.status,
        }

    pending_params = {
        **ChatConnectorExecutionService.plan_to_dict(plan),
        "status": "awaiting_confirm",
        "source": "react_write_gate",
    }
    actor_id = None
    if isinstance(task_state, dict):
        actor_id = str(task_state.get("actor_id") or "").strip() or None
    pending_task = stamp_pending_write_binding(
        {
            "type": "connector_action",
            "status": "awaiting_confirm",
            "params": pending_params,
        },
        org_id=org_id,
        actor_id=actor_id,
        conversation_id=conversation_id,
        invoke_action=pending_invoke,
    )
    durable_patch: dict[str, Any] = {"pending_task": pending_task}
    live_state = dict(task_state or {})
    live_state["pending_task"] = pending_task
    from app.services.durable_work_session import (
        CHECKPOINT_KEY,
        SESSION_KEY,
        attach_write_checkpoint,
    )

    attach_write_checkpoint(
        live_state,
        tool_name=tool,
        action=pending_invoke,
        args=pending_args,
    )
    if live_state.get(CHECKPOINT_KEY):
        durable_patch[CHECKPOINT_KEY] = live_state[CHECKPOINT_KEY]
    if live_state.get(SESSION_KEY):
        durable_patch[SESSION_KEY] = live_state[SESSION_KEY]
    if live_state.get("execution_plan"):
        durable_patch["execution_plan"] = live_state["execution_plan"]
    await state.update_task_state(
        conversation_id,
        org_id,
        durable_patch,
        client=client,
    )
    refreshed = await state.get_task_state(conversation_id, org_id, client=client)
    from app.services.recipient_resolution import approval_notice

    grace_prefix = " ".join(
        part
        for part in (
            str(pending_result.get("user_message") or "").strip(),
            approval_notice(recipient_lookup) or "",
        )
        if part
    ) or None
    return {
        "stop_pipeline": True,
        "dialogue_mode": "confirm",
        "message": format_write_approval_message(plan, grace_prefix=grace_prefix),
        "task_state": refreshed,
        "pending_task": refreshed.get("pending_task"),
    }
