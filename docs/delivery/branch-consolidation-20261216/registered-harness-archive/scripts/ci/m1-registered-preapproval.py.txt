"""Read back auto-started S2 approval through the signed-in, disposable workspace."""
from uuid import UUID


def submission_failure(status, detail, packets):
    allowed = {"continuation_not_ready", "metric_source_not_readable", "member_confirmation_required", "no_runnable_play"}
    detail = detail if isinstance(detail, dict) else {}
    observed = [detail.get("code"), *(detail.get("reasons") or [])]
    return {
        "stage": "unattended_goal_refused",
        "goal_submission_http": status,
        "continuation_blockers": sorted({
            value if value in allowed else "other" for value in observed if isinstance(value, str)
        }),
        "native_source_calls": len(packets),
    }


def _valid_uuid(value):
    try:
        return UUID(value).int > 0 and str(UUID(value)) == value
    except (TypeError, AttributeError, ValueError):
        return False


def observe_approval(client, http, *, requester, reviewer, relationship, org, environment, created, objective_id):
    revision = created.get("revisionId")
    result = {"distinct_approver": (relationship[0] != relationship[1]
                                    and requester["Authorization"] != reviewer["Authorization"])}
    if not all(_valid_uuid(value) for value in (org, environment, objective_id, revision)):
        return result
    goal_rows = (client.table("goals").select("id,status,success_metrics").eq("org_id", org)
                 .eq("id", objective_id).limit(2).execute().data or [])
    goal = goal_rows[0] if len(goal_rows) == 1 else {}
    contract = (goal.get("success_metrics") or {}).get("contract") or {}
    result["active_workspace_goal"] = (
        goal.get("status") == "active"
        and contract.get("environmentId") == environment and contract.get("metricKey") == "won_revenue"
        and (created.get("continuation") or {}).get("state") == "continuing"
    )
    if not result["active_workspace_goal"]:
        return result

    # Select only Play runs created from this persisted Goal and its original revision.
    marker = {"objective_id": objective_id,
              "objective_execution": {"version": 1, "environment_id": environment, "revision": revision}}
    claims = (client.table("play_runs").select("id,play_key,workflow_run_ids,metadata,created_by")
              .eq("org_id", org).eq("created_by", relationship[0]).contains("metadata", marker)
              .limit(26).execute().data or [])
    candidate_ids = {}
    for claim in claims:
        if (claim.get("metadata") or {}).get("execution_authority") != "canonical_workflow_runtime":
            continue
        ids = claim.get("workflow_run_ids")
        if isinstance(ids, list) and len(ids) == 1 and _valid_uuid(ids[0]):
            candidate_ids[ids[0]] = (claim.get("id"), objective_id, claim.get("play_key"))
    result["scoped_pending_play_count"] = 0
    if not candidate_ids or len(claims) >= 26:
        return result
    pending = (client.table("workflow_runs").select("id,status,parameters")
               .eq("org_id", org).eq("environment_id", environment).eq("environment", "staging")
               .eq("run_type", "execute").eq("status", "pending_approval").in_("id", list(candidate_ids))
               .limit(len(candidate_ids) + 1).execute().data or [])
    scoped = set()
    for row in pending:
        play = (row.get("parameters") or {}).get("play") or {}
        if candidate_ids.get(row.get("id")) == (play.get("run_id"), play.get("objective_id"), play.get("key")):
            scoped.add(row["id"])
    result["scoped_pending_play_count"] = len(scoped)

    response = http.get("/api/workflows/runs", headers=reviewer)
    result["reviewer_http"] = response.status_code
    runs = (response.json().get("runs") or []) if response.is_success else []
    visible = {row["id"] for row in runs if row.get("id") in scoped and row.get("status") == "pending_approval"}
    result["first_approval_request_seen"] = bool(visible)
    result["pending_workflows"] = {run_id: candidate_ids[run_id][2] for run_id in visible}
    return result


def eligible_research_runs(pending, plan):
    # Choose from the runs this Goal actually opened. The fixture authorizes
    # only deal updates, and chooses direct, ready work before supporting work.
    matches = [(run_id, step) for step in plan.get("steps") or [] for run_id, play in pending.items()
               if play == step.get("playKey") and step.get("status") == "ready" and
               (step.get("capabilityActions") or {}).get("crm.deal.update") == "hubspot.deals.update"]
    matches.sort(key=lambda match: match[1].get("movesPrimary") is not True)
    return matches


def approve_research_run(http, *, requester, reviewer, pending, plan, source_state, submitted_at):
    """Approve one declared Play's run; leave its separate exact-write gate pending."""
    matches = eligible_research_runs(pending, plan)
    result = {"registered_play_approval_seen": bool(matches), "eligible_deal_update_runs": len(matches),
              "pending_play_keys": sorted(set(pending.values()))}
    if not matches:
        return result
    run_id, step = matches[0]
    result["selected_play_key"] = step["playKey"]
    result["selected_direct_play"] = step.get("movesPrimary") is True
    run_url = f"/api/workflows/runs/{run_id}"
    own_attempt = http.post(f"{run_url}/approve", headers=requester, json={})
    result["submitter_approval_refused"] = own_attempt.status_code == 403
    before = source_state.snapshot()
    result["zero_crm_before_approval"] = not any(
        event["at"] >= submitted_at and event.get("tenant") == "acme" and event.get("kind") in ("read", "write")
        for event in before["requests"]
    )
    if not result["submitter_approval_refused"] or not result["zero_crm_before_approval"]:
        return result
    allowed = http.post(f"{run_url}/approve", headers=reviewer, json={})
    result["run_approval_http"] = allowed.status_code
    result["separate_approver_approved"] = allowed.is_success
    result["_approved_research_evidence"] = (allowed.json().get("objectiveResearch") or {}) if allowed.is_success else {}
    details = http.get(run_url, headers=reviewer)
    data = details.json() if details.is_success else {}
    result["exact_write_gate_pending"] = (data.get("run") or data).get("status") == "awaiting_approval"
    trace = source_state.snapshot()
    scope = [event for event in trace["requests"][len(before["requests"]):] if event.get("tenant") == "acme"]
    result["approved_crm_read_count"] = sum(event.get("kind") == "read" and event.get("status") == 200 for event in scope)
    result["approved_run_triggers_crm_research"] = result["approved_crm_read_count"] > 0
    return result
