"""Post-dialogue task execution for universal and per-agent chat surfaces."""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from app.config import Settings, get_settings
from app.core.logging import get_logger
from app.services.approval_expectation import current_environment
from app.services.conversation_state_service import get_conversation_state_service
from app.services.entity_link_service import (
    build_connector_management_url,
    build_entity_url,
    resolve_execution_result_url,
)
from app.core.safe_dict import safe_normalize_stored_dict

logger = get_logger(__name__)

SHARED_AGENT_REFUSAL = "Only an owner or admin can create a shared agent. Ask one of them to add it."

# Pending-task states that mean this confirmation was already acted on.
_ALREADY_RUN_STATUSES = frozenset({"executing", "executed", "verifying", "completed"})
# An "executing" claim older than this belongs to a crashed worker; Gravitre-native
# creates are cheap to redo, so the claim is released rather than stuck forever.
_EXECUTING_LEASE_SECONDS = 600

# Speech recognisers often write a spoken yes as "Yes,". That one word takes a comma; anything after it still isn't a plain yes.
CONFIRM_PATTERN = re.compile(
    r"^\s*(yes|yeah|yep|y|confirm|confirmed|go ahead|proceed|create it|do it|"
    r"sounds good|approve|approved|sure|ok|okay|please do|let's do it|lets do it)\s*[.!]?\s*$|^\s*yes\s*,\s*$",
    re.I,
)
DECLINE_PATTERN = re.compile(
    r"^\s*(?:actually[, ]+)?"
    r"("
    r"no|nope|cancel(?:\s+(?:it|that|this|for now))?|"
    r"drop(?:\s+(?:it|that|this))?|"
    r"forget(?:\s+(?:it|that|about it))?|"
    r"scratch that|abort(?:\s+(?:it|that|this))?|"
    r"stop(?:\s+(?:it|that|this))?|"
    r"not yet|not now|wait|hold on|never mind|nevermind|"
    r"don't|dont|do not|"
    r"don'?t\s+send(?:\s+it)?|do\s+not\s+send(?:\s+it)?"
    r")\s*[.!]?\s*$",
    re.I,
)
# A single quote opens or closes a name only at the edge of a word: "Bob's team, when it's late" quotes nothing.
_QUOTED_NAME = re.compile(r"""\"([^"\n]{2,80})\"|“([^”\n]{2,80})”|(?<!\w)['‘]([^"\n]{2,80}?)['’](?!\w)""")
_AGENT_CALLED = re.compile(
    r"\b(?:named|called)\s+(?![\"“'‘])(.+?)(?=\s+(?:for|to|that|who|which)\s|[,;!?]|(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bMrs)(?<!\bSt)\.|$)", re.I)
_AGENT_FOR = re.compile(r"\s+(?:for|to|that|who|which)\s+(.+)$", re.I)
_ANOTHER_WORKFLOW = re.compile(
    r"\b(?:another|new|second|different)\b[^.!?;]*?\b(?:workflow|automation|playbook)\s+(?:that|to|for|which|called|named)\s+(\S.+)$", re.I)
_FILLER = frozenset("a an and the that to for of in on it my our your this please workflow automation playbook which me us is be".split())


def _main_words(text: str) -> set[str]:
    return {re.sub(r"(?:ing|ed|es|s|e)$", "", word) if len(word) > 3 else word
            for word in re.findall(r"\w+", text.casefold()) if word not in _FILLER}


def _same_goal(one: str, other: str) -> bool:
    """Said in other words it may still be the running work: then it isn't offered again."""
    ours, theirs = _main_words(one), _main_words(other)
    return not ours or not theirs or len(ours & theirs) * 3 >= min(len(ours), len(theirs)) * 2


NAME_PREFIX = re.compile(
    r"^(?:call it|name it|named|it(?:'s| is)|agent name(?: is)?)\s+(.+)$",
    re.I,
)
WORKFLOW_CREATE = re.compile(
    r"\b(create|build|make|set up)\b.*\b(workflow|automation|playbook)\b",
    re.I,
)
AGENT_CREATE = re.compile(
    r"\b(create|build|make|set up)\b.*\bagent\b",
    re.I,
)

PLATFORM_TASK_TYPES = frozenset(
    {"create_agent", "create_workflow", "execute_workflow", "run_agent_task", "start_goal", "create_assignment"}
)

ASSIGNMENT_CREATE = re.compile(
    r"\b(?:create|make|stage|propose)\b[^.!?;]*\b(?:internal\s+)?(?:gravitre\s+)?assignment\b", re.I
)


@dataclass(frozen=True)
class ExecutionResult:
    success: bool
    entity_type: str
    entity_id: str
    title: str
    body: str
    connector_management_url: str | None = None
    # Primary CTA — prefer Gravitre (/runs/{id} or /ai?c=…).
    result_url: str | None = None
    # Optional vendor deep link (secondary CTA only when portal-valid).
    external_url: str | None = None
    integration: str | None = None
    notification_type: str = "task_completed"
    task_label: str = ""
    structured: dict[str, Any] | None = None
    artifacts: list[dict[str, Any]] | None = None
    error_code: str | None = None
    # Wave 7 — calibrated uncertainty notes for verify/relay UI.
    assumption_notes: list[str] | None = None
    # Outcome Ownership: provider/task success is distinct from verified completion.
    outcome_verified: bool = False
    # connectors.id the action ran through (entity_id may be the provider record id).
    connector_id: str | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ExecutionResult:
        data = dict(payload or {})
        if "result_url" not in data and "url" in data:
            legacy_url = data.pop("url")
            if data.get("entity_type") == "connector" and str(legacy_url or "").startswith("/connectors"):
                data.setdefault("connector_management_url", legacy_url)
            else:
                data.setdefault("result_url", legacy_url)
        if not data.get("external_url") and isinstance(data.get("structured"), dict):
            nested = data["structured"].get("external_url")
            if nested:
                data["external_url"] = nested
        allowed = set(cls.__dataclass_fields__)
        return cls(**{key: value for key, value in data.items() if key in allowed})


def _serialize_execution_result(result: ExecutionResult) -> dict[str, Any]:
    from app.services.artifact_registry_service import serialize_execution_result

    return serialize_execution_result(result)


_DATABASE_ERROR_CODE = re.compile(r"^(?:PGRST\d{3}|[0-9A-Z]{5})$")


def _outcome_known(error: BaseException) -> bool:
    """True when the error proves the database answered or was never reached.

    Local pre-write refusals and PostgREST/PostgreSQL errors that carry a code
    qualify. A gateway error without a code, a timeout or a dropped connection
    does not: the insert may have committed.
    """
    from postgrest.exceptions import APIError

    from app.services.conversation_write_guard import ConversationWriteBlockedError
    from app.services.tool_types import ToolValidationError

    if isinstance(error, APIError):
        code = str(error.code or "")
        # A coded connection failure or unknown statement completion does not
        # acknowledge rollback of the assignment transaction.
        if code.startswith("08") or code in {"40003", "57P01", "57P02", "57P03", "PGRST000", "PGRST001"}:
            return False
        return bool(_DATABASE_ERROR_CODE.fullmatch(code))
    return isinstance(error, ValueError | ToolValidationError | ConversationWriteBlockedError)


# noun, result page, reply when nothing started, reply when the outcome is unknown.
_RAISED_TASK_COPY: dict[str, tuple[str, str, str, str]] = {
    "create_agent": (
        "Agent", "/agents",
        "I couldn't create the agent, and nothing was saved. Say yes to try again.",
        "I couldn't confirm whether the agent was created. Check Agents before trying again.",
    ),
    "create_workflow": (
        "Workflow", "/workflows",
        "I couldn't create the workflow, and nothing was saved. Say yes to try again.",
        "I couldn't confirm whether the workflow was created. Check Workflows before trying again.",
    ),
    "execute_workflow": (
        "Workflow run", "/workflows",
        "I couldn't start the workflow, and nothing ran. Say yes to try again.",
        "I couldn't confirm whether the workflow started. Check its runs before trying again.",
    ),
    "run_agent_task": (
        "Agent task", "/agents",
        "I couldn't start the agent task, and nothing ran. Say yes to try again.",
        "I couldn't confirm whether the agent task ran or what it changed. Check the agent's activity before trying again.",
    ),
    "start_goal": (
        "Goal", "/goals",
        "I couldn't start the goal, and nothing ran. Say yes to try again.",
        "I couldn't confirm whether the goal started. Check its runs before trying again.",
    ),
    "default": (
        "Action", "/ai",
        "I couldn't start that action, and nothing ran. Say yes to try again.",
        "I couldn't confirm whether that action ran. Check before trying again.",
    ),
}


class _MainCallStartNotRecorded(RuntimeError):
    """The start marker could not be confirmed, so the main call did not run."""


async def _begin_main_call(progress: dict[str, Any] | None) -> None:
    on_start = (progress or {}).get("on_start")
    if on_start is not None:
        await on_start()  # raises before "started": a failure here releases the claim
    _mark(progress, "started")


def _parse_claimed_at(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value or ""))
    except ValueError:
        return None


