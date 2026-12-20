"""Replay-safe learning delivery from the authoritative Play outcome ledger.

The three existing append-only ledgers are the delivery receipts. A worker can
restart between any two inserts; replay acknowledges an identical prior row,
repairs only missing channels, and never repeats a provider action.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.core.durable_insert import insert_once
from app.core.safe_dict import safe_normalize_stored_dict
from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT

SOURCE = "source_of_record_verified_play_result"
EVENT_TABLE = "intelligence_outcome_events"
SIGNAL_TABLE = "intelligence_learning_signals"
STRATEGY_TABLE = "strategy_performance_records"
# When a vote became available to the ranker. Recorded on the strategy vote only and
# never part of its replay identity; ``created_at`` stays the measurement time.
DELIVERED_AT = "delivered_at"
# Durable erasure marker in the outcome ledger: a removed input is never re-delivered.
ERASURE_EVENT = "play_learning_erased"
_ERASURE_MARKER_CAP = 100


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
                and all(_replay_value(existing[0].get(k)) == _replay_value(row.get(k)) for k in identity))
    acknowledged, _ = insert_once(client, table, row, identity=("org_id", *identity))
    return acknowledged


def _replay_value(value: Any) -> Any:
    """Replay identity ignores only the delivery instant, which differs on every attempt."""
    return {k: v for k, v in value.items() if k != DELIVERED_AT} if isinstance(value, dict) else value


def _instant(value: Any) -> datetime | None:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.utcoffset() is not None else None


def _erased(client: Any, org_id: str, receipt_id: Any, measured: Any) -> bool:
    """Whether this decision's learning input was erased. Incomplete evidence cannot authorize delivery or deletion.

    An organization marker covers every decision measured up to its instant; a receipt marker
    covers that receipt for good.
    """
    def markers():
        return (client.table(EVENT_TABLE).select("id,org_id,outcome_event,metadata")
                .eq("org_id", org_id).eq("outcome_event", ERASURE_EVENT))

    def valid(row: Any, scope: str) -> bool:
        return (isinstance(row, dict) and str(row.get("org_id")) == org_id
                and row.get("outcome_event") == ERASURE_EVENT
                and isinstance(row.get("metadata"), dict) and row["metadata"].get("erasure_scope") == scope)

    if isinstance(receipt_id, str) and receipt_id:
        rows = (markers().eq("metadata->>erasure_scope", "receipt")
                .eq("metadata->>governed_receipt_id", receipt_id).limit(1).execute().data or [])
        if any(valid(row, "receipt") and row["metadata"].get("governed_receipt_id") == receipt_id for row in rows):
            return True
    rows = markers().eq("metadata->>erasure_scope", "org").limit(_ERASURE_MARKER_CAP).execute().data or []
    if not rows:
        return False
    at = _instant(measured)
    # One marker per organization-wide request; a page that may be truncated proves nothing.
    if at is None or len(rows) >= _ERASURE_MARKER_CAP:
        raise ValueError("play_learning_erasure_unverified")
    for row in rows:
        through = _instant(row["metadata"].get("erased_through")) if valid(row, "org") else None
        if through is None:
            raise ValueError("play_learning_erasure_unverified")
        if at <= through:
            return True
    return False


def filter_erased_votes(org_id: str, votes: list[dict[str, Any]],
                        markers: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Apply receipt revocations and the latest organization cutoff to one complete cohort."""
    if not markers:
        return votes
    receipts = set()
    cutoff = None
    for row in markers:
        meta = row.get("metadata")
        if (str(row.get("org_id")) != org_id or row.get("outcome_event") != ERASURE_EVENT
                or not isinstance(meta, dict)):
            return None
        if meta.get("erasure_scope") == "receipt":
            receipt = meta.get("governed_receipt_id")
            if not isinstance(receipt, str) or not receipt or receipt.strip() != receipt:
                return None
            receipts.add(receipt)
        elif meta.get("erasure_scope") == "org":
            through = _instant(meta.get("erased_through"))
            if through is None:
                return None
            cutoff = max(cutoff, through) if cutoff else through
        else:
            return None
    kept = []
    for vote in votes:
        meta = vote.get("metadata")
        if not isinstance(meta, dict) or meta.get("governed_receipt_id") in receipts:
            continue
        # Strategy created_at is the original measurement, never the delivery time.
        if cutoff is not None:
            measured = _instant(vote.get("created_at"))
            if measured is None or measured <= cutoff:
                continue
        kept.append(vote)
    return kept


