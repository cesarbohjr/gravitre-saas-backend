"""Replay-safe learning delivery from the authoritative Play outcome ledger.

The three existing append-only ledgers are the delivery receipts. A worker can
restart between any two inserts; replay acknowledges an identical prior row,
repairs only missing channels, and never repeats a provider action.
"""
from __future__ import annotations

from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.core.durable_insert import insert_once
from app.core.safe_dict import safe_normalize_stored_dict
from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT

SOURCE = "source_of_record_verified_play_result"
EVENT_TABLE = "intelligence_outcome_events"
SIGNAL_TABLE = "intelligence_learning_signals"
STRATEGY_TABLE = "strategy_performance_records"


def _event(client: Any, org_id: str, result_id: str) -> dict[str, Any] | None:
    rows = (client.table(EVENT_TABLE).select("*").eq("org_id", org_id)
            .eq("id", result_id).eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT)
            .limit(2).execute().data or [])
    if (len(rows) != 1 or str(rows[0].get("org_id")) != org_id
            or str(rows[0].get("id")) != result_id
            or rows[0].get("outcome_event") != PLAY_BUSINESS_RESULT_EVENT):
        return None
    return rows[0]


def _deliver(client: Any, table: str, row: dict[str, Any], identity: tuple[str, ...]) -> bool:
    """Recognize legacy random-ID deliveries as well as new stable-ID receipts.

    A conflicting legacy row cannot be overwritten or supplemented with an
    apparently independent signal. All channels retain the original event time.
    """
    meta = row["metadata"]
    existing = (client.table(table).select("*").eq("org_id", row["org_id"])
                .eq("metadata->>learning_source", SOURCE)
                .eq("metadata->>verified_result_id", meta["verified_result_id"])
                .limit(2).execute().data or [])
    if existing:
        return (len(existing) == 1 and str(existing[0].get("org_id")) == row["org_id"]
                and all(existing[0].get(k) == row.get(k) for k in identity))
    acknowledged, _ = insert_once(client, table, row, identity=("org_id", *identity))
    return acknowledged


def credited_recommendation_id(verified: dict[str, Any], actioned: dict[str, Any], org_id: str) -> str | None:
    """Credit only original, counted, verified positive recommendation identity."""
    from app.services.execution_outcome import RECOMMENDATION_BASIS, POLICY_DEFAULT_BASIS
    meta = safe_normalize_stored_dict(verified, key="metadata")
    owner = safe_normalize_stored_dict(actioned, key="metadata")
    value = verified.get("recommendation_id")
    if (isinstance(value, str) and 0 < len(value) <= 120 and value == value.strip()
            and actioned.get("recommendation_id") == value
            and verified.get("org_id") == actioned.get("org_id") == org_id
            and meta.get("counted_in_total") is True and meta.get("verification_state") == "VERIFIED SUCCESS"
            and meta.get(RECOMMENDATION_BASIS) == owner.get(RECOMMENDATION_BASIS)
            and meta.get(RECOMMENDATION_BASIS) in (None, POLICY_DEFAULT_BASIS)):
        return value
    return None


def _bound_learning_run(client: Any, org_id: str, run_id: str,
                        workspace: Any, environment: str) -> dict[str, Any] | None:
    """Prove the ACTIONED workspace against the persisted, server-bound run.

    An environment name can be reused; the exact run workspace ID and its
    server-only Objective marker must agree. Never use an outcome row alone
    to authorize planner evidence. Transport errors propagate so replay can
    retry instead of recording an irreversible unscoped delivery.
    """
    if not isinstance(workspace, str) or not workspace or not run_id:
        return None
    rows = (client.table("workflow_runs")
            .select("id,org_id,environment,environment_id,parameters,triggered_by,approval_status,required_approvals,run_type")
            .eq("org_id", org_id).eq("id", run_id).limit(2).execute().data or [])
    if len(rows) != 1:
        return None
    run = rows[0]
    params = run.get("parameters")
    if (str(run.get("id")) != run_id or str(run.get("org_id")) != org_id
            or run.get("environment_id") != workspace
            or run.get("environment") != environment
            or not isinstance(params, dict)
            or params.get("_core_objective_environment") != workspace):
        return None
    return run