def _assignment_jobs_since(
    client: Any, org_id: str, user_id: str, conversation_id: str, claimed_at: datetime,
) -> list[Any] | None:
    """This actor's assignment jobs in this conversation from one lease before the claim; None if unreadable."""
    floor = claimed_at - timedelta(seconds=_EXECUTING_LEASE_SECONDS)
    try:
        return list(
            client.table("agent_jobs").select("id").eq("org_id", org_id)
            .eq("created_by", user_id)
            .contains("payload", {"context": {"conversation_id": conversation_id}})
            .gte("created_at", floor.isoformat()).limit(2).execute().data or []
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat_assignment_existence_unreadable org_id=%s error=%s", org_id, type(exc).__name__)
        return None


def _mark(progress: dict[str, Any] | None, stage: str) -> None:
    if progress is not None:
        progress["main_call"] = stage


def _lease_expired(claimed_at: Any) -> bool:
    try:
        started = datetime.fromisoformat(str(claimed_at or "").replace("Z", "+00:00"))
    except ValueError:
        return True
    return (datetime.now(timezone.utc) - started).total_seconds() >= _EXECUTING_LEASE_SECONDS


def _read_back_evidence(
    reader: Any,
    *,
    read_action: str,
    resource_id: str,
    field: str,
    expected: str,
) -> dict[str, Any]:
    """Re-read a Gravitre-native record the way connector writes are re-read."""
    evidence: dict[str, Any] = {
        "verified": False,
        "method": "gravitre_read_back",
        "read_action": read_action,
        "resource_id": resource_id,
        "entity_id": resource_id,
        "field": field,
        "expected": expected,
        "follow_up_attempted": True,
    }
    try:
        row = reader()
    except Exception as exc:  # noqa: BLE001
        evidence["detail"] = f"read_back_error:{type(exc).__name__}"
        return evidence
    if not isinstance(row, dict) or not row:
        evidence["detail"] = "record_not_found"
        return evidence
    observed = str(row.get(field) or "").strip()
    evidence["observed"] = observed
    if expected and not observed:
        evidence["detail"] = "field_missing"
        return evidence
    if str(row.get("id") or resource_id) != resource_id:
        evidence["detail"] = "entity_id_mismatch"
        return evidence
    if expected and observed and observed.lower() != expected.strip().lower():
        evidence["detail"] = "field_value_mismatch"
        return evidence
    evidence["verified"] = True
    evidence["detail"] = "record_confirmed"
    return evidence


def _read_run_status(client: Any, org_id: str, run_id: str) -> str:
    if not run_id or client is None:
        return ""
    try:
        rows = (
            client.table("workflow_runs")
            .select("id,status")
            .eq("id", run_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
            .data
            or []
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("workflow run read-back skipped run_id=%s err=%s", run_id, exc)
        return ""
    return str((rows[0] if rows else {}).get("status") or "").strip().lower()


def _run_was_rejected(client: Any, org_id: str, run_id: str) -> bool:
    try:
        rows = (client.table("workflow_runs").select("approval_status").eq("id", run_id).eq("org_id", org_id)
                .limit(1).execute().data or [])
    except Exception as exc:  # noqa: BLE001 - the plain "didn't finish" is still true
        logger.debug("workflow run decision read skipped run_id=%s err=%s", run_id, exc)
        return False
    return bool(rows) and rows[0].get("approval_status") == "rejected"


def _workflow_run_report(name: str, status: str) -> tuple[bool, bool, str]:
    """(success, outcome_verified, user copy) for a workflow run's real status."""
    if status in {"completed", "success"}:
        return True, True, f"Workflow “{name}” finished, and every change it made is confirmed."
    if status == "verification_inconclusive":
        return (
            True,
            False,
            f"Workflow “{name}” ran, but I could not confirm every change in the source systems. "
            "Open the run to see which steps are unconfirmed.",
        )
    if status == "partial_success":
        return True, False, f"Workflow “{name}” finished with some steps failing. Open the run to see which ones."
    if status == "flagged_for_review":
        return True, False, f"Workflow “{name}” finished, but its results were flagged for review."
    if status in {"failed", "cancelled"}:
        return False, False, f"Workflow “{name}” {status}. Open the run for details."
    return True, False, f"Workflow “{name}” is running. Open Runs to follow it; I will not call it done until it finishes."


class ConversationalExecutionService:
    """Collects dialogue parameters, confirms, executes platform APIs, and notifies."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._state = get_conversation_state_service(self.settings)

    @staticmethod
    def is_confirmation(message: str) -> bool:
        return bool(CONFIRM_PATTERN.match(message.strip()))

    @staticmethod
    def is_decline(message: str) -> bool:
        from app.services.pending_write_revision import says_not_to

        return bool(DECLINE_PATTERN.match(message.strip())) or says_not_to(message)

    @staticmethod
    def _asks_to_create(message: str) -> bool:
        from app.services.action_intent import action_intent_text, without_questions_about_past

        fresh = action_intent_text(without_questions_about_past(message))
        return any(pattern.search(fresh) for pattern in (ASSIGNMENT_CREATE, AGENT_CREATE, WORKFLOW_CREATE))

    def resolve_task_type(
        self,
        message: str,
        understanding: dict[str, Any],
        task_state: dict[str, Any],
        connected_integrations: list[str] | None = None,
    ) -> str | None:
        pending = task_state.get("pending_task") or {}
        exec_plan = task_state.get("execution_plan") if isinstance(task_state.get("execution_plan"), dict) else {}
        pending_type = str(pending.get("type") or "") if isinstance(pending, dict) else ""
        pending_status = str(pending.get("status") or "")
        terminal = pending_status in {"executed", "completed", "cancelled", "failed"}
        if pending_type and pending_type not in PLATFORM_TASK_TYPES and not terminal:
            return None
        if terminal and not self.is_confirmation(message):
            # A finished create is conversation history, not a new approval.
            # Only an explicit new create request may start another one.
            if not self._asks_to_create(message):
                return None
        from app.services.pending_write_resume import (
            should_resume_frozen_write,
            should_skip_unified_live_for_compiled_write,
        )

        if should_resume_frozen_write(message, task_state):
            return None
        if should_skip_unified_live_for_compiled_write(
            message,
            task_state,
            list(connected_integrations or []),
        ):
            return None
        from app.services.chat_action_mapper import WRITE_VERBS
        from app.services.connector_semantic_registry import message_mentions_any_connector
        from app.services.action_intent import action_intent_text, is_native_work_request, without_questions_about_past

        message = without_questions_about_past(message)
        intent_text = action_intent_text(message)
        if ASSIGNMENT_CREATE.search(intent_text) and (
            is_native_work_request(message) or not message_mentions_any_connector(intent_text)
        ):
            return "create_assignment"

        if (
            WRITE_VERBS.search(message or "")
            and message_mentions_any_connector(message or "")
            and not AGENT_CREATE.search(message or "")
            and not WORKFLOW_CREATE.search(message or "")
        ):
            return None
        if isinstance(exec_plan, dict) and exec_plan.get("steps"):
            steps = exec_plan.get("steps") or []
            primary = steps[0] if steps and isinstance(steps[0], dict) else {}
            action = str(primary.get("action_key") or "")
            if "workflow" in action or primary.get("kind") == "workflow":
                return "execute_workflow"
            if "agent" in str(primary.get("kind") or ""):
                return "run_agent_task"
        if isinstance(pending, dict):
            params = pending.get("params") if isinstance(pending.get("params"), dict) else {}
            nested_type = str(params.get("type") or "")
            # Installed-workflow retrieve used to stamp pending.type=create_workflow
            # while params.type=execute_workflow — "yes" then never invoked.
            if nested_type == "execute_workflow" or (
                params.get("workflow_id") and str(params.get("source") or "").endswith("installed_workflow")
            ):
                return "execute_workflow"
            if pending.get("type"):
                return str(pending["type"])
        if understanding.get("conversational_create") and message:
            if WORKFLOW_CREATE.search(message):
                return "create_workflow"
            return "create_agent"
        if AGENT_CREATE.search(message):
            return "create_agent"
        if WORKFLOW_CREATE.search(message):
            return "create_workflow"
        clarified = task_state.get("clarified_params") or {}
        if clarified.get("agent_name") or clarified.get("agent_purpose"):
            return "create_agent"
        if clarified.get("workflow_goal") or clarified.get("workflow_trigger"):
            return "create_workflow"
        return None

    def extract_param_updates(
        self,
        message: str,
        task_type: str,
        clarified: dict[str, Any],
    ) -> dict[str, str]:
        text = message.strip()
        if not text or self.is_confirmation(text) or self.is_decline(text):
            return {}
        updates: dict[str, str] = {}
        if task_type == "create_assignment":
            # Keep the original task and constraints; a quoted title alone is not the task.
            if ASSIGNMENT_CREATE.search(message):
                return {"assignment_task": text}
            return {}
        quoted = _QUOTED_NAME.search(text)
        unquoted = _AGENT_CALLED.search(text) if quoted and task_type == "create_agent" and AGENT_CREATE.search(text) else None
        if unquoted and unquoted.start() < quoted.start():
            quoted = None  # An agent named Bob for the "Acme" account is called Bob.
        if quoted:
            updates["agent_name" if task_type == "create_agent" else "workflow_goal"] = next(filter(None, quoted.groups())).strip()
        if task_type == "create_agent" and AGENT_CREATE.search(text):
            # The request itself, not an answer: its name and purpose are the parts it says, never the whole sentence.
            called = None if quoted else _AGENT_CALLED.search(text)
            if called:
                updates["agent_name"] = called.group(1).strip()
            purpose = _AGENT_FOR.search(text, (quoted or called or AGENT_CREATE.search(text)).end())
            if purpose:
                updates["agent_purpose"] = purpose.group(1).strip().rstrip(".!")
            return {k: v for k, v in updates.items() if v}
        if task_type == "create_agent" and text.endswith("?"):
            return {}  # A question isn't a name or a purpose.

        name_match = NAME_PREFIX.match(text)
        if name_match and task_type == "create_agent" and not clarified.get("agent_name"):
            updates["agent_name"] = name_match.group(1).strip().rstrip(".")

        if task_type == "create_agent":
            if " for " in text.lower() and not clarified.get("agent_name"):
                name_part, purpose_part = re.split(r"\s+for\s+", text, maxsplit=1, flags=re.I)
                updates["agent_name"] = name_part.strip().strip('"\'')
                updates["agent_purpose"] = purpose_part.strip().rstrip(".")
            elif not clarified.get("agent_name") and len(text.split()) <= 8:
                updates["agent_name"] = text.strip().strip('"\'')
            elif clarified.get("agent_name") and not clarified.get("agent_purpose"):
                updates["agent_purpose"] = text.strip().rstrip(".")
        elif task_type == "create_workflow":
            if not clarified.get("workflow_goal") and len(text.split()) <= 20:
                updates["workflow_goal"] = text.strip().rstrip(".")
            elif clarified.get("workflow_goal") and not clarified.get("workflow_trigger"):
                updates["workflow_trigger"] = text.strip().rstrip(".")
        return {k: v for k, v in updates.items() if v}

    @staticmethod
    def params_ready(task_type: str, clarified: dict[str, Any]) -> bool:
        if task_type == "create_assignment":
            return bool(clarified.get("assignment_task"))
        if task_type == "create_agent":
            return bool(clarified.get("agent_name") and clarified.get("agent_purpose"))
        if task_type == "create_workflow":
            return bool(clarified.get("workflow_goal"))
        if task_type == "execute_workflow":
            return bool(clarified.get("workflow_id") or clarified.get("query"))
        if task_type == "start_goal":
            return bool(clarified.get("objective_id") and clarified.get("revision_id"))
        if task_type == "run_agent_task":
            return bool(clarified.get("task") and (clarified.get("agent_id") or clarified.get("agent_name")))
        return False

    def build_confirm_message(self, task_type: str, clarified: dict[str, Any]) -> str:
        if task_type == "create_assignment":
            task = str(clarified.get("assignment_task") or "")
            return (
                f"I'll create this assignment in Gravitre:\n\n{task}\n\n"
                "Approving queues it in Assignments for an agent. Connected-app writes still require their own approval.\n\n"
                "Reply **yes** to create it, or **no** to cancel."
            )
        if task_type == "create_agent":
            name = str(clarified.get("agent_name") or "your agent")
            purpose = str(clarified.get("agent_purpose") or "general assistance")
            return (
                f"I'll create an agent named **{name}** to help with **{purpose}**.\n\n"
                "Reply **yes** to create it now, or tell me what you'd like to change."
            )
        if task_type == "execute_workflow":
            wf_name = str(clarified.get("workflow_name") or clarified.get("query") or "this workflow")
            goal = str(clarified.get("workflow_goal") or "").strip()
            goal_line = f"\nGoal: {goal}" if goal else ""
            return (
                f"I'll run **{wf_name}** now.{goal_line}\n\n"
                "It might send emails or update other tools. Okay to go ahead?\n\n"
                "Reply **yes** to run it, or **no** to cancel."
            )
        if task_type == "start_goal":
            return (
                f"I'll start the goal **{clarified.get('goal_name') or 'you named'}**.\n\n"
                "Changes to connected apps still wait for approval in Gravitre.\n\n"
                "Reply **yes** to start it, or **no** to cancel."
            )
        if task_type == "run_agent_task":
            agent_name = str(clarified.get("agent_name") or "the agent")
            task = str(clarified.get("task") or "").strip()
            truncated = task if len(task) <= 240 else task[:237] + "..."
            return (
                f"I'll run **{agent_name}** on this task:\n\n> {truncated}\n\n"
                "The agent may use its permitted tools and connected integrations "
                "(including writes).\n\n"
                "Reply **yes** to start, or **no** to cancel."
            )
        goal = str(clarified.get("workflow_goal") or "your workflow")
        trigger = clarified.get("workflow_trigger")
        trigger_line = f" Trigger: **{trigger}**." if trigger else ""
        return (
            f"I'll create a draft workflow for **{goal}**.{trigger_line}\n\n"
            "Reply **yes** to create it now, or tell me what to adjust."
        )

    async def process_turn(
        self,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        message: str,
        understanding: dict[str, Any],
        classification: dict[str, Any],
        task_state: dict[str, Any],
        client: Any,
        connected_integrations: list[str] | None = None,
        environment_name: str = "production",
    ) -> dict[str, Any] | None:
        task_type = self.resolve_task_type(
            message,
            understanding,
            task_state,
            connected_integrations=connected_integrations,
        )
        if not task_type:
            return None
        pending_early = task_state.get("pending_task") if isinstance(task_state.get("pending_task"), dict) else {}
        pending_status = str(pending_early.get("status") or "")
        if (task_type == "create_agent" and pending_status not in {"executing", "verifying"} and not self.is_decline(message)
                and not await self._may_change_shared_agents(client, org_id, user_id)):
            if pending_early.get("type") == "create_agent":  # Asked before their role changed. Kept, it would answer everything they say next.
                await self._state.update_task_state(conversation_id, org_id, {"pending_task": None, "clarified_params": {}}, client=client)
                task_state = await self._state.get_task_state(conversation_id, org_id, client=client)
            return {"stop_pipeline": True, "dialogue_mode": "answer", "task_state": task_state, "message": SHARED_AGENT_REFUSAL}

        if pending_early.get("type") == task_type and pending_status in {"executing", "verifying"} and not self.is_confirmation(message):
            # Work that is running, or may have run, is never offered again: its record would be lost.
            from app.services.react_write_gate import same_work

            held = await self.work_in_hand(
                pending_early, client=client, org_id=org_id, user_id=user_id, conversation_id=conversation_id)
            # Only what this message changes in the saved details can make it other work: "create that agent" changes nothing.
            theirs = safe_normalize_stored_dict(pending_early, key="params")
            ours = {**theirs, **safe_normalize_stored_dict(task_state, key="clarified_params")}
            changed = self.extract_param_updates(message, task_type, ours)
            described = _ANOTHER_WORKFLOW.search(message) if task_type == "create_workflow" and "workflow_goal" not in changed else None
            if described:
                changed["workflow_goal"] = described.group(1).strip(" .!")
            if "workflow_goal" in changed and theirs.get("workflow_goal") and _same_goal(changed["workflow_goal"], str(theirs["workflow_goal"])):
                del changed["workflow_goal"]
            named = task_type != "create_agent" or "agent_name" in changed  # Without a name there is nothing to ask a yes for yet.
            another = named and self._asks_to_create(message) and not same_work(task_type, changed, theirs)
            if held is not None and held.error_code == "WRITE_IN_FLIGHT" and self.is_decline(message):
                return {
                    "stop_pipeline": True, "dialogue_mode": "answer", "task_state": task_state,
                    "message": "That's already running, so I can't take it back from here.",
                }
            if held is not None and not another and not self.is_decline(message):
                return None
        if task_type == "start_goal":
            from app.services.pending_write_revision import change_goal_to_start

            other = await change_goal_to_start(
                message, task_state, org_id=org_id, conversation_id=conversation_id, client=client,
                settings=self.settings, user_id=user_id,
            )
            if other is not None:
                question, refreshed = other
                pending = refreshed.get("pending_task")
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": "confirm" if pending else "clarifying",
                    "message": question,
                    "task_state": refreshed,
                    "pending_task": pending,
                }

        # Shared 7-way classifier for platform collecting / confirm — before param dump.
        if pending_status in {"collecting", "awaiting_confirm"}:
            from app.services.pending_reply_classifier import (
                build_pending_snapshot,
                classify_pending_reply,
                emit_pending_reply_audit,
                format_ambiguous_clarify,
                format_pending_meta_answer,
                format_unrelated_hold_prompt,
            )

            snap = build_pending_snapshot(task_state)
            intent = await classify_pending_reply(
                message,
                task_state=task_state,
                settings=self.settings,
                org_id=org_id,
                use_model=True,
            )
            emit_pending_reply_audit(
                client=client,
                org_id=org_id,
                actor_id=user_id,
                conversation_id=conversation_id,
                intent=intent,
                snap=snap,
            )
            if intent == "meta_clarify":
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": "clarifying",
                    "message": format_pending_meta_answer(snap),
                    "task_state": task_state,
                    "pending_reply_intent": intent,
                }
            if intent == "unrelated":
                patch = {
                    "pending_hold_prompt": True,
                    "pending_hold_new_request": message,
                    "last_pending_reply_intent": intent,
                }
                await self._state.update_task_state(
                    conversation_id, org_id, patch, client=client
                )
                refreshed = await self._state.get_task_state(
                    conversation_id, org_id, client=client
                )
                hold = format_unrelated_hold_prompt(snap, new_request=message)
                message_out = hold
                try:
                    from app.services.conversational_reply_service import (
                        compose_pending_social_aside,
                    )

                    composed = await compose_pending_social_aside(
                        message,
                        task_state=refreshed,
                        sober_fallback=hold,
                        settings=self.settings,
                        org_id=org_id,
                    )
                    if composed:
                        message_out = composed
                except Exception:  # noqa: BLE001
                    message_out = hold
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": "clarifying",
                    "message": message_out,
                    "task_state": refreshed,
                    "pending_reply_intent": intent,
                }
            if intent == "ambiguous":
                clarify = format_ambiguous_clarify(snap, message=message)
                message_out = clarify
                try:
                    from app.services.conversational_reply_service import (
                        compose_pending_social_aside,
                    )

                    composed = await compose_pending_social_aside(
                        message,
                        task_state=task_state,
                        sober_fallback=clarify,
                        settings=self.settings,
                        org_id=org_id,
                    )
                    if composed:
                        message_out = composed
                except Exception:  # noqa: BLE001
                    message_out = clarify
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": "clarifying",
                    "message": message_out,
                    "task_state": task_state,
                    "pending_reply_intent": intent,
                    "block_fabrication": True,
                }

        clarified = safe_normalize_stored_dict(task_state, key="clarified_params")
        # ReAct platform materialize stores params on pending_task — merge so confirm works.
        pending_params = safe_normalize_stored_dict(pending_early, key="params")
        if pending_params:
            merged = pending_params
            merged.update(clarified)
            clarified = merged
        # A new request starts from what it says. One that is still being filled in, or waits for a yes, keeps its details.
        fresh = self._asks_to_create(message) and pending_status not in {"collecting", "awaiting_confirm"}
        if fresh:
            clarified = {}
            task_state = {**task_state, "clarified_params": {}}
        plan_from_state = str(task_state.get("execution_plan_id") or "").strip()
        if plan_from_state and not str(clarified.get("plan_id") or "").strip():
            clarified["plan_id"] = plan_from_state
            clarified["parent_plan_id"] = plan_from_state
        updates = self.extract_param_updates(message, task_type, clarified)
        if task_type == "create_assignment" and "assignment_task" in updates:
            clarified["environment_name"] = environment_name
        if updates:
            clarified.update(updates)
            await self._state.update_task_state(
                conversation_id,
                org_id,
                {
                    "clarified_params": updates,
                    "only_these_params": fresh,
                    "pending_task": {"type": task_type, "status": "collecting"},
                },
            )

        if self.is_decline(message):
            await self._state.update_task_state(
                conversation_id,
                org_id,
                {"pending_task": None, "clarified_params": {}},
            )
            if task_type == "execute_workflow":
                decline_msg = "No problem — I won't execute that workflow. Tell me when you'd like to try again."
            elif task_type == "start_goal":
                decline_msg = "No problem — I won't start that goal. Tell me when you'd like to try again."
            elif task_type == "run_agent_task":
                decline_msg = "No problem — I won't run that agent task. Tell me when you'd like to try again."
            else:
                decline_msg = (
                    "No problem — I won't create anything. "
                    "Tell me when you'd like to try again or what you'd prefer instead."
                )
            return {
                "stop_pipeline": True,
                "dialogue_mode": "answer",
                "message": decline_msg,
                "task_state": await self._state.get_task_state(conversation_id, org_id, client=client),
            }

        if not self.params_ready(task_type, clarified):
            return None

        from app.services.approval_expectation import approval_revision_id, expected_approval

        awaiting = (task_state.get("pending_task") or {}).get("status") == "awaiting_confirm"
        # A yes can't answer a question that hasn't been asked, or was taken back: ask it. A spoken yes
        # is tied to what was read back, so its question must also carry the identity it was asked with.
        unasked = not pending_early or pending_status == "cancelled" or expected_approval() is not None and pending_status not in _ALREADY_RUN_STATUSES and not (
            awaiting and approval_revision_id(pending_early))
        if expected_approval() is not None and pending_early.get("type") == task_type and pending_status == "executing" and _lease_expired(
                pending_early.get("claimed_at")):
            # That claim ran out. If it provably never ran, ask again: this yes may answer something else.
            unasked = await self._expired_claim_unresolved(
                client, pending_early, task_type=task_type, org_id=org_id, user_id=user_id, conversation_id=conversation_id,
            ) is None
        if not unasked and (self.is_confirmation(message) or awaiting and message.strip().lower() in {"confirm", "create"}):
            execution = await self.execute_task(
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                task_type=task_type,
                clarified=clarified,
                client=client,
                classification=classification,
            )
            refreshed = await self._state.get_task_state(conversation_id, org_id, client=client)
            if execution.success:
                link = ""
                if execution.result_url:
                    link = f"\n\n[View in Gravitre]({execution.result_url})"
                if (execution.structured or {}).get("replayed"):
                    done = f"{execution.body}{link}"
                elif execution.outcome_verified:
                    done = f"Done — **{execution.title}** is confirmed.\n\n{execution.body}{link}"
                else:
                    # The body already states exactly what is and is not confirmed.
                    done = f"**{execution.title}**\n\n{execution.body}{link}"
                return {
                    "stop_pipeline": True,
                    "dialogue_mode": "answer",
                    "message": done,
                    "execution_result": _serialize_execution_result(execution),
                    "task_state": refreshed,
                }
            return {
                "stop_pipeline": True,
                "dialogue_mode": "answer",
                "message": f"I couldn't complete that request: {execution.body}",
                "execution_result": _serialize_execution_result(execution),
                "task_state": refreshed,
            }

        from app.services.react_write_gate import stage_platform_write

        refreshed = await stage_platform_write(
            self._state, conversation_id, org_id, task_type, clarified, client=client,
            only_over=pending_early if pending_status == "executing" and not updates else None,
        )
        held = await self.work_in_hand(
            refreshed.get("pending_task") or {}, client=client, org_id=org_id, user_id=user_id, conversation_id=conversation_id)
        if held is not None:  # Another device restarted it since this turn read it, so nothing was asked.
            return {"stop_pipeline": True, "dialogue_mode": "answer", "message": held.body, "task_state": refreshed}
        return {
            "stop_pipeline": True,
            "dialogue_mode": "confirm",
            "message": self.build_confirm_message(task_type, clarified),
            "task_state": refreshed,
            "pending_task": refreshed.get("pending_task"),
        }

    async def execute_confirmed_task(
        self,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        client: Any,
        classification: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        task_state = await self._state.get_task_state(conversation_id, org_id, client=client)
        pending = task_state.get("pending_task") or {}
        task_type = str(pending.get("type") or "")
        clarified = safe_normalize_stored_dict(task_state, key="clarified_params")
        if not clarified:
            clarified = safe_normalize_stored_dict(pending, key="params")
        if not task_type or not self.params_ready(task_type, clarified):
            return ExecutionResult(
                success=False,
                entity_type="conversation",
                entity_id=conversation_id,
                result_url="/ai",
                title="Task not ready",
                body="Missing details — continue the conversation to confirm name, purpose, or workflow goal.",
            )
        return await self.execute_task(
            org_id=org_id,
            user_id=user_id,
            conversation_id=conversation_id,
            task_type=task_type,
            clarified=clarified,
            client=client,
            classification=classification or {},
        )

    @classmethod
    async def work_in_hand(
        cls, claim: dict[str, Any], *, client: Any, org_id: str, user_id: str, conversation_id: str,
    ) -> ExecutionResult | None:
        """What to say about work that is running or may have run; None when it isn't, or provably never started."""
        if claim.get("status") not in {"executing", "verifying"}:
            return None
        return await cls._expired_claim_unresolved(
            client, claim, task_type=str(claim.get("type") or ""), org_id=org_id, user_id=user_id, conversation_id=conversation_id,
        ) or cls._replay_if_already_run(claim, conversation_id=conversation_id)

    @staticmethod
    def _replay_if_already_run(
        pending: dict[str, Any], *, conversation_id: str
    ) -> ExecutionResult | None:
        status = str(pending.get("status") or "").strip().lower()
        if status not in _ALREADY_RUN_STATUSES:
            return None
        if status == "executing" and _lease_expired(pending.get("claimed_at")):
            return None
        prior = pending.get("result") if isinstance(pending.get("result"), dict) else {}
        url = f"/ai?c={conversation_id}" if conversation_id else "/ai"
        if status == "executing":
            return ExecutionResult(
                success=False,
                entity_type=str(pending.get("type") or "conversation"),
                entity_id="",
                result_url=url,
                title="Already running",
                body="That is already running. I will not start it a second time.",
                error_code="WRITE_IN_FLIGHT",
            )
        if prior:
            replayed = ExecutionResult.from_dict(prior)
            return replace(
                replayed,
                body=(
                    f"{replayed.body} (Already done earlier, so I did not run it again.)"
                    if replayed.body
                    else "This was already done, so I did not run it again."
                ),
                structured={**dict(replayed.structured or {}), "replayed": True},
            )
        return ExecutionResult(
            success=True,
            entity_type=str(pending.get("type") or "conversation"),
            entity_id="",
            result_url=url,
            title="Already done",
            body="This was already done, so I did not run it again.",
            structured={"replayed": True},
        )

    @staticmethod
    def _verification_evidence(result: ExecutionResult) -> dict[str, Any]:
        structured = result.structured if isinstance(result.structured, dict) else {}
        nested = structured.get("verification")
        evidence = dict(nested) if isinstance(nested, dict) else {}
        evidence.setdefault("verified", bool(result.outcome_verified))
        if result.entity_id:
            evidence.setdefault("entity_id", result.entity_id)
        if result.entity_type:
            evidence.setdefault("entity_type", result.entity_type)
        return evidence

    def _finalize_task_outcome(
        self,
        client: Any,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        result: ExecutionResult,
    ) -> None:
        # Fanout is best-effort: a notification/audit failure must never turn a
        # created entity into a reported failure (or invite a duplicate retry).
        try:
            self._finalize_task_outcome_unsafe(
                client,
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                result=result,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "conversational outcome finalize skipped org_id=%s entity=%s error=%s",
                org_id,
                result.entity_type,
                exc,
            )

    def _finalize_task_outcome_unsafe(
        self,
        client: Any,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        result: ExecutionResult,
    ) -> None:
        from app.services.execution_outcome import VerifiedOutputRef, finalize_execution_outcome

        if result.entity_type in {"workflow_run", "agent_job"} and str(result.entity_id or "").strip():
            # The workflow runtime owns that run's terminal fanout (run row, email,
            # learning). An assignment being queued is not a verified business
            # result. Its worker owns the eventual outcome and learning event.
            return
        run_id = None
        if not result.success:
            status = "failed"
        elif result.outcome_verified:
            status = "completed"
        else:
            status = "verification_inconclusive"
        finalize_execution_outcome(
            client,
            org_id=org_id,
            status=status,
            source="assistant_chat",
            actor_id=user_id,
            run_id=run_id,
            persist_run=bool(run_id),
            error_summary=None if result.success else (result.body or result.title),
            verified_output=VerifiedOutputRef(
                summary=result.body or result.title,
                result_url=result.result_url,
                external_url=result.external_url,
                entity_type=result.entity_type or ("workflow_run" if run_id else "conversation"),
                entity_id=run_id or result.entity_id or conversation_id,
                integration=result.integration,
            ),
            notification_title=result.title,
            notification_body=result.body,
            metadata={
                "path": "conversational_execution",
                "conversation_id": conversation_id,
                "verification": self._verification_evidence(result),
                "execution_lifecycle": "COMPLETED" if result.outcome_verified else (
                    "EXECUTED_UNVERIFIED" if result.success else "FAILED"
                ),
                "requires_outcome_verification": True,
            },
        )

    async def execute_task(
        self,
        *,
        org_id: str,
        user_id: str,
        conversation_id: str,
        task_type: str,
        clarified: dict[str, Any],
        client: Any,
        classification: dict[str, Any],
    ) -> ExecutionResult:
        task_state = await self._state.get_task_state(conversation_id, org_id, client=client)
        pending = task_state.get("pending_task") if isinstance(task_state, dict) else None
        pending = pending if isinstance(pending, dict) else {}
        if str(pending.get("type") or task_type) == task_type:
            unresolved = await self._expired_claim_unresolved(
                client, pending, task_type=task_type, org_id=org_id, user_id=user_id,
                conversation_id=conversation_id,
            )
            if unresolved is not None:
                return unresolved
            replay = self._replay_if_already_run(pending, conversation_id=conversation_id)
            if replay is not None:
                return replay
        from app.services.approval_expectation import APPROVAL_REVISION_STALE, approval_mismatch_reason, expected_approval

        if expected_approval() is not None and (
                pending.get("status") != "awaiting_confirm" or approval_mismatch_reason(pending) is not None):
            # The question this yes answered was taken back, or another one is waiting now.
            noun, url, _, _ = _RAISED_TASK_COPY.get(task_type, _RAISED_TASK_COPY["default"])
            return ExecutionResult(
                success=False, entity_type=task_type, entity_id="", result_url=url, title=f"{noun} not started",
                body="That changed after I asked you, so nothing was started. Ask me again to hear what's waiting now.",
                error_code=APPROVAL_REVISION_STALE,
            )
        # Claim before running so a second "yes" cannot create a second agent,
        # workflow or run while this one is in flight.
        claimed_at = datetime.now(timezone.utc)
        # "not_started" until the call that creates or starts the entity begins;
        # "returned" once it came back. Decides whether a raise can release the claim.
        claim = {
            **{k: v for k, v in pending.items() if k != "main_call_started_at"},
            "type": task_type,
            "params": pending.get("params") or clarified,
            "status": "executing",
            "lifecycle": "EXECUTING",
            "claimed_at": claimed_at.isoformat(),
        }
        lost = await self._claim_pending(
            conversation_id, org_id, client, read=pending, claim=claim, task_type=task_type,
        )
        if lost is not None:
            return lost

        async def record_main_call_start() -> None:
            # Durable before the call, confirmed by a strict re-read: after the
            # lease, a marker means "may have run" and blocks a blind re-run.
            marker = datetime.now(UTC).isoformat()
            await self._state.update_task_state(
                conversation_id, org_id, {"pending_task": {**claim, "main_call_started_at": marker}},
            )
            stored = await self._state.get_task_state(conversation_id, org_id, client=client, strict=True)
            stored_pending = (stored or {}).get("pending_task") if isinstance(stored, dict) else None
            if not isinstance(stored_pending, dict) or stored_pending.get("main_call_started_at") != marker:
                raise _MainCallStartNotRecorded("main call start marker was not stored")

        progress: dict[str, Any] = {"main_call": "not_started", "on_start": record_main_call_start}
        try:
            if task_type == "create_agent":
                result = await self._create_agent(org_id, user_id, clarified, client, progress=progress)
            elif task_type == "create_assignment":
                result = await self._create_assignment(
                    org_id, user_id, clarified, client, conversation_id=conversation_id,
                )
            elif task_type == "create_workflow":
                result = await self._create_workflow(org_id, user_id, clarified, client, progress=progress)
            elif task_type == "execute_workflow":
                result = await self._execute_workflow(
                    org_id,
                    user_id,
                    clarified,
                    client,
                    conversation_id=conversation_id,
                    progress=progress,
                )
            elif task_type == "start_goal":
                result = await self._start_goal(org_id, user_id, clarified, client, progress=progress)
            elif task_type == "run_agent_task":
                result = await self._run_agent_task(org_id, user_id, clarified, client, progress=progress)
            else:
                result = ExecutionResult(
                    success=False,
                    entity_type="unknown",
                    entity_id="",
                    result_url="/ai",
                    title="Unsupported task",
                    body=f"Task type {task_type} is not supported yet.",
                )
                self._finalize_task_outcome(
                    client,
                    org_id=org_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    result=result,
                )
                return result
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "conversational execute failed org_id=%s task_type=%s error=%s",
                org_id,
                task_type,
                exc,
            )
            if task_type == "create_assignment":
                return await self._settle_raised_assignment(
                    client, org_id=org_id, user_id=user_id, conversation_id=conversation_id,
                    clarified=pending.get("params") or clarified, claimed_at=claimed_at, error=exc,
                )
            return await self._settle_raised_task(
                client, org_id=org_id, user_id=user_id, conversation_id=conversation_id,
                task_type=task_type, clarified=pending.get("params") or clarified,
                error=exc, main_call=progress["main_call"],
            )

        self._finalize_task_outcome(
            client,
            org_id=org_id,
            user_id=user_id,
            conversation_id=conversation_id,
            result=result,
        )

        if result.success:
            await self._state.update_task_state(
                conversation_id,
                org_id,
                {
                    # Always terminal ("executed"): the entity exists, so a later
                    # "yes" must replay this result instead of creating another.
                    "pending_task": {
                        "type": task_type,
                        "status": "executed",
                        "lifecycle": "COMPLETED" if result.outcome_verified else "EXECUTED_UNVERIFIED",
                        "result": result.__dict__,
                    },
                    "completed_steps": [
                        {
                            "step_id": f"execute_{task_type}",
                            "label": result.task_label or result.title,
                            "url": result.result_url,
                            "entity_type": result.entity_type,
                            "entity_id": result.entity_id,
                        }
                    ],
                    "approved_actions": [{"type": task_type, "entity_id": result.entity_id, "url": result.result_url}],
                },
            )
        else:
            body_l = str(result.body or "").lower()
            resumable = (
                "in progress" in body_l
                or "try again" in body_l
                or "waiting for approval" in body_l
            )
            await self._state.update_task_state(
                conversation_id,
                org_id,
                {
                    "pending_task": {
                        "type": task_type,
                        "status": "awaiting_confirm" if resumable else "failed",
                        "params": clarified,
                        "last_error": result.body,
                        "error_code": result.error_code,
                    }
                },
            )

        if result.outcome_verified or (
                not result.success and result.error_code not in {"OUTCOME_UNCERTAIN", "goal_run_rejected", "AGENT_NOT_ALLOWED"}):
            # A person's "no" is a decision, not a failed execution to learn from.
            await self._record_learning_outcome(org_id, user_id, result, classification)
        return result

    @staticmethod
    async def _may_change_shared_agents(client: Any, org_id: str, user_id: str) -> bool:
        from app.auth.dependencies import may_change_shared_agents

        try:
            return await asyncio.to_thread(may_change_shared_agents, client, org_id, user_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("shared_agent_role_unreadable org_id=%s error=%s", org_id, type(exc).__name__)
            return False

    async def _create_agent(
        self,
        org_id: str,
        user_id: str,
        clarified: dict[str, Any],
        client: Any,
        *,
        progress: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        from app.operators.repository import create_operator
        from app.workflows.audit import write_audit_event

        name = str(clarified.get("agent_name") or "New Agent").strip()[:120]
        purpose = str(clarified.get("agent_purpose") or "").strip()
        invoke_action = "assistant.create_agent"
        if not await self._may_change_shared_agents(client, org_id, user_id):  # Their role may have changed since they were asked.
            return ExecutionResult(success=False, entity_type="agent", entity_id="", title="Agent not created",
                                   body=SHARED_AGENT_REFUSAL, error_code="AGENT_NOT_ALLOWED")
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="tool.invoke.requested",
            resource_type="agent",
            resource_id=org_id,
            metadata={"action": invoke_action, "name": name},
        )
        await _begin_main_call(progress)
        operator = create_operator(
            client,
            org_id,
            {
                "name": name,
                "description": purpose or None,
                "role": str(clarified.get("agent_role") or "assistant"),
                "status": "inactive",
                "capabilities": [],
            },
            user_id,
        )
        _mark(progress, "returned")
        agent_id = str(operator["id"])
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="tool.invoke.completed",
            resource_type="agent",
            resource_id=agent_id,
            metadata={"action": invoke_action, "name": name},
        )
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="agent.created",
            resource_type="agent",
            resource_id=agent_id,
            metadata={"source": "conversational_execution", "name": name},
        )
        result_url = build_entity_url("agent", agent_id)
        from app.operators.repository import get_operator

        evidence = _read_back_evidence(
            lambda: get_operator(client, org_id, agent_id),
            read_action="operators.get",
            resource_id=agent_id,
            field="name",
            expected=name,
        )
        verified = evidence["verified"]
        return ExecutionResult(
            success=True,
            entity_type="agent",
            entity_id=agent_id,
            result_url=result_url,
            title=name,
            body=(
                f"Created agent “{name}”" + (f" for {purpose}" if purpose else "") + ". Open the agent page to configure connectors and workflows."
                if verified
                else f"I asked Gravitre to create agent “{name}”, but I could not read it back yet. Check the Agents page before creating it again."
            ),
            notification_type="agent_created",
            task_label=f"Created agent {name}",
            structured={"verification": evidence},
            outcome_verified=verified,
        )

    async def _claim_pending(
        self,
        conversation_id: str,
        org_id: str,
        client: Any,
        *,
        read: dict[str, Any],
        claim: dict[str, Any],
        task_type: str,
    ) -> ExecutionResult | None:
        """Claim only if the stored pending task is still the one this turn read.

        Two confirmations (a double "yes", or two re-runs after the lease) both
        read the same pending task. The claim is built from the state stored
        under the conversation lock and skipped if that task changed, then
        confirmed by a strict re-read. None: claimed. Otherwise the reply: the
        winner's "already running", or "not started" when the claim cannot be
        confirmed. Nothing has run in either case.
        """
        import inspect

        build = getattr(type(self._state), "update_task_state_from", None)
        if not inspect.iscoroutinefunction(build):
            # State doubles without the conditional save keep the plain claim.
            await self._state.update_task_state(conversation_id, org_id, {"pending_task": claim})
            return None

        def _token(row: Any) -> tuple[Any, ...]:
            row = row if isinstance(row, dict) else {}
            # Params too: a task re-staged with new details must not be claimed
            # (and run) on a confirmation of the old ones.
            params = json.dumps(row.get("params"), sort_keys=True, default=str)
            return (*(row.get(k) for k in ("type", "status", "claimed_at", "main_call_started_at")), params)

        def build_claim(stored: dict[str, Any]) -> dict[str, Any] | None:
            if _token(stored.get("pending_task")) != _token(read):
                return None  # another confirmation claimed it first
            return {"pending_task": claim}

        await self._state.update_task_state_from(
            conversation_id, org_id, build_claim, client=client,
        )
        noun, url, not_started, _ = _RAISED_TASK_COPY.get(task_type, _RAISED_TASK_COPY["default"])
        not_claimed = ExecutionResult(
            success=False, entity_type=task_type, entity_id="", result_url=url,
            title=f"{noun} not started", body=not_started, error_code="EXECUTION_NOT_STARTED",
        )
        try:
            stored = await self._state.get_task_state(conversation_id, org_id, client=client, strict=True)
        except Exception as exc:  # noqa: BLE001 - an unconfirmed claim runs nothing
            logger.warning(
                "conversational claim not confirmed org_id=%s task_type=%s error_type=%s",
                org_id, task_type, type(exc).__name__,
            )
            return not_claimed
        stored_pending = (stored or {}).get("pending_task") if isinstance(stored, dict) else None
        if _token(stored_pending) == _token(claim):
            return None
        logger.info("conversational claim lost org_id=%s task_type=%s", org_id, task_type)
        if isinstance(stored_pending, dict):
            winner = self._replay_if_already_run(stored_pending, conversation_id=conversation_id)
            if winner is not None:
                return winner
        return not_claimed

    @staticmethod
    async def _expired_claim_unresolved(
        client: Any, pending: dict[str, Any], *, task_type: str, org_id: str,
        user_id: str, conversation_id: str,
    ) -> ExecutionResult | None:
        """After the lease, block a re-run unless the first attempt provably did not run.

        Agent, workflow and agent-task claims carry ``main_call_started_at`` once
        the call that creates or starts the entity was about to run; assignments
        read their own jobs. Returns the uncertain reply that holds the claim, or
        None when a re-run is safe (or the claim has not expired).
        """
        status = str(pending.get("status") or "").strip().lower()
        if status != "executing" or not _lease_expired(pending.get("claimed_at")):
            return None
        if task_type == "create_assignment":
            claimed = _parse_claimed_at(pending.get("claimed_at"))
            existing = (
                _assignment_jobs_since(client, org_id, user_id, conversation_id, claimed)
                if conversation_id and claimed is not None else None
            )
            if existing == []:
                return None
            return ExecutionResult(
                success=False, entity_type="agent_job", entity_id="", result_url="/assignments",
                title="Assignment not confirmed",
                body="I couldn't confirm whether the assignment was saved. Check Assignments before trying again.",
                error_code="OUTCOME_UNCERTAIN",
            )
        if not pending.get("main_call_started_at"):
            return None
        noun, url, _, uncertain = _RAISED_TASK_COPY.get(task_type, _RAISED_TASK_COPY["default"])
        return ExecutionResult(
            success=False, entity_type=task_type, entity_id="", result_url=url,
            title=f"{noun} not confirmed", body=uncertain, error_code="OUTCOME_UNCERTAIN",
        )

    async def _settle_raised_assignment(
        self, client: Any, *, org_id: str, user_id: str, conversation_id: str,
        clarified: dict[str, Any], claimed_at: datetime, error: BaseException,
    ) -> ExecutionResult:
        """Release the claim of a raised assignment only when no job exists.

        Only an error with a known outcome qualifies: raised locally before the
        write, or a definite database answer. A timeout or transport error may
        follow a commit that is not yet visible, so it stays uncertain without
        a read.

        The failure may come before the job insert (missing RPC, write guard) or
        after it (read-back, audit). An independent read of this actor's jobs in
        this conversation decides. The lower bound reaches one lease back from the
        claim, so database clock skew or an earlier assignment can only make the
        answer "uncertain". Uncertain keeps the claim held until the lease
        expires; a second "yes" then replays "already running" instead of
        creating a duplicate.
        """
        existing: list[Any] | None = None
        if conversation_id and _outcome_known(error):
            existing = _assignment_jobs_since(client, org_id, user_id, conversation_id, claimed_at)
        if existing is None or existing:
            return ExecutionResult(
                success=False, entity_type="agent_job", entity_id="", result_url="/assignments",
                title="Assignment not confirmed",
                body="I couldn't confirm whether the assignment was saved. Check Assignments before trying again.",
                error_code="OUTCOME_UNCERTAIN",
            )
        return await self._release_claim(
            client, org_id=org_id, user_id=user_id, conversation_id=conversation_id,
            task_type="create_assignment", clarified=clarified,
            result=ExecutionResult(
                success=False, entity_type="create_assignment", entity_id="", result_url="/ai",
                title="Assignment not created",
                body="I couldn't create the assignment, and nothing was saved. Say yes to try again.",
                error_code="ASSIGNMENT_NOT_CREATED",
            ),
        )

    async def _release_claim(
        self, client: Any, *, org_id: str, user_id: str, conversation_id: str,
        task_type: str, clarified: dict[str, Any], result: ExecutionResult,
    ) -> ExecutionResult:
        """Record the failure and put the task back to awaiting_confirm so "yes" retries."""
        self._finalize_task_outcome(
            client, org_id=org_id, user_id=user_id, conversation_id=conversation_id, result=result,
        )
        await self._state.update_task_state(
            conversation_id,
            org_id,
            {
                "pending_task": {
                    "type": task_type,
                    "status": "awaiting_confirm",
                    "params": clarified,
                    "last_error": result.body,
                    "error_code": result.error_code,
                }
            },
        )
        return result

    async def _settle_raised_task(
        self, client: Any, *, org_id: str, user_id: str, conversation_id: str,
        task_type: str, clarified: dict[str, Any], error: BaseException, main_call: str,
    ) -> ExecutionResult:
        """Settle a raised agent, workflow or agent-task execution with fixed text.

        Released only when nothing can have happened: the call that creates or
        starts the entity never began, or the agent insert (one row) got a
        coded database answer that proves rollback. Workflow creation, workflow runs and agent
        tasks make several writes or have side effects once started, so they stay
        uncertain and keep the claim until the lease expires.
        """
        noun, url, not_started, uncertain = _RAISED_TASK_COPY.get(task_type, _RAISED_TASK_COPY["default"])
        from postgrest.exceptions import APIError

        # Once the agent insert started, only a coded database answer proves it did
        # not happen: a local ValueError can be a truncated success response.
        released = main_call == "not_started" or (
            task_type == "create_agent" and main_call == "started"
            and isinstance(error, APIError) and _outcome_known(error)
        )
        if not released:
            return ExecutionResult(
                success=False, entity_type=task_type, entity_id="", result_url=url,
                title=f"{noun} not confirmed", body=uncertain, error_code="OUTCOME_UNCERTAIN",
            )
        return await self._release_claim(
            client, org_id=org_id, user_id=user_id, conversation_id=conversation_id,
            task_type=task_type, clarified=clarified,
            result=ExecutionResult(
                success=False, entity_type=task_type, entity_id="", result_url="/ai",
                title=f"{noun} not started", body=not_started, error_code="EXECUTION_NOT_STARTED",
            ),
        )

    async def _create_assignment(
        self, org_id: str, user_id: str, clarified: dict[str, Any], client: Any,
        *, conversation_id: str | None = None,
    ) -> ExecutionResult:
        from app.operators import agent_jobs as jobs
        from app.services.conversation_write_guard import assert_org_write_allowed
        from app.workers.queue import enqueue_agent_execution_job

        assert_org_write_allowed(org_id, actor_id=user_id, resource="Gravitre assignment")
        task = str(clarified.get("assignment_task") or "").strip()
        if not task:
            raise ValueError("Assignment task is required")
        brief = (
            "Complete this assignment. The assignment itself already exists in Gravitre; "
            "do not create another assignment. Follow the task description and all constraints "
            "in the approved brief below.\n\n" + task
        )
        job = jobs.create_job(
            client, org_id, kind="operator_task", created_by=user_id,
            create_tracking_run=True,
            environment=str(clarified.get("environment_name") or current_environment()),
            payload={"task": brief, "context": {
                "source": "approved_chat_assignment", "approved_brief": task,
                **({"conversation_id": conversation_id} if conversation_id else {}),
            }},
        )
        job_id = str(job.get("id") or "")
        if not job_id:
            raise ValueError("Assignment creation returned no id")
        evidence = _read_back_evidence(
            lambda: jobs.get_job(client, org_id, job_id), read_action="agent_jobs.get",
            resource_id=job_id, field="id", expected=job_id,
        )
        from app.workflows.audit import write_audit_event

        write_audit_event(
            client, org_id=org_id, actor_id=user_id, action="assignment.created",
            resource_type="agent_job", resource_id=job_id,
            metadata={"source": "approved_chat_assignment", "creation_verified": evidence["verified"]},
        )
        queued = False
        if evidence["verified"]:
            try:
                await enqueue_agent_execution_job(job_id)
                queued = True
            except Exception as exc:  # noqa: BLE001
                logger.warning("chat_assignment_enqueue_failed job_id=%s error=%s", job_id, type(exc).__name__)
        return ExecutionResult(
            success=True, entity_type="agent_job", entity_id=job_id,
            result_url=f"/assignments/{job_id}", title="Gravitre assignment",
            body=("Assignment created and queued in Gravitre. Its result is not yet verified."
                  if queued else "Assignment saved in Gravitre. Execution has not been confirmed; check Assignments before retrying."),
            task_label="Created Gravitre assignment", outcome_verified=evidence["verified"],
            structured={"verification": evidence, "execution_queued": queued},
        )

    async def _create_workflow(
        self,
        org_id: str,
        user_id: str,
        clarified: dict[str, Any],
        client: Any,
        *,
        progress: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        from app.services.assistant_tools import tool_create_workflow

        goal = str(clarified.get("workflow_goal") or "Assistant workflow")
        trigger = str(clarified.get("workflow_trigger") or "")
        query = f"{goal}. Trigger: {trigger}" if trigger else goal
        await _begin_main_call(progress)
        output = tool_create_workflow(org_id, query, self.settings, user_id=user_id)
        _mark(progress, "returned")
        if output.get("error"):
            return ExecutionResult(
                success=False,
                entity_type="workflow",
                entity_id="",
                result_url="/workflows",
                title="Workflow creation failed",
                body=str(output.get("error")),
            )
        workflow_id = str(output.get("id") or "")
        result_url = build_entity_url("workflow", workflow_id)
        name = str(output.get("name") or goal)
        from app.workflows.repository import get_workflow_def

        evidence = _read_back_evidence(
            lambda: get_workflow_def(client, org_id, workflow_id) if workflow_id else None,
            read_action="workflows.get",
            resource_id=workflow_id,
            field="name",
            expected=name,
        )
        verified = evidence["verified"]
        return ExecutionResult(
            success=True,
            entity_type="workflow",
            entity_id=workflow_id,
            result_url=result_url,
            title=name,
            body=(
                f"Created draft workflow “{name}”. Open the builder to add steps and publish."
                if verified
                else f"I asked Gravitre to create workflow “{name}”, but I could not read it back yet. Check Workflows before creating it again."
            ),
            notification_type="workflow_created",
            task_label=f"Created workflow {name}",
            structured={"verification": evidence},
            outcome_verified=verified,
        )

    async def _execute_workflow(
        self,
        org_id: str,
        user_id: str,
        clarified: dict[str, Any],
        client: Any,
        conversation_id: str | None = None,
        progress: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        from app.services.assistant_tools import tool_execute_workflow
        from app.workflows.audit import write_audit_event

        query = str(clarified.get("query") or clarified.get("workflow_name") or "").strip()
        workflow_id = str(clarified.get("workflow_id") or "").strip()
        if workflow_id and workflow_id not in query:
            query = workflow_id
        env = str(clarified.get("environment_name") or current_environment())
        invoke_action = "assistant.execute_workflow"
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="tool.invoke.requested",
            resource_type="workflow",
            resource_id=workflow_id or org_id,
            metadata={
                "action": invoke_action,
                "workflow_id": workflow_id or None,
                "workflow_name": clarified.get("workflow_name"),
            },
        )
        parent_plan = str(
            clarified.get("plan_id")
            or clarified.get("parent_plan_id")
            or clarified.get("execution_plan_id")
            or ""
        ).strip()
        await _begin_main_call(progress)
        output = tool_execute_workflow(
            org_id,
            query,
            self.settings,
            user_id=user_id,
            environment_name=env,
            conversation_id=conversation_id or str(clarified.get("conversation_id") or "").strip() or None,
            plan_id=parent_plan or None,
        )
        _mark(progress, "returned")
        if output.get("error"):
            write_audit_event(
                client,
                org_id=org_id,
                actor_id=user_id or "system",
                action="tool.invoke.failed",
                resource_type="workflow",
                resource_id=workflow_id or org_id,
                metadata={"action": invoke_action, "error": output.get("error"), "message": output.get("message")},
            )
            return ExecutionResult(
                success=False,
                entity_type="workflow",
                entity_id=workflow_id,
                result_url=build_entity_url("workflow", workflow_id) if workflow_id else "/workflows",
                title="Workflow execution failed",
                body=str(output.get("message") or output.get("error")),
                error_code=str(output.get("error") or "workflow_execute_failed"),
            )
        run_id = str(output.get("runId") or "")
        wf_id = str(output.get("workflowId") or workflow_id)
        wf_name = str(output.get("workflowName") or clarified.get("workflow_name") or "Workflow")
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="tool.invoke.completed",
            resource_type="workflow",
            resource_id=wf_id or org_id,
            metadata={
                "action": invoke_action,
                "workflow_id": wf_id,
                "run_id": run_id,
                "status": output.get("status"),
            },
        )
        result_url = build_entity_url("workflow_run", run_id) if run_id else build_entity_url("workflow", wf_id)
        # The run row is the source of record: the runtime only writes "completed"
        # after every consequential step is proven, so report what it says.
        run_status = _read_run_status(client, org_id, run_id) or str(output.get("status") or "").lower()
        success, verified, body = _workflow_run_report(wf_name, run_status)
        return ExecutionResult(
            success=success,
            entity_type="workflow_run",
            entity_id=run_id or wf_id,
            result_url=result_url,
            title=wf_name,
            body=body,
            notification_type="workflow_executed",
            task_label=f"Executed workflow {wf_name}",
            structured={
                "runId": run_id,
                "workflowId": wf_id,
                "status": run_status or output.get("status"),
                **(
                    {
                        "verification": {
                            "verified": True,
                            "method": "workflow_run_terminal",
                            "read_action": "workflow_runs.get",
                            "resource_id": run_id,
                            "observed": run_status,
                        }
                    }
                    if verified
                    else {}
                ),
            },
            outcome_verified=verified,
            error_code=None if success else "workflow_run_failed",
        )

    async def _start_goal(
        self, org_id: str, user_id: str, clarified: dict[str, Any], client: Any,
        progress: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        """Start the confirmed Goal revision. A start is never reported as a result."""
        from app.services.assistant_goal_start import start_goal
        from app.services.conversation_write_guard import assert_org_write_allowed
        from app.workflows.audit import write_audit_event

        assert_org_write_allowed(org_id, actor_id=user_id, resource="saved Goal start")
        goal_id, revision = str(clarified["objective_id"]), str(clarified["revision_id"])
        name = str(clarified.get("goal_name") or "Goal")

        def audit(action: str, **metadata: Any) -> None:
            write_audit_event(
                client, org_id=org_id, actor_id=user_id or "system", action=action,
                resource_type="goal", resource_id=goal_id,
                metadata={"action": "assistant.start_goal", "revision_id": revision, **metadata},
            )

        audit("tool.invoke.requested")
        await _begin_main_call(progress)
        output = await start_goal(
            client, self.settings, org_id=org_id, actor_id=user_id, objective_id=goal_id, revision_id=revision,
            environment_name=str(clarified.get("environment_name") or current_environment()),
        )
        _mark(progress, "returned")
        if output.get("error"):
            audit("tool.invoke.failed", error=output["error"])
            return ExecutionResult(
                success=False, entity_type="goal", entity_id=goal_id, result_url=f"/goals/{goal_id}",
                title="Goal not started", body=output["error"], error_code="goal_not_started",
            )
        run_id = str(output.get("runId") or "")
        audit("tool.invoke.completed", run_id=run_id or None, started=output["started"])
        status = _read_run_status(client, org_id, run_id) or ""
        if status == "cancelled" and not output["started"] and _run_was_rejected(client, org_id, run_id):
            # A person said no to this plan. Asking again neither revives that run nor opens another.
            return ExecutionResult(
                success=False, entity_type="workflow_run", entity_id=run_id,
                result_url=build_entity_url("workflow_run", run_id), title=name, error_code="goal_run_rejected",
                body="This goal's run wasn't approved, so it didn't run. That decision stands, and I didn't start it again.",
                structured={**output, "status": status, "approvalStatus": "rejected"},
            )
        waiting = status in {"pending_approval", "awaiting_approval"}
        body = ("This goal's plan was already started, so I didn't start it again."
                if not output["started"] else "The goal's run is recorded.")
        if waiting:
            body += " It's waiting for approval in Gravitre, and nothing changes until someone approves it."
        elif status in {"failed", "cancelled", "rejected"}:
            body += " That run didn't finish. To run it again, re-check its plan on the Goals page first."
        others = int(output.get("otherStepsNotStarted") or 0) if output["started"] else 0
        if others:
            body += (" One other step in its plan didn't start." if others == 1
                     else f" {others} other steps in its plan didn't start.") + " Its plan is on the Goals page."
        return ExecutionResult(
            success=True, entity_type="workflow_run" if run_id else "goal", entity_id=run_id or goal_id,
            result_url=build_entity_url("workflow_run", run_id) if run_id else f"/goals/{goal_id}",
            title=name, body=body, task_label=f"Started goal {name}",
            structured={**output, "status": status or output.get("status")},
        )

    async def _run_agent_task(
        self,
        org_id: str,
        user_id: str,
        clarified: dict[str, Any],
        client: Any,
        *,
        progress: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        from app.services.assistant_tools import tool_run_agent_task
        from app.workflows.audit import write_audit_event

        task = str(clarified.get("task") or "").strip()
        agent_id = str(clarified.get("agent_id") or "").strip() or None
        agent_name = str(clarified.get("agent_name") or "Agent")
        invoke_action = "assistant.run_agent_task"
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="tool.invoke.requested",
            resource_type="agent",
            resource_id=agent_id or org_id,
            metadata={"action": invoke_action, "agent_id": agent_id, "task": task[:200]},
        )
        await _begin_main_call(progress)
        output = await tool_run_agent_task(
            org_id,
            task,
            self.settings,
            agent_id=agent_id,
            user_id=user_id,
        )
        _mark(progress, "returned")
        resolved_id = str(output.get("agentId") or agent_id or "")
        if output.get("error"):
            write_audit_event(
                client,
                org_id=org_id,
                actor_id=user_id or "system",
                action="tool.invoke.failed",
                resource_type="agent",
                resource_id=resolved_id or org_id,
                metadata={"action": invoke_action, "error": output.get("error")},
            )
            return ExecutionResult(
                success=False,
                entity_type="agent",
                entity_id=resolved_id,
                result_url=build_entity_url("agent", resolved_id) if resolved_id else "/agents",
                title="Agent task failed",
                body=str(output.get("error")),
            )
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=user_id or "system",
            action="tool.invoke.completed",
            resource_type="agent",
            resource_id=resolved_id or org_id,
            metadata={
                "action": invoke_action,
                "agent_id": resolved_id,
                "status": output.get("status"),
                "react_trace_steps": output.get("reactTraceSteps"),
            },
        )
        name = str(output.get("agentName") or agent_name)
        out_text = str(output.get("output") or "").strip()
        outcome = output.get("outcome") if isinstance(output.get("outcome"), dict) else {}
        verified = bool(output.get("outcomeVerified"))
        outcome_status = str(outcome.get("status") or "")
        body = out_text[:500] if out_text else f"Agent “{name}” finished the task."
        if not verified and int(outcome.get("consequential") or 0):
            body += (
                f"\n\nNote: {int(outcome.get('verified') or 0)} of {int(outcome.get('consequential') or 0)} "
                "changes it made are confirmed in the source system; I could not confirm the rest yet."
            )
        return ExecutionResult(
            success=outcome_status != "failed",
            entity_type="agent",
            entity_id=resolved_id,
            result_url=build_entity_url("agent", resolved_id) if resolved_id else "/agents",
            title=name,
            body=body,
            notification_type="agent_task_completed",
            task_label=f"Ran agent {name}",
            structured={
                "status": output.get("status"),
                "output": output.get("output"),
                "outcome": outcome,
                **(
                    {"verification": {"verified": True, "method": "agent_outcome", "kind": "agent", **outcome}}
                    if verified
                    else {}
                ),
            },
            outcome_verified=verified,
        )

    async def _record_learning_outcome(
        self,
        org_id: str,
        user_id: str,
        result: ExecutionResult,
        classification: dict[str, Any],
    ) -> None:
        try:
            from app.services.intelligence_outcome_coordinator import get_intelligence_outcome_coordinator

            coordinator = get_intelligence_outcome_coordinator(self.settings)
            coordinator.record_response_async(
                org_id,
                agent_id=None,
                message_id=None,
                action_taken={
                    "type": "conversational_execute",
                    "entity_type": result.entity_type,
                    "entity_id": result.entity_id,
                    "action_type": result.notification_type,
                },
                response={
                    "answer": result.body,
                    "success": result.success,
                    "url": result.result_url,
                    "strategy_key": "conversational_execute:v1",
                },
                classification={
                    **classification,
                    "intent": "workflow_planning",
                    "learning_layers": ["v1", "v7", "v8"],
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("learning outcome record skipped: %s", exc)


_conversational_execution_service: ConversationalExecutionService | None = None


def get_conversational_execution_service(
    settings: Settings | None = None,
) -> ConversationalExecutionService:
    global _conversational_execution_service
    if _conversational_execution_service is None or settings is not None:
        _conversational_execution_service = ConversationalExecutionService(settings)
    return _conversational_execution_service