def erase_play_learning_inputs(client: Any, org_id: str, *, receipt_id: str | None = None,
                               now: datetime | None = None, actor_id: str | None = None,
                               reason: str | None = None,
                               _reconcile_result_id: str | None = None) -> dict[str, Any]:
    """Remove an organization's delivered Play-learning inputs, or one receipt's, and keep them removed.

    Deletes only what ``deliver_verified_play_learning`` wrote (rows carrying this module's
    ``learning_source``) from the three learning channels, always scoped by ``org_id``. Receipts,
    runs, ACTIONED rows and verified decisions are not touched. The durable marker precedes
    cleanup. Ranking excludes late commits even if a worker stops before its final check.
    Recovery may sweep a single covered result without creating another marker.
    """
    if not isinstance(org_id, str) or not org_id or org_id != org_id.strip():
        raise ValueError("org_id is required")
    if receipt_id is not None and (not isinstance(receipt_id, str) or not receipt_id or receipt_id != receipt_id.strip()):
        raise ValueError("receipt_id must be a non-empty string")
    at = _instant(now if now is not None else datetime.now(timezone.utc))
    if at is None:
        raise ValueError("now must be timezone-aware")

    def scoped(query: Any) -> Any:
        return query.eq("org_id", org_id).eq("metadata->>learning_source", SOURCE)

    def remove(selectors: list[tuple[str, str]]) -> dict[str, int]:
        removed = {}
        for table in (STRATEGY_TABLE, SIGNAL_TABLE, EVENT_TABLE):
            count = 0
            for column, value in selectors or [("", "")]:
                delete = scoped(client.table(table).delete())
                remaining = scoped(client.table(table).select("id"))
                if column:
                    delete, remaining = delete.eq(column, value), remaining.eq(column, value)
                count += len(delete.execute().data or [])
                if remaining.limit(1).execute().data:
                    raise ValueError("play_learning_erasure_unverified")
            removed[table] = count
        return removed

    if _reconcile_result_id is not None:
        # A late writer can only sweep its own stored decision, never extend
        # the cutoff or reapply an old org erasure to newly eligible votes.
        if receipt_id is not None or not isinstance(_reconcile_result_id, str) or not _reconcile_result_id.strip():
            raise ValueError("play_learning_erasure_unverified")
        decision = _event(client, org_id, _reconcile_result_id)
        if not decision:
            raise ValueError("play_learning_erasure_unverified")
        receipt = safe_normalize_stored_dict(decision, key="metadata").get("governed_receipt")
        if not _erased(client, org_id, receipt.get("receiptId") if isinstance(receipt, dict) else None,
                       decision.get("measured_at") or decision.get("created_at")):
            raise ValueError("play_learning_erasure_unverified")
        removed = remove([("metadata->>verified_result_id", _reconcile_result_id)])
        return {"org_id": org_id, "scope": "result", "removed": removed,
                "removed_total": sum(removed.values()), "marker_created": False}

    scope = "receipt" if receipt_id else "org"
    stamp = at.isoformat()
    # One marker per receipt; one per organization and instant (a later request extends the cutoff).
    marker_id = str(uuid5(NAMESPACE_URL, "gravitre:play-learning-erasure:v1:" + ":".join(
        [org_id, scope, receipt_id or stamp])))
    marker = {"id": marker_id, "org_id": org_id, "outcome_event": ERASURE_EVENT,
              "entity_type": "play_learning_input", "entity_id": receipt_id or org_id,
              "measurement_status": "recorded", "created_at": stamp,
              "metadata": {"erasure_scope": scope, "erased_through": stamp,
                           **({"governed_receipt_id": receipt_id} if receipt_id else {}),
                           **({"actor_id": actor_id} if actor_id else {}),
                           **({"reason": reason} if reason else {})}}
    held = (client.table(EVENT_TABLE).select("id,org_id,outcome_event").eq("org_id", org_id)
            .eq("id", marker_id).limit(2).execute().data or [])
    if held and (len(held) != 1 or str(held[0].get("org_id")) != org_id
                 or held[0].get("outcome_event") != ERASURE_EVENT):
        raise ValueError("play_learning_erasure_marker_unacknowledged")
    created = False
    if not held:
        acknowledged, created = insert_once(client, EVENT_TABLE, marker, identity=("outcome_event",))
        if not acknowledged:
            raise ValueError("play_learning_erasure_marker_unacknowledged")

    selectors: list[tuple[str, str]] = []
    if receipt_id:
        selectors.append(("metadata->>governed_receipt_id", receipt_id))
        # Informational deliveries carry no receipt id: reach them through the receipt's decisions.
        decisions = (client.table(EVENT_TABLE).select("id,org_id").eq("org_id", org_id)
                     .eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT)
                     .eq("metadata->governed_receipt->>receiptId", receipt_id).limit(1000).execute().data or [])
        if len(decisions) >= 1000 or any(str(row.get("org_id")) != org_id for row in decisions):
            raise ValueError("play_learning_erasure_unverified")
        selectors.extend(("metadata->>verified_result_id", str(row["id"])) for row in decisions)

    removed = remove(selectors)
    return {"org_id": org_id, "scope": scope, **({"receipt_id": receipt_id} if receipt_id else {}),
            "removed": removed, "removed_total": sum(removed.values()), "marker_created": created}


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