def _bound_learning_workspace(client: Any, org_id: str, run_id: str,
                              workspace: Any, environment: str) -> str | None:
    """Preserve the existing workspace-only interface and exact scope guard.

    The learning delivery path uses the same validated run to join its
    historical claim. Existing callers still receive only the bound ID.
    """
    run = _bound_learning_run(client, org_id, run_id, workspace, environment)
    return run.get("environment_id") if run else None


def _receipt_plan_revision(client: Any, org_id: str, run: dict[str, Any],
                           receipt: dict[str, Any], objective: Any, play_key: Any) -> str | None:
    """Prove the original *execution* revision, not a model recommendation.

    Reuse the canonical historical claim and approval join used by Objective
    performance. Never read the current plan, trust caller play parameters
    alone, infer model attestation, or assign a revision to legacy unclaimed
    receipts. A failed transport read remains retryable.
    """
    from app.services.objective_performance_intelligence import (
        _indexed, _lineage, _approvals, _approved, _time,
    )
    from app.services.objective_outcome_receipts import committed_run_receipt

    bound = safe_normalize_stored_dict(run.get("parameters"), key="play")
    claim_id = bound.get("run_id")
    if (bound.get("execution_authority") != "canonical_workflow_runtime"
            or not isinstance(claim_id, str) or bound.get("objective_id") != objective
            or bound.get("key") != play_key or run.get("org_id") != org_id
            or run.get("run_type") != "execute"):
        return None
    claim = _indexed(client, "play_runs", org_id, {claim_id}).get(claim_id, {})
    marker = safe_normalize_stored_dict(safe_normalize_stored_dict(claim, key="metadata"), key="objective_execution")
    revision = marker.get("revision")
    if not isinstance(revision, str):
        return None
    plan = _indexed(client, "goal_plans", org_id, {revision}).get(revision, {})
    source = receipt.get("source") or {}
    proof = _lineage(run, claim, plan, run.get("environment_id"), source.get("environment"))
    if proof != (objective, revision, play_key):
        return None
    action = receipt.get("action")
    if not isinstance(action, str) or not action:
        return None
    committed = committed_run_receipt(client, org_id, run["id"], action)
    if not committed or any(receipt.get(k) != committed.get(k) for k in (
            "receiptId", "runId", "action", "dispatchGeneration", "committedAt", "source")):
        return None
    if not _approved(run, _approvals(client, org_id, {run["id"]})[run["id"]], _time(committed.get("committedAt"))):
        return None
    return revision


def _preserve_legacy_revision(client: Any, org_id: str, metadata: dict[str, Any]) -> dict[str, Any]:
    """An already-delivered legacy event pins its original immutable payload.

    New genuine decisions receive proven revision provenance. Before completing
    an interrupted legacy delivery, retain its explicit null revision rather
    than backfill an append-only row or grant new provenance to an old vote.
    Conflicting non-null or other metadata still fail the ordinary delivery
    identity checks.
    """
    if not metadata.get("plan_revision_id"):
        return metadata
    previous = (client.table(EVENT_TABLE).select("metadata").eq("org_id", org_id)
                .eq("metadata->>learning_source", SOURCE)
                .eq("metadata->>verified_result_id", metadata["verified_result_id"])
                .limit(2).execute().data or [])
    legacy = {**metadata, "plan_revision_id": None}
    return legacy if len(previous) == 1 and previous[0].get("metadata") == legacy else metadata


