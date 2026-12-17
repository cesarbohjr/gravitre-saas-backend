"""Bind an explicit research-target decision to Core's existing write gate.

The gate decision is evidence, not a new execution grant or a mutation of the
frozen Objective revision. Only the canonical audit delivery supplies a proposal.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import logging
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.services.objective_research_confirmation import (
    ResearchConfirmationBlocked, prepare_confirmed_contract,
)
from app.services.objective_research_evidence import qualification_enabled

KEY = "objective_target_confirmation"
logger = logging.getLogger(__name__)


def _settlement_wait(reason: str) -> bool:
    # Fixed reason labels only: no tenant, target, receipt or provider identifiers.
    logger.info("objective_target_settlement_wait reason=%s", reason)
    return False


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _scope(client, settings, org, environment, run):
    from app.services.objective_capability_composer import load_objective
    from app.services.objective_continuation import read_continuation_consent
    from app.services.objective_execution_scope import objective_environment_id

    params = _obj(run.get("parameters"))
    workspace = run.get("environment_id")
    if not params.get("_core_objective_environment") or not qualification_enabled(
        settings, org, workspace, environment,
    ):
        return None
    binding = _obj(params.get("play"))
    objective, play_run, play = (binding.get(k) for k in ("objective_id", "run_id", "key"))
    if not all(isinstance(v, str) and v for v in (objective, play_run, play)):
        raise ResearchConfirmationBlocked("Objective run binding unavailable")
    goal = load_objective(client, org, objective) or {}
    revision = _obj(goal.get("plan")).get("id")
    contract = _obj(_obj(goal.get("success_metrics")).get("contract"))
    target = _obj(contract.get("target"))
    requester = run.get("triggered_by")
    consent = read_continuation_consent(goal, environment_id=workspace)
    marker = {"objective_id": objective, "objective_execution": {
        "version": 1, "environment_id": workspace, "revision": revision}}
    if (not revision or not contract or params.get("_core_objective_environment") != workspace
            or objective_environment_id(client, org, environment, goal) != workspace
            or run.get("org_id") != org or run.get("environment") != environment
            or run.get("approval_status") != "approved" or run.get("run_type") != "execute"):
        raise ResearchConfirmationBlocked("Objective run scope changed")
    # Only the targetless unattended revenue path is subject to this new gate.
    if (contract.get("metricKey") != "won_revenue" or target.get("value") is not None
            or target.get("requested") is not None or target.get("relative")):
        return None
    if not consent or consent.get("actorId") != requester:
        raise ResearchConfirmationBlocked("Objective continuation consent changed")
    links = (client.table("play_runs").select("workflow_run_ids,metadata")
             .eq("org_id", org).eq("id", play_run).eq("play_key", play)
             .eq("created_by", requester).contains("metadata", marker).limit(2).execute().data or [])
    if (len(links) != 1 or run.get("id") not in (links[0].get("workflow_run_ids") or [])
            or _obj(links[0].get("metadata")).get("execution_authority") != "canonical_workflow_runtime"):
        raise ResearchConfirmationBlocked("Objective run lineage changed")
    return deepcopy((objective, revision, workspace, requester, consent, contract))


def _saved(client, org, run_id, scope):
    objective, revision, workspace, _, _, _ = scope
    delivery = str(uuid5(NAMESPACE_URL, f"gravitre:objective-approved-research:v1:{org}:{run_id}"))
    rows = (client.table("audit_events").select("metadata,actor_id").eq("id", delivery)
            .eq("org_id", org).eq("resource_type", "workflow_run").eq("resource_id", run_id)
            .eq("action", "objective.approved_research").limit(2).execute().data or [])
    packet = _obj(rows[0].get("metadata")) if len(rows) == 1 else {}
    if (packet.get("objectiveId"), packet.get("revisionId"), packet.get("environmentId")) != (
            objective, revision, workspace):
        return {}, None
    return _obj(packet.get("targetResearch")), rows[0].get("actor_id")


def _offer(scope, packet, gate, now):
    objective, revision, workspace, _, _, contract = scope
    # The research packet contains evidence, not permission. The only values
    # displayed by Front are the exact validated proposal and its selector.
    try:
        prepare_confirmed_contract(contract, packet, packet, actor=scope[3], workspace=workspace,
                                   selection=packet.get("evidenceFingerprint"), now=now)
    except ResearchConfirmationBlocked:
        return {"status": "unavailable", "gateId": gate}
    return {"status": "proposal", "gateId": gate, "objectiveId": objective,
            "revisionId": revision, "environmentId": workspace,
            "evidenceFingerprint": packet["evidenceFingerprint"],
            "target": packet["target"], "currency": packet["currency"]}


def gate_offer(client, settings, org, environment, run_id, params, gate):
    """Called only at a canonical write gate; no provider reads while presenting it."""
    if not params.get("_core_objective_environment") or not qualification_enabled(
        settings, org, params.get("_core_objective_environment"), environment,
    ):
        return None
    from app.workflows.repository import get_run_with_steps
    run = get_run_with_steps(client, org, run_id, environment) or {}
    if run.get("status") != "running":
        raise ResearchConfirmationBlocked("Objective run no longer running")
    scope = _scope(client, settings, org, environment, run)
    if scope is None:
        return None
    packet, _ = _saved(client, org, run_id, scope)
    return _offer(scope, packet, gate, _now())


def confirm_gate(client, settings, org, environment, run, reviewer, gate, shown, selection):
    """Validate the explicit decision before Core claims resume; no writes here."""
    from app.auth.org_role_permissions import has_capability
    from app.services.objective_governed_research import research_objective
    from app.services.objective_review_eligibility import reviewer_ineligibility
    from app.workflows.repository import get_run_with_steps

    scope = _scope(client, settings, org, environment, run)
    if scope is None:
        if shown is not None or selection is not None:
            raise ResearchConfirmationBlocked("Target confirmation scope changed")
        return None
    if not isinstance(shown, dict) or shown.get("status") != "proposal":
        raise ResearchConfirmationBlocked("Verified target proposal unavailable")
    if selection != {"gateId": gate, "evidenceFingerprint": shown.get("evidenceFingerprint")}:
        raise ResearchConfirmationBlocked("Explicit research target confirmation required")
    run_id = run["id"]
    objective, revision, workspace, requester, _, contract = scope
    packet, original_reviewer = _saved(client, org, run_id, scope)
    now = _now()
    if _offer(scope, packet, gate, now) != shown:
        raise ResearchConfirmationBlocked("Target proposal changed")

    def still_authorized():
        latest = get_run_with_steps(client, org, run_id, environment)
        if (not latest or latest.get("status") != "awaiting_approval"
                or latest.get("parameters") != run.get("parameters")
                or _scope(client, settings, org, environment, latest) != scope
                or reviewer_ineligibility(client, org, latest, reviewer, has_capability=has_capability)
                or reviewer_ineligibility(client, org, latest, original_reviewer, has_capability=has_capability)):
            return False
        approvals = (client.table("run_approvals").select("approver_id")
                     .eq("org_id", org).eq("run_id", run_id).eq("approver_id", original_reviewer)
                     .eq("status", "approved").limit(2).execute().data or [])
        return len(approvals) == 1 and _saved(client, org, run_id, scope) == (packet, original_reviewer)

    if not still_authorized():
        raise ResearchConfirmationBlocked("Target reviewer or run scope changed")
    fresh = research_objective(client, org, contract, environment, settings, requester,
                               now=now, authorization_check=still_authorized)
    if not isinstance(fresh, dict) or not still_authorized():
        raise ResearchConfirmationBlocked("Target evidence recheck unavailable")
    confirmed = prepare_confirmed_contract(contract, packet, fresh, actor=reviewer, workspace=workspace,
                                            selection=selection["evidenceFingerprint"], now=now)
    return {"version": 1, "runId": run_id, "gateId": gate, "objectiveId": objective,
            "parentRevisionId": revision, "environmentId": workspace, "actorId": reviewer,
            "confirmedAt": now.isoformat(), "evidenceFingerprint": selection["evidenceFingerprint"],
            "target": confirmed["target"], "confirmedContract": confirmed,
            "executionAuthorized": False}


def record_gate_confirmation(client, settings, org, environment, reviewer, run_id, receipt):
    """Recheck after the winning resume claim, then acknowledge exact audit evidence."""
    from app.auth.org_role_permissions import has_capability
    from app.services.objective_review_eligibility import reviewer_ineligibility
    from app.workflows.repository import get_run_with_steps
    from app.workflows.audit import write_audit_event

    run = get_run_with_steps(client, org, run_id, environment) or {}
    scope = _scope(client, settings, org, environment, run)
    if (run.get("status") != "running" or not scope
            or scope[:3] != (receipt["objectiveId"], receipt["parentRevisionId"], receipt["environmentId"])
            or reviewer_ineligibility(client, org, run, reviewer, has_capability=has_capability)):
        raise ResearchConfirmationBlocked("Target confirmation authority changed after claim")
    packet, original_reviewer = _saved(client, org, run_id, scope)
    if (reviewer_ineligibility(client, org, run, original_reviewer, has_capability=has_capability)
            or prepare_confirmed_contract(scope[-1], packet, packet, actor=reviewer, workspace=scope[2],
                 selection=receipt["evidenceFingerprint"],
                 now=datetime.fromisoformat(receipt["confirmedAt"])) != receipt["confirmedContract"]):
        raise ResearchConfirmationBlocked("Target evidence changed after claim")
    approvals = (client.table("run_approvals").select("approver_id").eq("org_id", org).eq("run_id", run_id)
                 .eq("approver_id", original_reviewer).eq("status", "approved").limit(2).execute().data or [])
    if len(approvals) != 1:
        raise ResearchConfirmationBlocked("Original approval changed after claim")
    delivery = str(uuid5(NAMESPACE_URL, f"gravitre:objective-in-run-target:v1:{org}:{run_id}:{receipt['gateId']}"))
    # No free-text statement/contract in the compliance stream.
    metadata = {k: v for k, v in receipt.items() if k != "confirmedContract"}
    if not write_audit_event(client, org, reviewer, "objective.in_run_target_confirmed", "workflow_run",
                             run_id, metadata, delivery_id=delivery):
        raise ResearchConfirmationBlocked("Target confirmation audit unavailable")
    rows = (client.table("audit_events").select("metadata").eq("id", delivery).eq("org_id", org)
            .eq("actor_id", reviewer).eq("action", "objective.in_run_target_confirmed")
            .eq("resource_type", "workflow_run").eq("resource_id", run_id).limit(2).execute().data or [])
    if len(rows) != 1 or rows[0].get("metadata") != metadata:
        raise ResearchConfirmationBlocked("Target confirmation audit readback differs")


def target_settlement_required(settings, org, environment, goal):
    """Keep targetless qualified continuation revisions frozen until settlement."""
    from app.services.objective_continuation import read_continuation_consent

    metrics = _obj(goal.get("success_metrics"))
    contract = _obj(metrics.get("contract"))
    workspace, target = contract.get("environmentId"), _obj(contract.get("target"))
    return bool(qualification_enabled(settings, org, workspace, environment)
                and read_continuation_consent(goal, environment_id=workspace)
                and contract.get("metricKey") == "won_revenue" and target.get("value") is None
                and target.get("requested") is None and not target.get("relative"))


def settle_confirmed_target(client, settings, org, environment, goal, *, now):
    """Shared measurement tick: append one new measurement revision after an
    independently verified original effect. Never re-dispatch or modify its plan.
    """
    from app.plays.outcomes import list_play_business_results
    from app.outcome_packs.registry import get_recipe
    from app.services.objective_performance_intelligence import qualified_objective_decisions
    from app.workflows.repository import get_run_with_steps

    if not target_settlement_required(settings, org, environment, goal):
        return _settlement_wait("not_required")
    metrics = goal["success_metrics"]
    contract = metrics["contract"]
    revision, workspace, objective = goal["plan"]["id"], contract["environmentId"], goal["id"]
    recipe_key = contract.get("verificationRecipe")
    recipe = get_recipe(recipe_key) if isinstance(recipe_key, str) else None
    if not recipe:
        return _settlement_wait("recipe_missing")
    registered_metrics = {item.metric_key for item in recipe[1].contributions}
    if contract["metricKey"] not in registered_metrics:
        return _settlement_wait("primary_metric_missing")
    results = list_play_business_results(client, org, since=goal.get("created_at"),
                                         limit=5000, max_limit=5000, paginate=True)
    # An opportunity-created or pipeline decision can settle the original
    # effect without proving any revenue. Require the exact registered same
    # source recipe, not an unrelated supporting metric or arbitrary event.
    rows = [row for row in results if _obj(row.get("metadata")).get("objective_id") == objective
            and _obj(row.get("metadata")).get("recipe_key") == recipe_key
            and _obj(row.get("metadata")).get("metric_key") in registered_metrics]
    decisions, excluded = qualified_objective_decisions(
        client, org, environment, workspace, {objective}, rows,
        datetime.min.replace(tzinfo=timezone.utc), now)
    if any(n for reason, n in excluded.items() if reason != "assisted_success_not_counted"):
        return _settlement_wait("decision_excluded")
    candidates = [d for d in decisions if d["revisionId"] == revision and d["metricKey"] in registered_metrics
                  and d.get("recipeKey") == recipe_key
                  and str(d.get("authorityAction") or "").split(".", 1)[0] == contract.get("sourceSystem")]
    run_ids = {d["workflowRunId"] for d in candidates}
    if len(run_ids) != 1:
        return _settlement_wait("missing_or_ambiguous_run")
    run_id = next(iter(run_ids))
    run = get_run_with_steps(client, org, run_id, environment) or {}
    if run.get("status") != "completed":
        return _settlement_wait("run_not_completed")
    scope = _scope(client, settings, org, environment, run)
    if scope is None or scope[:3] != (objective, revision, workspace) or scope[-1] != contract:
        return _settlement_wait("scope_changed")
    gate_steps = [step for step in run.get("steps") or [] if step.get("status") == "completed"
                  and _obj(step.get("output_snapshot")).get("approved") is True
                  and isinstance(_obj(step.get("output_snapshot")).get(KEY), dict)]
    if len(gate_steps) != 1:
        return _settlement_wait("missing_or_ambiguous_gate")
    step = gate_steps[0]
    receipt = step["output_snapshot"][KEY]
    actor, gate = receipt.get("actorId"), receipt.get("gateId")
    if (receipt.get("runId") != run_id or receipt.get("parentRevisionId") != revision
            or receipt.get("objectiveId") != objective or receipt.get("environmentId") != workspace
            or receipt.get("executionAuthorized") is not False or gate != step.get("step_id")
            or actor == run.get("triggered_by") or not isinstance(actor, str)):
        return _settlement_wait("gate_receipt_mismatch")
    packet, _ = _saved(client, org, run_id, scope)
    stamped = datetime.fromisoformat(receipt["confirmedAt"])
    if stamped.utcoffset() is None or stamped > now:
        return _settlement_wait("confirmation_clock_invalid")
    confirmed = prepare_confirmed_contract(contract, packet, packet, actor=actor, workspace=workspace,
                                           selection=receipt.get("evidenceFingerprint"), now=stamped)
    if confirmed != receipt.get("confirmedContract") or confirmed["target"] != receipt.get("target"):
        return _settlement_wait("confirmation_contract_mismatch")
    if any(d.get("currency") != confirmed["target"]["currency"] for d in candidates
           if d["metricKey"] == contract["metricKey"] or d.get("currency") is not None):
        return _settlement_wait("currency_mismatch")
    # The existing join already qualified original action receipt, approval,
    # source and historical lineage. Supply a concrete verified result, not a
    # new invented outcome or a credit event.
    decision = min(candidates, key=lambda d: d["resultId"])
    delivery = str(uuid5(NAMESPACE_URL, f"gravitre:objective-in-run-target:v1:{org}:{run_id}:{gate}"))
    result = client.rpc("settle_objective_in_run_target", {
        "p_org": org, "p_env": workspace, "p_env_name": environment, "p_objective": objective,
        "p_expected": revision, "p_expected_metrics": metrics, "p_run": run_id,
        "p_gate_step": step["id"], "p_audit": delivery, "p_result": decision["resultId"],
    }).execute().data
    # The service-role-only transaction returns a fixed refusal category, not
    # any stored values. Preserve the same fail-closed transition and make the
    # actual database predicate observable in qualification and operations.
    if isinstance(result, dict) and result.get("status") == "deferred":
        reason = result.get("reason")
        allowed = {"environment_not_qualified", "environment_unavailable", "run_scope", "goal_cas_or_consent",
                   "contract_not_targetless", "plan_cas_or_binding", "competing_run", "play_lineage",
                   "gate_not_approved", "gate_receipt_identity", "confirmed_contract_shape",
                   "confirmed_contract_changed", "confirmed_contract_evidence", "self_confirmation",
                   "audit_receipt", "independent_result", "successor_conflict", "malformed_evidence"}
        if isinstance(reason, str) and reason in allowed:
            return _settlement_wait("sql_" + reason)
    confirmed_result = bool(isinstance(result, dict) and result.get("status") == "confirmed"
                            and result.get("objectiveId") == objective and result.get("parentRevisionId") == revision
                            and result.get("revisionId") and result["revisionId"] != revision
                            and result.get("executionAuthorized") is False)
    return confirmed_result or _settlement_wait("atomic_settlement_not_confirmed")