# Averages whose recipe has no per-record baseline: every resolved record measures a value
# but says nothing about whether it was better. A measured MTTR result teaches a win only when
# that ticket's resolution beat the bound Goal's own absolute target, frozen at measurement.
TARGET_GRADED_METRICS = frozenset({"mttr"})


def _real(value: Any) -> bool:
    """A finite number, not a bool or a numeric string."""
    from app.outcome_packs.monetary import finite_number

    return isinstance(value, (int, float)) and not isinstance(value, bool) and finite_number(value)


def _positive_duration(value: Any) -> bool:
    """Target-graded metrics are elapsed times: a reversed, zero or default-zero one is invalid."""
    return _real(value) and float(value) > 0


def _target_beaten(direction: str, value: float, target: float) -> bool:
    # Strict: a result equal to the target is not an improvement on it.
    return value < target if direction == "decrease" else value > target


def _matches_dispatch_contract(client: Any, org_id: str, actioned: dict[str, Any],
                               contract: dict[str, Any]) -> bool:
    """An edit after dispatch cannot turn a loss into a win (or vice versa)."""
    from app.services.objective_capability_composer import _acted_revision
    from app.services.objective_outcome_receipts import objective_receipt_metadata
    from app.services.objective_performance_identity import performance_contract_identity

    meta = safe_normalize_stored_dict(actioned, key="metadata")
    receipt = safe_normalize_stored_dict(meta, key="governed_receipt")
    source = safe_normalize_stored_dict(receipt, key="source")
    workspace = meta.get("objective_environment_id")
    objective = meta.get("objective_id")
    identity = performance_contract_identity(contract)
    if (not identity or not objective or not workspace or contract.get("environmentId") != workspace
            or actioned.get("org_id") != org_id or not source.get("environment") or not receipt.get("runId")
            or receipt.get("runId") != actioned.get("workflow_run_id")):
        return False
    revision = _acted_revision(client, org_id, actioned)
    if not revision:
        # Prepared v1 executions predate canonical Play claims. Only their server-sealed
        # snapshot can identify the reference. Never infer one from Play parameters.
        runs = (client.table("workflow_runs").select("definition_snapshot,parameters")
                .eq("run_type", "execute").eq("approval_status", "approved")
                .eq("org_id", org_id).eq("id", receipt["runId"]).eq("environment_id", workspace)
                .eq("environment", source["environment"]).limit(2).execute().data or [])
        if len(runs) != 1:
            return False
        params = safe_normalize_stored_dict(runs[0], key="parameters")
        play = safe_normalize_stored_dict(params, key="play")
        snapshot = safe_normalize_stored_dict(runs[0], key="definition_snapshot")
        binding = safe_normalize_stored_dict(snapshot, key="_core_objective_binding")
        scope = safe_normalize_stored_dict(binding, key="scope")
        revision = scope.get("revision_id")
        if (play.get("execution_authority") or play.get("run_id") or binding.get("version") != 1
                or not revision or play.get("plan_revision_id") != revision or play.get("objective_id") != objective
                or params.get("_core_objective_environment") != workspace or play.get("key") != meta.get("play_key")
                or binding.get("action") != receipt.get("action") or scope.get("org_id") != org_id
                or scope.get("objective_id") != objective or scope.get("environment_name") != source["environment"]):
            return False
        original = objective_receipt_metadata(client, org_id, receipt["runId"], receipt["action"],
                                              meta.get("source_record_candidates"), snapshot, params)
        if original.get("governed_receipt") != receipt:
            return False
    plans = (client.table("goal_plans").select("estimated_impact").eq("org_id", org_id)
             .eq("id", revision).eq("goal_id", objective).limit(2).execute().data or [])
    impact = safe_normalize_stored_dict(plans[0], key="estimated_impact") if len(plans) == 1 else {}
    return impact.get("environmentId") == workspace and impact.get("performanceContractId") == identity


