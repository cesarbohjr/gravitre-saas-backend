"""Only allowlisted checkpoints for signed-in synthetic Goal diagnostics."""
KNOWN=frozenset(("conflicting_active_objective","continuation_not_ready","metric_not_uniquely_resolved",
    "period_not_resolved","metric_source_not_readable","evidence_read_not_before_write","no_play_in_act_mode",
    "play_inputs_required","play_not_startable","continuation_workspace_changed",
    "continuation_member_not_eligible","continuation_member_or_workspace_unavailable"))
PERIODS=frozenset(("week","month","quarter","year"))
PENDING_STATES=frozenset(("pending","pending_approval","awaiting_approval","running","failed","completed"))

def checkpoint(status, doc, *, period, metric, progress=None, pending=None):
    doc=doc if isinstance(doc,dict) else {}
    plan=doc.get("plan")
    contract=doc.get("contract")
    requested=contract.get("target") if isinstance(contract,dict) else None
    actual_period=requested.get("period") if isinstance(requested,dict) else None
    detail=doc.get("detail")
    code=detail.get("code") if isinstance(detail,dict) else None
    reasons=detail.get("reasons") if isinstance(detail,dict) else None
    safe_progress=progress if isinstance(progress,dict) else {}
    present=bool(safe_progress.get("revisionId"))
    reported_state=pending.get("status") if isinstance(pending,dict) else None
    chosen=contract.get("metricKey") if isinstance(contract,dict) else None
    more=(doc.get("continuation") or {}).get("state") if isinstance(doc.get("continuation"),dict) else None
    return dict(http_status=status if type(status) is int and 100<=status<=599 else None,
        refusal=code if isinstance(code,str) and code in KNOWN else None,
        reasons=sorted({r for r in reasons if isinstance(r,str) and r in KNOWN}) if isinstance(reasons,list) else [],
        goal_saved=bool(doc.get("objectiveId")) and type(status) is int and 200<=status<300,
        target_period_matches=period in PERIODS and actual_period==period,
        metric_matches=isinstance(metric,str) and bool(metric) and chosen==metric,
        plan_present=isinstance(plan,dict) and bool(plan),
        continuation_state=more if isinstance(more,str) and more in ("consent_recorded","continuing") else None,
        revision_present=present,
        pending_status=reported_state if isinstance(reported_state,str) and reported_state in PENDING_STATES else None)
