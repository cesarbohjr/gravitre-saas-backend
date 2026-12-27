"""Signed threshold input for exactly one installed SLA Rescue Objective step.

The admin pins the scope, the signer supplies only the ticket and signal.
Neither can supply a write argument, an approval or a measurement.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.connectors.constants import ACTIVE_CONNECTOR_STATUSES
from app.services.objective_continuation import current_execution_role

PLAY = "sla-rescue"
ADMISSION = "objective.sla_rescue_requested"
CONSUMER = "sla_rescue.reserve_v1"


class TicketMeteringHold(HTTPException):
    """Safe for both a new event and a partially admitted retry."""

    def __init__(self):
        super().__init__(503, "SLA Rescue is on hold. Atomic usage and overage metering could not be confirmed. "
                              "Retry with the same event ID.")


class RescueScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    objective_id: UUID
    revision_id: UUID
    installation_id: UUID
    version_id: UUID
    connector_id: UUID
    environment_id: UUID
    environment: str = Field(min_length=1, max_length=128)


class ThresholdEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    workflow_id: str
    event_id: str = Field(min_length=1, max_length=200)
    ticket_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    sla_minutes_remaining: int = Field(ge=0, le=60)


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _require(valid: Any) -> None:
    if not valid:
        raise HTTPException(409, "SLA Rescue trigger scope changed or unavailable")


@dataclass(frozen=True)
class TicketTrigger:
    scope: RescueScope
    event: ThresholdEvent
    actor: str
    org: str
    config_digest: str
    delivery: dict | None = None

    def role(self, client):
        role = current_execution_role(client, self.org, self.actor)
        if role not in {"admin", "owner"}:
            raise HTTPException(403, "SLA Rescue trigger administrator required")
        return role

    def check_plan(self, runnable, environment_id, revision):
        _require(str(self.scope.environment_id) == environment_id and str(self.scope.revision_id) == revision
                 and len(runnable) == 1 and runnable[0]["playKey"] == PLAY
                 and str(runnable[0]["installationId"]) == str(self.scope.installation_id))

    def admission(self, claim):
        return {
            "org_id": self.org, "event_type": ADMISSION, "aggregate_type": "workflow",
            "aggregate_id": self.event.workflow_id,
            "idempotency_key": _digest([self.org, self.event.workflow_id, self.event.event_id]),
            "payload": {
                "event": self.event.model_dump(), "actor": self.actor,
                "config_digest": self.config_digest, "play_run_id": claim.run_id,
                "claim_digest": _digest(claim.marker()),
            },
            "criticality": "critical",
        }

    def workflow_run_id(self, claim):
        # The existing Play slot owns exactly one immutable workflow identity.
        return str(uuid5(UUID(claim.run_id), "sla-rescue:" + self.event.workflow_id))

    def require_reservation(self, client, claim, expected):
        _require(self.delivery is not None)
        rows = (client.table("play_runs").select("*").eq("org_id", self.org)
                .eq("id", claim.run_id).limit(2).execute().data or [])
        _require(len(rows) == 1 and all(rows[0].get(k) == v for k, v in expected.items()
                                        if k != "started_at"))

    @staticmethod
    def step_id(run_id, step):
        return str(uuid5(UUID(run_id), "pending:" + step["id"]))

    def require_metering(self, client):
        from app.billing.service import atomic_workflow_metering_available, get_plan_for_org

        try:
            included = get_plan_for_org(client, self.org)["workflow_runs_included"]
            if type(included) is int and (included == 0 or (
                    included > 0 and atomic_workflow_metering_available(client, self.org))):
                return
        except Exception:
            # Never expose a billing lookup failure or database details to the signer.
            pass
        raise TicketMeteringHold()

    @staticmethod
    def creation_contract(plan, approval_floor):
        # A pre-contract creator used a random billing key. Neither generation
        # may adopt the other's unlinked run and guess whether it was charged.
        # reconnect compares the full server-generated parameters before repair.
        # A v1 positive-allowance run may have committed only usage.
        # A duplicate RPC result cannot prove the historical overage.
        included = plan.get("workflow_runs_included")
        if type(included) is not int or included < 0:
            raise TicketMeteringHold()
        return _digest({"version": 2 if included else 1, "floor": bool(approval_floor),
                        "included": included})

    def record_creation(self, client, run_id, plan, approval_floor):
        """Confirm both audit projections and run-meter identity before publishing approval."""
        from datetime import datetime, timezone

        from app.billing.service import (
            apply_usage_with_overage, derive_idempotency_key, get_current_period, get_default_usage_quantity,
        )
        from app.core.durable_insert import outcome_delivery_id
        from app.workflows.audit import write_audit_event
        from app.workflows.constants import (
            AUDIT_ACTION_EXECUTE_CREATED, AUDIT_ACTION_EXECUTE_PENDING_APPROVAL, RESOURCE_TYPE_WORKFLOW_RUN,
        )

        rows = (client.table("workflow_runs").select("created_at,parameters")
                .eq("id", run_id).eq("org_id", self.org).eq("environment_id", str(self.scope.environment_id))
                .eq("workflow_id", self.event.workflow_id).eq("triggered_by", self.actor)
                .eq("status", "pending_approval").limit(2).execute().data or [])
        _require(len(rows) == 1 and rows[0]["parameters"].get("_core_ticket_creation")
                 == self.creation_contract(plan, approval_floor))
        created = datetime.fromisoformat(rows[0]["created_at"])
        _require(created.tzinfo is not None)
        start, end = get_current_period(created.astimezone(timezone.utc))
        source = {"source": "workflow_run", "source_id": run_id}
        metric = "workflow_runs"
        quantity = get_default_usage_quantity(metric)
        key = derive_idempotency_key(self.org, metric, start, source)
        expected = {**source, "environment": self.scope.environment, "quantity": quantity,
                    "metric_type": metric, "period_start": start.isoformat(), "period_end": end.isoformat()}
        try:
            apply_usage_with_overage(client, self.org, self.scope.environment, metric, quantity,
                                     plan, start, end, metadata=source,
                                     require_atomic=plan["workflow_runs_included"] > 0)
            # Ignore-duplicates on the non-atomic writer does not verify payload.
            usage = (client.table("usage_tracking").select(",".join(expected)).eq("org_id", self.org)
                     .eq("idempotency_key", key).limit(2).execute().data or [])
        except Exception:
            # The RPC may have committed before transport loss. Leave the
            # original admission for the relay and never use a split writer.
            if plan["workflow_runs_included"] > 0:
                raise TicketMeteringHold() from None
            raise
        _require(len(usage) == 1 and all(usage[0].get(k) == v for k, v in expected.items()))

        meta = {"workflow_id": self.event.workflow_id}
        audits = [(AUDIT_ACTION_EXECUTE_CREATED, meta), (AUDIT_ACTION_EXECUTE_PENDING_APPROVAL, meta)]
        if approval_floor:
            audits.insert(0, ("policy.override.approval_floor_applied", {**meta, "forced_required_approvals": 1}))
        for action, metadata in audits:
            if not write_audit_event(
                client, org_id=self.org, actor_id=self.actor, action=action,
                resource_type=RESOURCE_TYPE_WORKFLOW_RUN, resource_id=run_id, metadata=metadata,
                delivery_id=outcome_delivery_id(self.org, run_id, "pending_approval", action),
            ):
                raise HTTPException(503, "Ticket creation audit unavailable")

    def reconnect(self, client, claim, *, definition, parameters, run_hash,
                  required_approvals, approver_roles, source):
        """Only reattach the original, still untouched approval snapshot."""
        from app.services.run_approver_rules import SOURCE_KEY, SOURCES
        from app.workflows.repository import create_step, get_run_with_steps

        run_id = self.workflow_run_id(claim)
        owners = (client.table("workflow_runs").select("id").eq("org_id", self.org)
                  .eq("parameters->play->>run_id", claim.run_id).limit(2).execute().data or [])
        if not owners:
            return None
        _require(self.delivery is not None and len(owners) == 1 and owners[0]["id"] == run_id)
        run = get_run_with_steps(client, self.org, run_id, self.scope.environment)
        expected = {
            "org_id": self.org, "id": run_id, "workflow_id": self.event.workflow_id,
            "workflow_version_id": str(self.scope.version_id), "trigger_type": "webhook",
            "triggered_by": self.actor, "run_type": "execute", "status": "pending_approval",
            "approval_status": "pending_approval", "environment": self.scope.environment,
            "environment_id": claim.environment_id, "definition_snapshot": definition,
            "run_hash": run_hash, "required_approvals": required_approvals,
            "approver_roles": list(approver_roles),
            "parameters": {**parameters, **({SOURCE_KEY: source} if source in SOURCES else {})},
        }
        _require(run and _digest({k: run.get(k) for k in expected}) == _digest(expected))
        _require(not client.table("run_approvals").select("run_id").eq("org_id", self.org)
                 .eq("run_id", run_id).limit(1).execute().data)
        # A stopped worker can leave only a prefix of the pending steps.
        # Stable primary keys also fence an overlapping original worker.
        steps = run["steps"]
        planned = definition["steps"]
        _require(len(steps) <= len(planned))
        for i, step in enumerate(planned):
            fields = dict(run_id=run_id, org_id=self.org, step_id=step["id"], step_index=i,
                          step_name=step["name"], step_type=step["type"])
            uid = self.step_id(run_id, step)
            if i < len(steps):
                _require(steps[i]["id"] == uid and steps[i]["status"] == "pending"
                         and all(steps[i].get(k) == v for k, v in fields.items()))
            else:
                inserted = create_step(client, ticket_step_id=uid, **fields)
                _require(inserted["id"] == uid and inserted["status"] == "pending")
        return {"run_id": run_id, "status": "pending_approval", "approval_required": True}

    def link(self, client, claim, ids, status):
        run_id = self.workflow_run_id(claim)
        _require(ids == [run_id] and status == "awaiting_approval")
        # Never replace a link committed by a concurrent delivery.
        saved = (client.table("play_runs").update({"workflow_run_ids": ids, "status": status})
                 .eq("org_id", self.org).eq("id", claim.run_id).eq("status", "running")
                 .eq("created_by", self.actor).eq("installation_id", str(self.scope.installation_id))
                 .eq("metadata->>ticket_workflow_run_id", run_id)
                 .eq("workflow_run_ids", "{}").execute().data or [])
        _require(len(saved) == 1 and saved[0].get("workflow_run_ids") == ids)

    def claim_event(self, client, claim):
        """Persist the authorized request before taking the provider-wide fence.

        Only the relay may resume an interrupted owner. Never reconstruct an
        admission from a bare receipt, or release a possibly committed claim.
        """
        from app.services.domain_events import OUTBOX_TABLE
        from app.services.event_triggered_runs import (
            CLAIMED, DUPLICATE, UNAVAILABLE, WEBHOOK_EVENT_RECEIPTS_TABLE, claim_webhook_event,
        )

        expected = self.admission(claim)
        key = f"{self.event.event_id}:{self.event.workflow_id}"

        def receipts():
            return (client.table(WEBHOOK_EVENT_RECEIPTS_TABLE).select("received_at")
                    .eq("org_id", self.org).eq("provider", "webhook").eq("event_id", key)
                    .limit(2).execute().data or [])

        try:
            if self.delivery is None:
                # A historical/generic receipt cannot authorize a new outbox row.
                _require(not receipts())
                # Preserve the conflict for a prior signer or generic receipt.
                # Meter only an eligible admission, before its first write.
                self.require_metering(client)
                (client.table(OUTBOX_TABLE).upsert(
                    expected, on_conflict="event_type,idempotency_key", ignore_duplicates=True,
                ).execute())
            rows = (client.table(OUTBOX_TABLE).select("*").eq("event_type", ADMISSION)
                    .eq("org_id", self.org).eq("idempotency_key", expected["idempotency_key"])
                    .limit(2).execute().data or [])
            _require(len(rows) == 1)
            row = rows[0]
            _require(row["schema_version"] == 1 and row["status"] in {"pending", "processing"}
                     and all(row.get(k) == v for k, v in expected.items()))
            if self.delivery is not None:
                _require(row["status"] == "processing" and row["event_id"] == self.delivery["event_id"]
                         and row["lease_owner"] == self.delivery["lease_owner"])
                self.require_metering(client)
            # Both records preserve the original database admission time. A
            # racing generic receipt must never be adopted by this consumer.
            admitted = row["created_at"]
            state = claim_webhook_event(client, org_id=self.org, provider="webhook",
                                        event_id=key, received_at=admitted)
            if state == UNAVAILABLE:
                raise HTTPException(503, "Event receipt unavailable")
            if state == DUPLICATE and self.delivery is not None:
                saved = receipts()
                _require(len(saved) == 1 and saved[0]["received_at"] == admitted)
            else:
                _require(state == CLAIMED)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(503, "SLA Rescue admission unavailable") from None

    def measurement_binding(self, client, vendors):
        """Freeze the native provider scope before run approval, never a proposed status.

        SDK actions retain their own receipt contract. An installation without
        verified provider identifiers cannot earn measurement credit (A9).
        """
        if vendors.get("support.ticket.update") != "freshservice":
            return None
        from app.services.approved_measurement_source import (
            FRESHSERVICE_STATUS_WRITE, freshservice_account, freshservice_provider_id,
        )

        connector = str(self.scope.connector_id)
        rows = (client.table("connectors").select("updated_at,config").eq("org_id", self.org)
                .eq("id", connector).eq("environment", self.scope.environment)
                .eq("vendor", "freshservice").in_("status", sorted(ACTIVE_CONNECTOR_STATUSES))
                .is_("deleted_at", "null").limit(2).execute().data or [])
        _require(len(rows) == 1)
        config = rows[0].get("config") or {}
        account = freshservice_account(config.get("freshservice_subdomain"))
        workspace = config.get("freshservice_workspace_id")
        customer = config.get("freshservice_client_id")
        revision = rows[0].get("updated_at")
        if not (account and revision and freshservice_provider_id(workspace) and freshservice_provider_id(customer)):
            return None
        return {
            "action": FRESHSERVICE_STATUS_WRITE, "connectorRevision": revision,
            "providerWorkspaceId": workspace, "providerClientId": customer, "account": account,
            "scope": {"org_id": self.org, "environment_name": self.scope.environment,
                      "environment_id": str(self.scope.environment_id)},
            "arguments": {"connector_id": connector, "ticket_id": self.event.ticket_id},
        }

    def bind(self, client, org, workflow_id, environment, active, vendors):
        """Recheck before reservation and again on the actual approved snapshot."""
        from app.marketplace.pack_prewiring import definition_with_sequential_graph
        from app.outcome_packs.registry import get_pack
        from app.marketplace.schemas import PlayAssetConfig
        from app.marketplace.service import _resolve_workflow_steps, marketplace_entity_id
        from app.plays.catalog import get_platform_play

        scope = self.scope
        _require(org == self.org and environment == scope.environment and workflow_id == self.event.workflow_id
                 and str(active["id"]) == str(scope.version_id))
        self.role(client)
        rows = (client.table("workflow_defs").select("status,webhook_config,config").eq("org_id", org)
                .eq("id", workflow_id).eq("status", "active").limit(2).execute().data or [])
        _require(len(rows) == 1 and _digest(rows[0]["webhook_config"]) == self.config_digest)
        play = get_platform_play(PLAY)
        installations = (client.table("play_installations").select("play_version,goal_id")
                         .eq("id", str(scope.installation_id)).eq("org_id", org).eq("play_key", PLAY)
                         .eq("environment_name", environment).eq("status", "active")
                         .eq("operating_mode", "ACT WITH APPROVAL").limit(2).execute().data or [])
        _require(play and len(installations) == 1 and installations[0]["play_version"] == play.version
                 and installations[0].get("goal_id") in (None, str(scope.objective_id)))
        connectors = (client.table("connectors").select("vendor").eq("org_id", org)
                      .eq("id", str(scope.connector_id)).eq("environment", environment)
                      .in_("status", sorted(ACTIVE_CONNECTOR_STATUSES))  # a sync renames "active"
                      .is_("deleted_at", "null").limit(2).execute().data or [])
        _require(len(connectors) == 1 and connectors[0].get("vendor") and all(
            vendors.get("support.ticket." + op) == connectors[0]["vendor"]
            for op in ("read", "activities", "update")))
        pack = get_pack("msp-service-desk")
        recipes = [p for p in pack.raw_config["plays"] if p["key"] == PLAY]
        _require(len(recipes) == 1)
        recipe = PlayAssetConfig.model_validate(deepcopy(recipes[0]))
        # Match Marketplace's deterministic companion, never a name or a
        # caller-selected agent. A reused agent without this lineage is ineligible.
        asset = (rows[0].get("config") or {}).get("marketplaceAssetId")
        _require(asset and marketplace_entity_id(org, asset, "play:" + PLAY) == workflow_id)
        seed = "agent:msp-service-coordinator"
        agent_id = marketplace_entity_id(org, asset, seed)
        for table in ("agents", "operators"):
            fields = "config,allowed_environments" if table == "operators" else "config"
            agents = (client.table(table).select(fields).eq("id", agent_id).eq("org_id", org)
                      .eq("status", "active").limit(2).execute().data or [])
            _require(len(agents) == 1 and (agents[0].get("config") or {}).get("marketplaceAssetId") == asset)
            if table == "operators":
                allowed = agents[0].get("allowed_environments")
                _require(isinstance(allowed, list) and environment in allowed)
        steps = _resolve_workflow_steps(recipe.workflow_steps, agent_ids={seed: agent_id}, connector_ids={})
        if (rows[0]["config"] or {}).get("marketplacePlayKey") == PLAY:
            for step in steps:
                if step["type"] == "agent":
                    step.setdefault("metadata", {}).setdefault("briefing_from_steps", True)
        expected = definition_with_sequential_graph(steps)
        _require(_digest(active["definition"]) == _digest(expected))
        # Bind before the resolver projects the first read onto the graph.
        definition = deepcopy(active["definition"])
        config = definition["steps"][0]["config"]
        _require(config.get("require_ticket_identity") is True and
                 config["param_sources"].get("ticket_id") == "$TICKET_ID")
        config["param_sources"]["ticket_id"] = self.event.ticket_id
        config["connector_id"] = str(scope.connector_id)
        return definition


def _ticket_play(run):
    params = run.get("parameters")
    if run.get("trigger_type") == "webhook" and isinstance(params, dict):
        play = params.get("play")
        if isinstance(play, dict) and play.get("key") == PLAY:
            return play
    return None


def visible_approval_runs(client, org_id, environment, runs):
    """Use the same workspace and durable Play link for reads and decisions."""
    from app.services.objective_execution_scope import active_environment_id

    tickets = [(r, play) for r in runs if (play := _ticket_play(r)) is not None]
    if not tickets:
        return runs
    active = active_environment_id(client, org_id, environment)
    ids = sorted({str(p["run_id"]) for _, p in tickets if p.get("run_id")})
    links = {}
    # Page the IDs, not the queue. Never expose an unverified row on a short read.
    for i in range(0, len(ids), 64):
        rows = (client.table("play_runs").select("id,metadata,workflow_run_ids,created_by,installation_id")
                .eq("org_id", org_id).eq("play_key", PLAY).eq("trigger_type", "webhook")
                .in_("id", ids[i:i + 64]).execute().data or [])
        links.update({row["id"]: row for row in rows})
    visible = set()
    for run, play in tickets:
        link = links.get(play.get("run_id"))
        if (active and run.get("environment_id") == run["parameters"].get("_core_objective_environment") == active
                and link and play.get("installation_id") and link.get("installation_id") == play["installation_id"]
                and run.get("triggered_by") and link.get("created_by") == run["triggered_by"]
                and link.get("workflow_run_ids") == [run["id"]]
                and (link.get("metadata") or {}).get("ticket_workflow_run_id", run["id"]) == run["id"]):
            visible.add(run["id"])
    return [r for r in runs if _ticket_play(r) is None or r["id"] in visible]


def require_ticket_link(client, run):
    """An unlinked workflow cannot collect approvals during recovery."""
    if _ticket_play(run) is not None:
        _require(visible_approval_runs(client, run["org_id"], run["environment"], [run]))


async def start_rescue(client, settings, workflow, scope, event_id, payload, reviewer, *, delivery=None):
    from app.routers.goals import ObjectiveExecuteRequest, _execute_objective

    if settings.disable_execute or settings.disable_connectors:
        raise HTTPException(403, "SLA Rescue execution is disabled")
    try:
        event = ThresholdEvent.model_validate(payload)
    except ValidationError:
        raise HTTPException(400, "Expected a signed SLA threshold event") from None
    if event.event_id != event_id or event.workflow_id != str(workflow["id"]):
        raise HTTPException(400, "Signed event identity mismatch")
    config = workflow["webhook_config"]
    actor = config.get("configured_by")
    if not actor or not config.get("secret_encrypted"):
        raise HTTPException(403, "SLA Rescue trigger administrator required")
    org = str(workflow["org_id"])
    trigger = TicketTrigger(scope, event, actor, org, _digest(config), delivery)
    # Keep the canonical single execution slot per actor/revision/step.
    # Reusing the event ID with different content cannot alias that slot.
    key = "sla:" + _digest([scope.model_dump(mode="json"), event.model_dump()])
    result = await _execute_objective(
        str(scope.objective_id), ({"user_id": actor}, org, trigger.role(client)), scope.environment,
        settings, key, reviewer, ObjectiveExecuteRequest(revisionId=str(scope.revision_id)),
        ticket_trigger=trigger,
    )
    steps = [s for s in result["steps"] if s.get("playKey") == PLAY]
    _require(len(steps) == 1 and steps[0].get("state") in {"started", "existing_execution"})
    rows = (client.table("play_runs").select("workflow_run_ids,metadata").eq("org_id", org)
            .eq("id", steps[0]["playRunId"]).eq("created_by", actor).limit(2).execute().data or [])
    if len(rows) == 1 and rows[0].get("workflow_run_ids") == []:
        # An unlinked redelivery may have a reservation already. A linked
        # duplicate is read-only and never requires a working billing writer.
        trigger.require_metering(client)
    _require(len(rows) == 1 and len(rows[0].get("workflow_run_ids") or []) == 1)
    linked = str(rows[0]["workflow_run_ids"][0])
    _require((rows[0].get("metadata") or {}).get("ticket_workflow_run_id", linked) == linked)
    return linked, steps[0]["state"] == "existing_execution"


def _resume(client, row):
    """Relay worker thread. Re-enter only the approval-bound Objective path."""
    from app.config import get_settings
    from app.routers.webhooks.workflow_triggers import _get_workflow_webhook_config
    from app.services.pending_goal_recommendation import process_reviewer

    try:
        settings = get_settings()
        payload = row["payload"]
        event = ThresholdEvent.model_validate(payload["event"])
        _require(row["event_type"] == ADMISSION and row["schema_version"] == 1
                 and row["aggregate_type"] == "workflow" and row["aggregate_id"] == event.workflow_id
                 and row["idempotency_key"] == _digest([row["org_id"], event.workflow_id, event.event_id]))
        workflow, config = _get_workflow_webhook_config(event.workflow_id, settings)
        _require(str(workflow["org_id"]) == row["org_id"] and config.sla_rescue is not None
                 and config.configured_by == payload["actor"]
                 and _digest(workflow["webhook_config"]) == payload["config_digest"])
        asyncio.run(start_rescue(client, settings, workflow, config.sla_rescue, event.event_id,
                                 payload["event"], process_reviewer(), delivery=row))
    except TicketMeteringHold as exc:
        raise RuntimeError(exc.detail) from None
    except Exception:
        # The relay persists last_error. Keep payloads and framework details out.
        raise RuntimeError("SLA Rescue admission not confirmed") from None


def register_ticket_admission_handler():
    from app.services.domain_events import handlers_for, register_domain_event_handler

    if not any(reg.name == CONSUMER for reg in handlers_for(ADMISSION)):
        register_domain_event_handler(ADMISSION, CONSUMER, _resume)