def objective_target_grade(client: Any, org_id: str, objective_id: Any, metric: str,
                           value: Any, *, actioned: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Compare one measured value with the bound Goal's absolute target; ``None`` when unusable.

    Only a Goal on this exact metric, in the metric's own unit and direction, with a finite
    absolute target, grades. A relative or missing target never grades, so no vote is cast.
    """
    from app.outcome_packs.registry import metric_definition

    if metric not in TARGET_GRADED_METRICS or not objective_id or not _positive_duration(value):
        return None
    definition = metric_definition(metric) or {}
    direction, unit = definition.get("direction"), definition.get("unit")
    if direction not in {"increase", "decrease"}:
        return None
    try:
        rows = (client.table("goals").select("id, success_metrics").eq("org_id", org_id)
                .eq("id", str(objective_id)).limit(2).execute().data or [])
    except Exception:  # noqa: BLE001 - an unreadable Goal grades nothing
        return None
    if len(rows) != 1 or not isinstance(rows[0], dict):
        return None
    metrics = safe_normalize_stored_dict(rows[0], key="success_metrics")
    contract = safe_normalize_stored_dict(metrics, key="contract")
    target = safe_normalize_stored_dict(contract, key="target").get("value")
    if (contract.get("metricKey") != metric or safe_normalize_stored_dict(contract, key="target").get("relative")
            or contract.get("direction") not in (None, direction) or contract.get("unit") not in (None, unit)
            or not _positive_duration(target)):
        return None
    if actioned is not None:
        if safe_normalize_stored_dict(actioned, key="metadata").get("objective_id") != objective_id:
            return None
        if not _matches_dispatch_contract(client, org_id, actioned, contract):
            return None
    return {"objective_id": str(objective_id), "metric_key": metric, "direction": direction,
            "target": float(target), "value": float(value),
            "beats_target": _target_beaten(direction, float(value), float(target))}


def _stored_grade_event(meta: dict[str, Any], verified: dict[str, Any], metric: str) -> str | None:
    """The learning event a stored target grade supports, rechecked from its own numbers."""
    from app.outcome_packs.registry import learning_signals, metric_definition

    grade = meta.get("objective_target_grade")
    if not isinstance(grade, dict):
        return None
    direction = (metric_definition(metric) or {}).get("direction")
    target, value, after = grade.get("target"), grade.get("value"), verified.get("after_value")
    if (grade.get("metric_key") != metric or grade.get("direction") != direction
            or direction not in {"increase", "decrease"}
            or not meta.get("objective_id") or grade.get("objective_id") != str(meta.get("objective_id"))
            or not all(_positive_duration(v) for v in (target, value, after))
            or float(value) != float(after)
            or grade.get("beats_target") is not _target_beaten(direction, float(value), float(target))):
        return None
    # Meeting the target is a real measurement but supplies no directional evidence.
    if float(value) == float(target):
        return None
    return (learning_signals().get(metric) or {}).get(
        "improved_event" if grade["beats_target"] else "declined_event")


def deliver_verified_play_learning(client: Any, org_id: str, result_id: str, *,
                                   delivered_at: datetime | None = None) -> str:
    """Return complete, pending or ineligible, derived only from stored decisions.

    ``delivered_at`` is the trusted server instant of this delivery attempt (now when
    omitted). A vote first stored by this attempt is available to plans decided at or after
    that instant, never earlier, however long ago the result was measured.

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
    available = _instant(delivered_at if delivered_at is not None else datetime.now(timezone.utc))
    if available is None:
        raise ValueError("delivered_at must be timezone-aware")
    stored_receipt = meta.get("governed_receipt")

    def erased() -> bool:
        if not _erased(client, org_id, stored_receipt.get("receiptId") if isinstance(stored_receipt, dict) else None,
                       verified.get("measured_at") or verified.get("created_at")):
            return False
        erase_play_learning_inputs(client, org_id, _reconcile_result_id=result_id)
        return True

    if erased():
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
    if metric in TARGET_GRADED_METRICS and state == "VERIFIED SUCCESS":
        # A measured value is not itself an improvement: win only on the stored target grade.
        event = _stored_grade_event(meta, verified, metric)
        if not event:
            return "ineligible"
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

    def finish(acknowledged: bool) -> str:
        # The initial marker read and writes are separate transactions.
        # Recheck on return. After a hard stop, replay runs the same sweep.
        if erased():
            return "ineligible"
        return "complete" if acknowledged else "pending"

    row = {"id": key("event"), "org_id": org_id, "outcome_event": event,
           "entity_type": verified.get("entity_type"), "entity_id": verified.get("entity_id"),
           "workflow_id": verified.get("workflow_id"), "workflow_run_id": verified.get("workflow_run_id"),
           "agent_id": verified.get("agent_id"), "before_value": verified.get("before_value"),
           "after_value": verified.get("after_value"), "measured_at": timestamp,
           "measurement_status": "recorded", "department": segment,
           "metadata": metadata, "created_at": timestamp}
    if not _deliver(client, EVENT_TABLE, row, ("outcome_event", "workflow_run_id", "department", "metadata")):
        return finish(False)
    if not strategy or not mapped:
        return finish(True)  # informational event only, never a learned preference
    signal_type, polarity = mapped
    signal_meta = {"outcome_event": event, **metadata}
    signal = {"id": key("signal"), "org_id": org_id, "signal_type": signal_type,
              "polarity": polarity, "weight": SIGNAL_WEIGHTS.get(signal_type, 0.5),
              "department": segment, "strategy_key": strategy, "entity_type": verified.get("entity_type"),
              "entity_id": str(verified.get("entity_id") or ""), "metadata": signal_meta, "created_at": timestamp}
    if not _deliver(client, SIGNAL_TABLE, signal, ("signal_type", "polarity", "department", "strategy_key", "metadata")):
        return finish(False)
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
                   "metadata": {**signal_meta, DELIVERED_AT: available.isoformat()}, "created_at": timestamp}
    return finish(_deliver(client, STRATEGY_TABLE, performance,
                           ("strategy_key", "segment_key", "outcome_polarity", "metadata")))

