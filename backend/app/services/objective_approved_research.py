"""Collect read-only Goal evidence after Core claims an approved run."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.services.objective_qualification_scope import planning_read_context


def observe_approved_goal_research(client: Any, settings: Any, org_id: str, environment_name: str,
                                  run_id: str, reviewer_id: str, market_reader: Any) -> dict | None:
    """Use the shared planner/research adapter with a current, independent approval.

    The original approved revision stays frozen. The observations are advisory
    evidence for the run that requested approval and grant no write authority.
    Governed CRM research does not depend on availability of a public reader.
    """
    if environment_name != "staging":
        return None
    from app.auth.org_role_permissions import has_capability
    from app.services.objective_capability_composer import load_objective, plan_objective
    from app.services.objective_continuation import read_continuation_consent
    from app.services.objective_execution_scope import objective_environment_id
    from app.services.objective_public_research import observe_market_context
    from app.services.objective_research_evidence import qualification_enabled, strategic_candidates
    from app.services.objective_review_eligibility import reviewer_ineligibility
    from app.workflows.audit import write_audit_event

    if market_reader is None and not qualification_enabled(
        settings, org_id, getattr(settings, "objective_source_research_environment_id", None), environment_name,
    ):
        return None

    def approved_run():
        rows = (client.table("workflow_runs").select("id,org_id,environment_id,triggered_by,parameters,approver_roles")
                .eq("org_id", org_id).eq("id", run_id).eq("environment", environment_name)
                .eq("status", "running").eq("approval_status", "approved").eq("run_type", "execute")
                .limit(2).execute().data or [])
        if len(rows) != 1 or reviewer_ineligibility(
            client, org_id, rows[0], reviewer_id, has_capability=has_capability,
        ) is not None:
            return None
        review = (client.table("run_approvals").select("approver_id").eq("org_id", org_id).eq("run_id", run_id)
                  .eq("approver_id", reviewer_id).eq("status", "approved").limit(2).execute().data or [])
        return rows[0] if len(review) == 1 else None

    run = deepcopy(approved_run())
    if not run:
        return None
    requester = run.get("triggered_by")
    context = planning_read_context(client, org_id, environment_name, settings, requester)
    env_id = run.get("environment_id")
    parameters = run.get("parameters") or {}
    qualified_source = qualification_enabled(settings, org_id, env_id, environment_name)
    advisory = bool(market_reader is not None and context and env_id == context.planning_environment_id)
    if (not (qualified_source or advisory) or not env_id
            or parameters.get("_core_objective_environment") != env_id):
        return None
    binding = parameters.get("play") or {}
    objective_id, play_run_id, play_key = (binding.get(k) for k in ("objective_id", "run_id", "key"))
    if not all(isinstance(value, str) and value for value in (objective_id, play_run_id, play_key)):
        return None
    goal = load_objective(client, org_id, objective_id) or {}
    revision = (goal.get("plan") or {}).get("id")
    consent = deepcopy(read_continuation_consent(goal, environment_id=env_id))
    if (not revision or not consent or consent.get("actorId") != requester
            or objective_environment_id(client, org_id, environment_name, goal) != env_id):
        return None
    contract = deepcopy(goal["success_metrics"]["contract"])
    marker = {"objective_id": objective_id,
              "objective_execution": {"version": 1, "environment_id": env_id, "revision": revision}}

    def linked_run():
        linked = (client.table("play_runs").select("workflow_run_ids,metadata").eq("org_id", org_id)
                  .eq("id", play_run_id).eq("play_key", play_key).eq("created_by", requester)
                  .contains("metadata", marker).limit(2).execute().data or [])
        return (len(linked) == 1 and run_id in (linked[0].get("workflow_run_ids") or [])
                and (linked[0].get("metadata") or {}).get("execution_authority") == "canonical_workflow_runtime")

    def still_authorized():
        latest = load_objective(client, org_id, objective_id) or {}
        return (approved_run() == run and linked_run()
                and objective_environment_id(client, org_id, environment_name, latest) == env_id
                and (latest.get("plan") or {}).get("id") == revision
                and read_continuation_consent(latest, environment_id=env_id) == consent
                and (latest.get("success_metrics") or {}).get("contract") == contract)

    if not still_authorized():
        return None

    target = contract.get("target") or {}
    target_research = None
    if (qualified_source and contract.get("metricKey") == "won_revenue"
            and target.get("value") is None and target.get("requested") is None and not target.get("relative")):
        from app.services.objective_governed_research import research_objective
        # Research the saved contract, not one re-inferred from its statement.
        # The canonical adapter rechecks this run fence around every provider read.
        target_research = research_objective(
            client, org_id, contract, environment_name, settings, requester,
            now=datetime.now(timezone.utc), authorization_check=still_authorized,
        )
        if target_research is not None and target_research.get("status") == "proposal":
            target_research["candidateStrategies"] = strategic_candidates(
                target_research, {"steps": (goal.get("plan") or {}).get("proposed_steps") or []},
            )
    if not still_authorized():
        return None

    brief = {}
    market = {"status": "not_run", "reason": "public_reader_unavailable", "sourceOfRecord": False}
    if advisory:
        # The advice must not point to a Play this objective has set aside.
        set_aside = ((goal.get("plan") or {}).get("estimated_impact") or {}).get("setAside")
        brief = plan_objective(
            client, org_id, contract["statement"], metric_key=contract["metricKey"],
            target=target.get("requested") if target.get("relative") else target.get("value"),
            period=target.get("period"), target_window=target.get("window"), constraints=contract.get("constraints"),
            environment_name=environment_name, settings=settings, planning_context=context,
            **({"set_aside": set_aside} if set_aside else {}),
        )
        if not still_authorized():
            return None
        market = observe_market_context(contract, market_reader)
    elif target_research is None:
        return None
    if not still_authorized():
        return None
    evidence = {
        "objectiveId": objective_id, "revisionId": revision, "environmentId": env_id,
        "sourceGrounding": (brief.get("plan") or {}).get("sourceGrounding"),
        "targetProposal": brief.get("targetProposal"),
        "findingRecommendations": brief.get("findingRecommendations") or [],
        "recommendationEvidence": brief.get("recommendationEvidence"),
        "marketResearch": market,
        **({"targetResearch": target_research} if target_research is not None else {}),
    }
    # Core's atomic run claim is the sole caller, so replays of the approval
    # route never collect research again. The deterministic delivery also
    # requires acknowledgement of both canonical and compatibility audit rows.
    delivery_id = str(uuid5(NAMESPACE_URL, f"gravitre:objective-approved-research:v1:{org_id}:{run_id}"))
    if not write_audit_event(client, org_id, reviewer_id, "objective.approved_research", "workflow_run", run_id,
                             evidence, delivery_id=delivery_id):
        return None
    return evidence