def deliver_verified_play_learning(client: Any, org_id: str, result_id: str) -> str:
    """Return complete, pending or ineligible, derived only from stored decisions.

    Do not use a caller's claimed polarity, parameters or receipt. A counted
    source-verified success or a decisive source-verified failure is eligible.
    Assisted successes, inconclusive results and foreign receipts never teach
    strategy selection. Generic org profile deltas are intentionally excluded:
    they are not receipt-idempotent or workspace-scoped.
    """
    from app.outcome_packs.registry import learning_signals
    from app.plays.impact import counts_in_total
    from app.services.learning_signal_aggregator import OUTCOME_EVENT_SIGNAL_MAP, SIGNAL_WEIGHTS
    from app.services.learning_strategy_keys import objective_segment_key, play_strategy_key
    from app.services.objective_outcome_receipts import source_verified_action_receipt

    if not org_id or not result_id:
        return "ineligible"
    verified = _event(client, org_id, result_id)
    if verified is None:
        return "pending"
    meta = safe_normalize_stored_dict(verified, key="metadata")
    state = meta.get("verification_state")
    if (meta.get("source_of_record_verified") is not True
            or state not in {"VERIFIED SUCCESS", "VERIFIED FAILURE"}
            or (state == "VERIFIED SUCCESS" and not counts_in_total(meta))):
        return "ineligible"
    owner_id = str(meta.get("verified_from_actioned_outcome_id") or "")
    if not owner_id:
        return "ineligible"
    actioned = _event(client, org_id, owner_id)
    if actioned is None:
        return "pending"
    owner = safe_normalize_stored_dict(actioned, key="metadata")
    receipt = source_verified_action_receipt(verified, actioned)
    metric = str(meta.get("metric_key") or "")
    if metric in {"cash_collected", "invoices_collected"}:
        # Legacy zero-balance decisions have no qualified payment attribution.
        return "ineligible"
    if metric == "won_revenue" and state == "VERIFIED SUCCESS" and owner.get("governed_receipt"):
        from app.outcome_packs.monetary import governed_won_revenue_valid
        if not receipt or not governed_won_revenue_valid(
            amount=verified.get("after_value"), baseline=verified.get("before_value"), currency=meta.get("currency"),
            business_date=meta.get("business_effective_date"), actioned_at=actioned.get("created_at"),
            measured_at=verified.get("measured_at"), authority_action=receipt.get("action"),
        ):
            return "ineligible"
    event = (learning_signals().get(metric) or {}).get(
        "improved_event" if state == "VERIFIED SUCCESS" else "declined_event")
    mapped = OUTCOME_EVENT_SIGNAL_MAP.get(event)
    if not event:
        return "ineligible"
    bound_run = (_bound_learning_run(
        client, org_id, str(verified.get("workflow_run_id") or ""),
        owner.get("objective_environment_id"), receipt["source"]["environment"])
        if receipt else None)
    workspace = bound_run.get("environment_id") if bound_run else None
    strategy = play_strategy_key(meta.get("play_key")) if workspace else None
    from app.services.execution_outcome import RECOMMENDATION_BASIS, POLICY_DEFAULT_BASIS
    recommendation = verified.get("recommendation_id")
    original = actioned.get("recommendation_id")
    basis = meta.get(RECOMMENDATION_BASIS)
    original_basis = owner.get(RECOMMENDATION_BASIS)
    credited = (recommendation if isinstance(recommendation, str) and 0 < len(recommendation) <= 120
                and recommendation == recommendation.strip() and recommendation == original
                and basis == original_basis and basis in (None, POLICY_DEFAULT_BASIS) else None)
    # A policy-default result may teach only the exact recommendation it carried
    # through independent verification. Missing or conflicting lineage is not credit.
    if (basis is not None or original_basis is not None) and (basis != POLICY_DEFAULT_BASIS or not credited):
        strategy = None

    lineage = receipt.get("lineage") if receipt and isinstance(receipt.get("lineage"), dict) else {}
    # The receipt's optional recommendation lineage is not the canonical Play
    # claim. Recover execution provenance from the actual claimed revision.
    reported_revision = lineage.get("planRevisionId")
    revision = (_receipt_plan_revision(client, org_id, bound_run, receipt,
                                     meta.get("objective_id"), meta.get("play_key"))
                if strategy and bound_run else None)
    # Never override conflicting persisted receipt lineage.
    if reported_revision and revision and revision != reported_revision:
        return "pending"
    segment = objective_segment_key(metric)
    timestamp = verified.get("measured_at") or verified.get("created_at")
    if not timestamp:
        return "ineligible"
    metadata = {
        "metric_key": metric, "play_key": meta.get("play_key"), "strategy_key": strategy,
        "objective_id": meta.get("objective_id"),
        "governed_receipt_id": receipt.get("receiptId") if strategy else None,
        "measurement_environment": receipt["source"]["environment"] if strategy else None,
        "measurement_environment_id": workspace if strategy else None,
        "plan_revision_id": (revision or reported_revision) if strategy else None,
        "decision_id": lineage.get("decisionId") if strategy else None,
        "verified_result_id": result_id, "learning_source": SOURCE,
        **({"verified_recommendation_id": credited_recommendation_id(verified, actioned, org_id)} if strategy and credited_recommendation_id(verified, actioned, org_id) else {}),
        **({RECOMMENDATION_BASIS: basis} if strategy and basis == POLICY_DEFAULT_BASIS else {}),
    }

    if revision and not reported_revision:
        metadata = _preserve_legacy_revision(client, org_id, metadata)

    def key(channel: str) -> str:
        return str(uuid5(NAMESPACE_URL, f"gravitre:verified-play-learning:v1:{org_id}:{result_id}:{channel}"))

    row = {"id": key("event"), "org_id": org_id, "outcome_event": event,
           "entity_type": verified.get("entity_type"), "entity_id": verified.get("entity_id"),
           "workflow_id": verified.get("workflow_id"), "workflow_run_id": verified.get("workflow_run_id"),
           "agent_id": verified.get("agent_id"), "before_value": verified.get("before_value"),
           "after_value": verified.get("after_value"), "measured_at": timestamp,
           "measurement_status": "recorded", "department": segment,
           "metadata": metadata, "created_at": timestamp}
    if not _deliver(client, EVENT_TABLE, row, ("outcome_event", "workflow_run_id", "department", "metadata")):
        return "pending"
    if not strategy or not mapped:
        return "complete"  # informational event only, never a learned preference
    signal_type, polarity = mapped
    signal_meta = {"outcome_event": event, **metadata}
    signal = {"id": key("signal"), "org_id": org_id, "signal_type": signal_type,
              "polarity": polarity, "weight": SIGNAL_WEIGHTS.get(signal_type, 0.5),
              "department": segment, "strategy_key": strategy, "entity_type": verified.get("entity_type"),
              "entity_id": str(verified.get("entity_id") or ""), "metadata": signal_meta, "created_at": timestamp}
    if not _deliver(client, SIGNAL_TABLE, signal, ("signal_type", "polarity", "department", "strategy_key", "metadata")):
        return "pending"
    from app.services.strategy_performance_ledger import get_strategy_performance_ledger, _PLAY_LEARNING_POLICY
    # Keep the established replay-safe row ID. The shadow qualification marker
    # is derived from the same scope gate, never from a caller payload.
    if receipt["source"]["environment"] == "staging":
        candidate = get_strategy_performance_ledger()._shadow_play_candidate(
            org_id, strategy, segment, "win" if polarity == "positive" else "loss", signal_meta)
        if candidate:
            signal_meta = {**signal_meta, "learning_candidate": {"id": candidate, "policy": _PLAY_LEARNING_POLICY, "state": "shadow"}}
    performance = {"id": key("strategy"), "org_id": org_id, "strategy_key": strategy,
                   "strategy_family": "route", "segment_key": segment,
                   "outcome_polarity": "win" if polarity == "positive" else "loss",
                   "metadata": signal_meta, "created_at": timestamp}
    return ("complete" if _deliver(client, STRATEGY_TABLE, performance,
                                   ("strategy_key", "segment_key", "outcome_polarity", "metadata")) else "pending")

