"""Read-only qualification for the signed SLA Rescue option. No prediction or execution authority.

Only the internal admission observer supplies a trigger and claim, after Core
has bound the actual workflow. No caller-supplied snapshot or outcome input.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, time, timedelta

from app.core.durable_insert import outcome_delivery_id
from app.ml.training_consent import SETTINGS_KEY, consent_is_approved
from app.services.domain_events import OUTBOX_TABLE
from app.services.event_triggered_runs import WEBHOOK_EVENT_RECEIPTS_TABLE
from app.services.objective_continuation import current_execution_role
from app.services.objective_capability_composer import execution_requests, load_objective
from app.services.objective_completion import agreed_dated_target
from app.services.objective_decision_lineage import plan_decision_resolves
from app.services.objective_execution_scope import (
    ObjectivePlayClaim, active_environment_id, existing_objective_claim, objective_claims, objective_environment_id,
)
from app.services.objective_ticket_trigger import (
    ADMISSION, PLAY, RescueScope, ThresholdEvent, TicketTrigger, visible_approval_runs,
)
from app.workflows.repository import get_active_workflow_version, get_run_with_steps

MODEL = "workflow_duration_forecaster"


@dataclass(frozen=True, slots=True)
class WorkflowOption:
    org: str
    workspace: str
    environment: str
    actor: str
    goal: str
    revision: str
    decision: str
    play_run: str
    installation: str
    workflow: str
    version: str
    run: str
    permission_scope: str
    permission_at: datetime
    decision_at: datetime
    deadline_exclusive: datetime
    step_count: int
    input_digest: str


@dataclass(frozen=True, slots=True)
class DeadlineEvidence:
    option: WorkflowOption | None = None

    @property
    def forecast(self) -> str:
        # The deployed models consume observed-run features. Neither is eligible here.
        return "unknown"


@dataclass(frozen=True, slots=True)
class ObservedTiming:
    run: str
    created_at: datetime
    completed_at: datetime
    elapsed: timedelta  # Includes approval wait, like the collector's timestamp fallback.
    completed_in_window: bool


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _utc(raw: str) -> datetime:
    value = datetime.fromisoformat(raw)
    if value.utcoffset() is None:
        raise ValueError("Timestamp missing timezone")
    return value.astimezone(UTC)


def _option(client, trigger: TicketTrigger, claim: ObjectivePlayClaim, at: datetime, *, pending: bool) -> WorkflowOption | None:
    """Re-read the same scoped option and permission, including on the evaluation side."""
    scope = trigger.scope
    org, env = trigger.org, scope.environment
    workflow = trigger.event.workflow_id
    if (org, trigger.actor, str(scope.environment_id), str(scope.objective_id), str(scope.revision_id)) != (
        claim.org_id, claim.actor_id, claim.environment_id, claim.objective_id, claim.revision
    ):
        return None
    trigger.role(client)
    settings, = client.table("organizations").select("settings").eq("id", org).limit(2).execute().data
    consents = (settings.get("settings") or {}).get(SETTINGS_KEY) or {}
    if not consent_is_approved(consents, MODEL):
        return None
    permission = consents[MODEL]
    approved = _utc(permission["recorded_at"])
    goal = load_objective(client, org, claim.objective_id)
    if (not goal or goal["status"] != "active" or approved > at
            or objective_environment_id(client, org, env, goal) != claim.environment_id):
        return None
    plan = goal["plan"]
    contract = goal["success_metrics"]["contract"]
    dates = agreed_dated_target(contract, claim.environment_id)
    if (not dates or not dates[0] <= at.date() <= dates[1] or plan["id"] != claim.revision
            or _utc(plan["estimated_impact"]["planned_at"]) > at):
        return None

    installation, = (client.table("play_installations").select("id,operating_mode,play_version")
                     .eq("id", str(scope.installation_id)).eq("play_key", PLAY).eq("org_id", org)
                     .eq("environment_name", env).eq("status", "active").limit(2).execute().data)
    steps = [step for step in plan["proposed_steps"] if step["playKey"] == PLAY]
    if len(steps) != 1 or steps[0].get("movesPrimary") is not True:
        return None
    requests = execution_requests(steps, {PLAY: installation}, claim.objective_id)
    if requests[0]["state"] != "runnable":
        return None
    trigger.check_plan(requests, claim.environment_id, plan["id"])
    rebuilt, = objective_claims(org_id=org, environment_id=claim.environment_id, actor_id=trigger.actor,
                                objective_id=claim.objective_id, plan=plan, requests=requests, key=None)
    if (rebuilt.run_id, rebuilt.request_digest) != (claim.run_id, claim.request_digest):
        return None
    reservation = existing_objective_claim(client, claim, play_key=PLAY)
    run = trigger.workflow_run_id(claim)
    if not reservation:
        return None
    meta = reservation["metadata"]
    if (meta.get("ticket_workflow_run_id") != run or meta.get("plan_revision_id") != claim.revision
            or not plan_decision_resolves(org_id=org, objective_id=claim.objective_id,
                                          revision_id=claim.revision, step_key=PLAY, decision_id=meta.get("decision_id"))):
        return None
    if pending:
        if reservation["status"] != "running" or reservation["workflow_run_ids"] != []:
            return None
        # No target timing, steps or labels are read to construct the option.
        if client.table("workflow_runs").select("id").eq("org_id", org).eq("id", run).limit(1).execute().data:
            return None
    elif reservation["workflow_run_ids"] != [run]:
        return None
    active = get_active_workflow_version(client, org, workflow, env)
    if not active or active["id"] != str(scope.version_id):
        return None
    # Reuse Core's template, connector and operator checks. Never retain ticket fields.
    trigger.bind(client, org, workflow, env, active, requests[0]["capabilityVendors"])
    deadline = datetime.combine(dates[1] + timedelta(days=1), time.min, tzinfo=UTC)
    return WorkflowOption(org, claim.environment_id, env, trigger.actor, claim.objective_id, claim.revision,
                          meta["decision_id"], claim.run_id, installation["id"], workflow, active["id"], run,
                          permission["scope_digest"], approved, at, deadline, len(active["definition"]["steps"]),
                          _digest([contract, permission, trigger.admission(claim), active["definition"]]))


def capture(client, trigger: TicketTrigger, claim: ObjectivePlayClaim) -> DeadlineEvidence:
    """Only for a new reservation before its workflow insert, never reconstructed on replay."""
    try:
        return DeadlineEvidence(_option(client, trigger, claim, datetime.now(UTC), pending=True))
    except Exception:
        # This optional observation may not grant or block dispatch on a failed read.
        return DeadlineEvidence()


def evaluate(client, trigger: TicketTrigger, claim: ObjectivePlayClaim, evidence: DeadlineEvidence) -> ObservedTiming | None:
    """Read terminal timing separately. No learner, credit, audit or provider writes."""
    option = evidence.option
    if option is None:
        return None
    try:
        if _option(client, trigger, claim, option.decision_at, pending=False) != option:
            return None
        row = get_run_with_steps(client, option.org, option.run, option.environment)
        if not row or not visible_approval_runs(client, option.org, option.environment, [row]):
            return None
        play = row["parameters"]["play"]
        if (row["run_type"] != "execute" or row["status"] != "completed" or row["approval_status"] != "approved"
                or row["parameters"].get("outcome_finalized") is not True
                or row["workflow_id"] != option.workflow or row["workflow_version_id"] != option.version
                or row["triggered_by"] != option.actor or play["run_id"] != option.play_run
                or play["installation_id"] != option.installation or play["objective_id"] != option.goal
                or play["plan_revision_id"] != option.revision or play["decision_id"] != option.decision):
            return None
        start, end = _utc(row["created_at"]), _utc(row["completed_at"])
        if not option.decision_at <= start < end <= datetime.now(UTC):
            return None
        return ObservedTiming(option.run, start, end, end - start, end < option.deadline_exclusive)
    except Exception:
        return None


# Internal, provider-free qualification only. No live subscription or model call.
OBSERVED = "workflow.deadline_input_observed"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class ObserverScope:
    org: str
    actor: str
    environment: str
    workspace: str
    play_run: str

    @property
    def delivery_id(self) -> str:
        return outcome_delivery_id(self.org, self.play_run, "prestart", OBSERVED)


def _lineage(client, scope: ObserverScope):
    """Resolve the signed admission again. Never re-enter dispatch or acquire a claim."""
    org, actor = scope.org, scope.actor
    if (current_execution_role(client, org, actor) not in {"owner", "admin"}
            or active_environment_id(client, org, scope.environment) != scope.workspace):
        raise ValueError("Inactive observer scope")
    play, = (client.table("play_runs").select("metadata,installation_id").eq("org_id", org).eq("created_by", actor)
             .eq("play_key", PLAY).eq("trigger_type", "webhook").eq("id", scope.play_run)
             .eq("metadata->objective_execution->>environment_id", scope.workspace).limit(2).execute().data)
    meta = play["metadata"]
    marker = meta["objective_execution"]
    claim = ObjectivePlayClaim(org, scope.workspace, actor, meta["objective_id"], marker["revision"],
                               marker["key_digest"], marker["request_digest"], marker["index"],
                               marker.get("intervention_slot"))
    if claim.run_id != scope.play_run or marker != claim.marker():
        raise ValueError("Changed Play reservation")
    row, = (client.table(OUTBOX_TABLE).select("*").eq("org_id", org).eq("event_type", ADMISSION)
            .eq("payload->>play_run_id", scope.play_run).limit(2).execute().data)
    payload = row["payload"]
    event = ThresholdEvent.model_validate(payload["event"])
    workflow, = (client.table("workflow_defs").select("webhook_config").eq("org_id", org)
                 .eq("id", event.workflow_id).eq("status", "active").limit(2).execute().data)
    config = workflow["webhook_config"]
    rescue = RescueScope.model_validate(config["sla_rescue"])
    trigger = TicketTrigger(rescue, event, actor, org, payload["config_digest"])
    if (config.get("enabled") is not True or config.get("configured_by") != actor
            or play["installation_id"] != str(rescue.installation_id)
            or rescue.environment != scope.environment or str(rescue.environment_id) != scope.workspace
            or row["schema_version"] != 1 or any(row.get(k) != v for k, v in trigger.admission(claim).items())):
        raise ValueError("Unmatched admission")
    receipt, = (client.table(WEBHOOK_EVENT_RECEIPTS_TABLE).select("received_at")
                .eq("org_id", org).eq("provider", "webhook")
                .eq("event_id", f"{event.event_id}:{event.workflow_id}").limit(2).execute().data)
    if _utc(receipt["received_at"]) != _utc(row["created_at"]):
        raise ValueError("Unmatched receipt")
    return trigger, claim, row["event_id"], _utc(row["created_at"])


def observation_stamp(option: WorkflowOption, event_id: str, admitted: datetime) -> dict:
    """The only extra audit fields. No ticket, secret, target, steps or model payload."""
    if admitted > option.decision_at:
        raise ValueError("Decision predates admission")
    fields = {k: v.isoformat() if isinstance(v, datetime) else v for k, v in asdict(option).items()}
    return {"version": 1, "observed_us": (option.decision_at - _EPOCH) // timedelta(microseconds=1),
            "binding": _digest([OBSERVED, 1, event_id, admitted.isoformat(), fields])}


def _restore(client, scope: ObserverScope, *, pending: bool):
    trigger, claim, event_id, admitted = _lineage(client, scope)
    copies = []
    for table, field in (("audit_events", "metadata"), ("audit_logs", "details")):
        row, = (client.table(table).select(f"id,created_at,{field}").eq("org_id", scope.org)
                .eq("actor_id", scope.actor).eq("resource_type", "play_run").eq("resource_id", scope.play_run)
                .eq("action", OBSERVED).limit(2).execute().data)
        if row["id"] != scope.delivery_id:
            raise ValueError("Wrong observation")
        copies.append((row[field], _utc(row["created_at"])))
    micros = copies[0][0]["observed_us"]
    if type(micros) is not int:
        raise ValueError("Invalid decision clock")
    at = _EPOCH + timedelta(microseconds=micros)
    option = _option(client, trigger, claim, at, pending=pending)
    if option is None:
        raise ValueError("Option no longer eligible")
    expected = observation_stamp(option, event_id, admitted)
    if any(_digest(stamp) != _digest(expected) or not at <= written <= datetime.now(UTC)
           for stamp, written in copies):
        raise ValueError("Incomplete or stale observation")
    if not pending:
        run, = (client.table("workflow_runs").select("created_at").eq("org_id", scope.org)
                .eq("environment_id", scope.workspace).eq("id", option.run).eq("triggered_by", scope.actor)
                .eq("workflow_version_id", option.version).limit(2).execute().data)
        if max(written for _, written in copies) > _utc(run["created_at"]):
            raise ValueError("Observation recorded after insertion")
    return trigger, claim, DeadlineEvidence(option)


def reopen(client, scope: ObserverScope, *, pending: bool) -> DeadlineEvidence:
    try:
        return _restore(client, scope, pending=pending)[2]
    except Exception:
        return DeadlineEvidence()


def recovered_timing(client, scope: ObserverScope) -> ObservedTiming | None:
    """Only a matching pre-insert pair can qualify a later timing. Missing history stays unknown."""
    try:
        trigger, claim, evidence = _restore(client, scope, pending=False)
        return evaluate(client, trigger, claim, evidence)
    except Exception:
        return None
