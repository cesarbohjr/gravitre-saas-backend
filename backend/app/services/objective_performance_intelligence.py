"""Read-only receipt-backed intervention performance, scoped to a portfolio page.

A link joins the canonical workflow, deterministic Play claim, historical plan,
independent source decision and committed write. Never infer causal lift from
a before/after value; never turn a recommendation into execution authority.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import math
import re
from typing import Any
from uuid import UUID

from app.outcome_packs.registry import metric_definition
from app.plays.impact import RANGE_DAYS
from app.plays.outcomes import PLAY_BUSINESS_RESULT_EVENT, list_play_business_results
from app.services import objective_strategic_portfolio as portfolio
from app.services.business_metrics_service import _finite_measurement
from app.services.objective_decision_lineage import plan_decision_id
from app.services.objective_execution_scope import ObjectivePlayClaim, ObjectiveClaimConflict, research_intervention_slot
from app.services.objective_outcome_receipts import (
    _required_decisions, committed_run_receipt, source_verified_action_receipt,
)
from app.services.objective_performance_identity import performance_contract_identity
from app.services.play_outcome_measurement import claim_key
from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB
from app.services.objective_strategic_intelligence import _digest

MAX_RECEIPT_READS = 250


class PerformanceUnavailable(ValueError):
    """An incomplete cohort must never be treated as a total or a comparison."""


def _map(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _time(value: Any) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return stamp if stamp.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None


def _uuid(value: Any) -> str | None:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError):
        return None


def _indexed(client: Any, table: str, org: str, ids: set[str], fields: str = "*") -> dict[str, dict]:
    result = {}
    wanted = sorted(i for i in ids if _uuid(i) == i)
    for offset in range(0, len(wanted), 100):
        batch = wanted[offset:offset + 100]
        rows = (client.table(table).select(fields).eq("org_id", org).in_("id", batch)
                .limit(len(batch)+1).execute().data or [])
        if len(rows) > len(batch):
            raise PerformanceUnavailable("Ambiguous evidence identity")
        for row in rows:
            if row.get("org_id") != org or row.get("id") not in batch or row["id"] in result:
                raise PerformanceUnavailable("Ambiguous or foreign evidence identity")
            result[row["id"]] = row
    return result


def _lineage(run: dict, play: dict, plan: dict, workspace: str, environment: str, *, require_approval: bool = True) -> tuple[str, str, str] | None:
    params = _map(run.get("parameters"))
    bound = _map(params.get("play"))
    meta = _map(play.get("metadata"))
    marker = _map(meta.get("objective_execution"))
    objective, revision, actor = meta.get("objective_id"), marker.get("revision"), play.get("created_by")
    if (not all(_uuid(v) == v and v for v in (objective, revision, actor, run.get("id"), play.get("id")))
            or type(marker.get("index")) is not int or marker["index"] < 0
            or type(marker.get("version")) is not int or marker.get("version") != 1
            or not all(isinstance(marker.get(k), str) and re.fullmatch(r"[a-f0-9]{64}", marker[k])
                       for k in ("key_digest", "request_digest"))
            or marker.get("environment_id") != workspace or run.get("environment_id") != workspace
            or run.get("environment") != environment or params.get("_core_objective_environment") != workspace
            or run.get("triggered_by") != actor
            or (require_approval and (run.get("approval_status") != "approved"
                or type(run.get("required_approvals")) is not int or run["required_approvals"] < 1))
            or bound.get("objective_id") != objective or bound.get("run_id") != play.get("id")
            or bound.get("key") != play.get("play_key") or bound.get("installation_id") != play.get("installation_id")
            or not play.get("installation_id") or bound.get("execution_authority") != "canonical_workflow_runtime"
            or meta.get("execution_authority") != "canonical_workflow_runtime"
            or not isinstance(play.get("workflow_run_ids"), list) or play["workflow_run_ids"].count(run["id"]) != 1
            or plan.get("goal_id") != objective or plan.get("id") != revision
            or _map(plan.get("estimated_impact")).get("environmentId") != workspace):
        return None
    slot = marker.get("intervention_slot")
    if "intervention_slot" in marker:
        try:
            if not slot or slot != research_intervention_slot(plan, play.get("play_key"), workspace):
                return None
        except ObjectiveClaimConflict:
            return None
    # Single and bulk share a run ID scheme. Only the stored reservation and
    # its matching marker can establish single mode, never today's Goal plan.
    selected = play.get("selected_goal_revision")
    if selected is not None:
        key = play.get("play_key")
        if (selected != revision or "intervention_slot" in marker
                or play["workflow_run_ids"] != [run["id"]] or play.get("trigger_type") != "manual"
                or play.get("operating_mode") != "ACT WITH APPROVAL" or not isinstance(key, str) or not key):
            return None
        decision = plan_decision_id(org_id=run["org_id"], objective_id=objective, revision_id=revision, step_key=key)
        if any(row.get("plan_revision_id") != revision or row.get("decision_id") != decision
               for row in (meta, bound)):
            return None
    # Archived v1 claims without a selection or slot retain their original identity.
    claim = ObjectivePlayClaim(run["org_id"], workspace, actor, objective, revision,
                               marker["key_digest"], marker["request_digest"], marker["index"], slot,
                               single=selected is not None)
    if claim.run_id != play["id"] or claim.marker() != marker:
        return None
    steps = [s for s in plan.get("proposed_steps") or [] if isinstance(s, dict) and s.get("playKey") == play["play_key"]]
    if len(steps) != 1 or steps[0].get("status") != "ready":
        return None
    return objective, revision, play["play_key"]


def _approvals(client: Any, org: str, runs: set[str]) -> dict[str, list]:
    result = defaultdict(list)
    wanted = sorted(runs)
    for offset in range(0, len(wanted), 100):
        batch = wanted[offset:offset+100]
        rows = (client.table("run_approvals").select("org_id,run_id,approver_id,status,created_at").eq("org_id", org)
                .in_("run_id", batch).limit(1000).execute().data or [])
        # PostgREST's cap may have hidden additional approvals/rejections.
        if len(rows) >= 1000:
            raise PerformanceUnavailable("Approval evidence exceeds bounded read")
        for row in rows:
            if row.get("org_id") != org or row.get("run_id") not in batch:
                raise PerformanceUnavailable("Foreign approval evidence")
            result[row["run_id"]].append(row)
    return result


def _approved(run: dict, approvals: list[dict], committed: datetime | None) -> bool:
    if not committed or any(a.get("status") == "rejected" for a in approvals):
        return False
    actors = {a["approver_id"] for a in approvals if a.get("status") == "approved"
              and _uuid(a.get("approver_id")) and a.get("approver_id") != run.get("triggered_by")
              and (stamp := _time(a.get("created_at"))) and stamp <= committed}
    return len(actors) >= run["required_approvals"]


def _decision(row: dict, actioned: dict, receipt: dict, start: datetime, now: datetime) -> dict | None:
    meta, owner = _map(row.get("metadata")), _map(actioned.get("metadata"))
    metric, state = meta.get("metric_key"), meta.get("verification_state")
    definition = metric_definition(metric) if isinstance(metric, str) else None
    source = _map(receipt.get("source"))
    stamp, committed, acted = _time(row.get("measured_at")), _time(receipt.get("committedAt")), _time(actioned.get("created_at"))
    if (not definition or not stamp or not committed or not acted or not start <= stamp <= now
            or not committed <= acted <= stamp or meta.get("source_of_record_verified") is not True
            or meta.get("objective_id") != owner.get("objective_id") or meta.get("play_key") != owner.get("play_key")
            or meta.get("unit") != definition.get("unit") or not source):
        return None
    refs = meta.get("source_records")
    if not isinstance(refs, list) or len(refs) != 1 or not isinstance(refs[0], dict):
        return None
    ref = refs[0]
    if (ref.get("record_id") != source.get("record_id") or not ref.get("system") or not ref.get("record_type")
            or ref["system"] != receipt["action"].split(".", 1)[0]):
        return None
    ck = claim_key(metric, ref["system"], ref["record_type"], ref["record_id"])
    dk = f"{actioned['id']}|{ck}"
    if meta.get("claim_key") != ck or meta.get("decision_key") != dk or dk not in (_required_decisions(actioned["id"], owner) or set()):
        return None
    recipe_key = meta.get("recipe_key")
    if meta.get("business_effective_date") is not None:
        # Dated evidence must identify the exact registered source candidate
        # from the original action, never merely a recipe with the same metric.
        candidates = [c for c in owner.get("source_record_candidates") or [] if isinstance(c, dict)]
        if not any(c.get("recipe_key") == recipe_key and all(c.get(k) == ref.get(k)
                   for k in ("system", "record_type", "record_id")) for c in candidates):
            return None
    currency = meta.get("currency")
    if definition["unit"] == "currency":
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            return None
    elif currency is not None:
        return None
    delta = meta.get("delta_value")
    if state == "VERIFIED SUCCESS":
        if (meta.get("counted_in_total") is not True or meta.get("attribution_type") != "direct"
                or not all(_finite_measurement(v) for v in (delta, row.get("before_value"), row.get("after_value")))
                or not math.isclose(delta, row["after_value"]-row["before_value"], rel_tol=1e-9, abs_tol=1e-9)):
            return None
        if metric in {"cash_collected", "invoices_collected"}:
            return None  # no qualified cross-provider collection attribution yet
        if metric == "won_revenue":
            from app.outcome_packs.monetary import governed_won_revenue_valid
            if not governed_won_revenue_valid(
                amount=row.get("after_value"), baseline=row.get("before_value"), currency=currency,
                business_date=meta.get("business_effective_date"), actioned_at=acted.isoformat(),
                measured_at=stamp.isoformat(), authority_action=receipt.get("action"),
            ):
                return None
    elif state != "VERIFIED FAILURE" or meta.get("counted_in_total") is not False:
        return None
    return {"metricKey": metric, "unit": definition["unit"], "currency": currency,
            "aggregation": definition.get("aggregation") or "count", "receiptId": receipt["receiptId"],
            "resultId": row["id"], "claimKey": ck, "decisionKey": dk, "won": state == "VERIFIED SUCCESS",
            "delta": delta if state == "VERIFIED SUCCESS" else None, "result": row.get("after_value") if state == "VERIFIED SUCCESS" else None,
            "measuredAt": stamp.isoformat(), "actionedAt": acted.isoformat(), "businessEffectiveDate": meta.get("business_effective_date"),
            "recipeKey": meta.get("recipe_key"), "authorityAction": receipt["action"]}


def _deduplicate(items: list[dict]) -> tuple[list[dict], int]:
    groups = defaultdict(list)
    for row in items:
        groups[(row["receiptId"], row["metricKey"])].append(row)
    kept, rejected = [], 0
    for group in groups.values():
        # Ignore repeated transport identities, but never choose between
        # contradictory values, decisions, revisions or strategies.
        first = group[0]
        identity = {k: v for k, v in first.items() if k != "resultId"}
        if any({k: v for k, v in r.items() if k != "resultId"} != identity for r in group):
            rejected += len(group)
        else:
            kept.append(min(group, key=lambda r: r["resultId"]))
    claims, result_ids = Counter(r["claimKey"] for r in kept if r["won"]), Counter(r["resultId"] for r in kept)
    accepted = [r for r in kept if (not r["won"] or claims[r["claimKey"]] == 1) and result_ids[r["resultId"]] == 1]
    return accepted, rejected + len(kept) - len(accepted)


def _summarize(items: list[dict]) -> dict[str, Any]:
    wins = [r for r in items if r["won"]]
    n = len(items)
    rate = len(wins)/n if n else None
    interval = None
    if n >= MIN_SAMPLES_FOR_UCB and len({r["claimKey"] for r in items}) == n:
        z = 1.96
        denominator = 1+z*z/n
        center = (rate+z*z/(2*n))/denominator
        half = z*math.sqrt(rate*(1-rate)/n+z*z/(4*n*n))/denominator
        interval = [max(0.0, center-half), min(1.0, center+half)]
    aggregation = items[0]["aggregation"] if items else None
    value = None
    if wins and aggregation in {"count", "sum", "avg"}:
        raw = [r["result"] if aggregation == "avg" else r["delta"] for r in wins]
        candidate = sum(raw)/len(raw) if aggregation == "avg" else sum(raw)
        value = candidate if _finite_measurement(candidate) else None
    return {"decidedReceipts": n, "verifiedSuccesses": len(wins), "verifiedFailures": n-len(wins),
            "observedWinRate": rate if interval else None, "historicalInterval95": interval,
            "receiptBackedValue": value, "valueBasis": "mean_verified_success_result" if aggregation == "avg" else
            "sum_verified_success_deltas" if aggregation in {"count", "sum"} else None,
            "evidenceState": "qualified_sample_count" if interval else "insufficient_sample_count"}


def _recommend(entry: dict, items: list[dict], contract_id: str | None, workspace: str, range_key: str) -> list[dict]:
    if (not contract_id or entry["reviewOnly"] or entry["confirmedInputsHeld"] or entry["audience"]
            or not entry["definitionConfirmed"] or entry["unit"] == "currency"):
        return []
    comparable = [r for r in items if r["metricKey"] == entry["metricKey"]
                  and r["unit"] == entry["unit"] and r["contractId"] == contract_id]
    claims = Counter(r["claimKey"] for r in comparable)
    # Repeated observations of the same source record are not independent
    # intervention trials, even if separately authorized.
    cohorts = {key: _summarize([r for r in comparable if r["playKey"] == key and claims[r["claimKey"]] == 1])
               for key in entry["readyPrimaryPlays"]}
    candidates = []
    for better, a in sorted(cohorts.items()):
        for worse, b in sorted(cohorts.items()):
            if (better != worse and a["historicalInterval95"] and b["historicalInterval95"]
                    and a["historicalInterval95"][0] > b["historicalInterval95"][1]):
                pair = [entry["objectiveId"], better, worse, range_key]
                cohort_ids = sorted([r["receiptId"], r["resultId"]] for r in comparable
                                    if r["playKey"] in (better, worse) and claims[r["claimKey"]] == 1)
                evidence = {"preferredPlay": better, "reviewPlay": worse, "metricKey": entry["metricKey"],
                            "preferredEvidence": a, "reviewEvidence": b, "performanceRange": range_key,
                            "performanceContractId": contract_id, "cohortId": _digest(cohort_ids),
                            "readinessBasis": "saved_current_revision"}
                candidates.append({"kind": "review_relative_intervention_effectiveness", "objectiveId": entry["objectiveId"],
                                   "revisionId": entry["revisionId"], "preferredPlay": better, "reviewPlay": worse,
                                   "metricKey": entry["metricKey"], "preferredEvidence": a, "reviewEvidence": b,
                                   "opportunityFamilyId": "strategy-family:" + _digest([workspace, *pair]),
                                   "opportunityId": "strategy:" + _digest([workspace, pair, entry["revisionId"], evidence]),
                                   "objectives": [{"objectiveId": entry["objectiveId"], "revisionId": entry["revisionId"]}],
                                   "evidence": evidence, "impactEstimate": None,
                                   "decisionAuthority": "review_only", "executionAuthorized": False})
    return candidates


def qualified_objective_decisions(client: Any, org: str, environment: str, workspace: str,
                                  objective_ids: set[str], rows: list[dict], start: datetime,
                                  now: datetime) -> tuple[list[dict], Counter]:
    """Shared canonical receipt, approval, claim and historical-plan evidence join.

    Callers own the bounded read and must recheck their current workspace and
    goal revision after the join. No new execution or approval authority.
    """
    candidates = [r for r in rows if _map(r.get("metadata")).get("objective_id") in objective_ids
                  and _map(r.get("metadata")).get("verification_state") in {"VERIFIED SUCCESS", "VERIFIED FAILURE"}]
    # Parent can precede the reporting window. Fetch exact original action rather
    # than treating a late independent verification as orphaned.
    parents = _indexed(client, "intelligence_outcome_events", org,
                       {str(_map(r.get("metadata")).get("verified_from_actioned_outcome_id")) for r in candidates})
    runs = _indexed(client, "workflow_runs", org, {str(r.get("workflow_run_id")) for r in candidates})
    scoped = {rid: r for rid, r in runs.items() if r.get("environment_id") == workspace and r.get("environment") == environment
              and _map(r.get("parameters")).get("_core_objective_environment") == workspace}
    unresolved = sum(1 for r in candidates if r.get("workflow_run_id") not in runs)
    candidates = [r for r in candidates if r.get("workflow_run_id") in scoped]
    plays = _indexed(client, "play_runs", org, {str(_map(_map(r.get("parameters")).get("play")).get("run_id")) for r in scoped.values()})
    plans = _indexed(client, "goal_plans", org, {str(_map(_map(p.get("metadata")).get("objective_execution")).get("revision")) for p in plays.values()})
    approvals = _approvals(client, org, set(scoped))
    accepted, exclusions, proof = [], Counter(), {}
    if unresolved:
        exclusions["unresolved_origin"] = unresolved
    for row in candidates:
        meta = _map(row.get("metadata"))
        if (meta.get("verification_state") == "VERIFIED SUCCESS" and meta.get("counted_in_total") is False
                and meta.get("attribution_type") == "assisted"):
            exclusions["assisted_success_not_counted"] += 1
            continue
        run = scoped[row["workflow_run_id"]]
        play = plays.get(_map(_map(run.get("parameters")).get("play")).get("run_id"), {})
        plan = plans.get(_map(_map(play.get("metadata")).get("objective_execution")).get("revision"), {})
        lineage = _lineage(run, play, plan, workspace, environment)
        if not lineage or lineage[0] != meta.get("objective_id") or lineage[2] != meta.get("play_key"):
            exclusions["unproven_plan_or_approval"] += 1
            continue
        actioned = parents.get(meta.get("verified_from_actioned_outcome_id"), {})
        receipt = source_verified_action_receipt(row, actioned) if isinstance(actioned.get("metadata"), dict) else None
        if (not receipt or actioned.get("outcome_event") != PLAY_BUSINESS_RESULT_EVENT
                or _map(actioned.get("metadata")).get("objective_environment_id") != workspace
                or not isinstance(receipt.get("action"), str) or not receipt["action"]):
            exclusions["unproven_source_receipt"] += 1
            continue
        key = (run["id"], receipt["action"])
        if key not in proof:
            if len(proof) >= MAX_RECEIPT_READS:
                raise PerformanceUnavailable("Receipt verification exceeds bounded cohort")
            proof[key] = committed_run_receipt(client, org, *key)
        committed = proof[key]
        if not committed or any(receipt.get(k) != committed.get(k) for k in ("receiptId", "runId", "action", "dispatchGeneration", "committedAt", "source")):
            exclusions["uncommitted_or_changed_receipt"] += 1
            continue
        if not _approved(run, approvals[run["id"]], _time(committed.get("committedAt"))):
            exclusions["unproven_plan_or_approval"] += 1
            continue
        decision = _decision(row, actioned, committed, start, now)
        if not decision:
            exclusions["unproven_or_noncounted_decision"] += 1
            continue
        objective, revision, play_key = lineage
        accepted.append({**decision, "objectiveId": objective, "revisionId": revision, "playKey": play_key,
                         "contractId": _map(plan.get("estimated_impact")).get("performanceContractId"),
                         "workflowRunId": run["id"]})
    accepted, duplicates = _deduplicate(accepted)
    if duplicates:
        exclusions["ambiguous_replayed_decision"] += duplicates
    return accepted, exclusions


def performance_evidence(client: Any, org: str, environment: str, *, range_key: str = "30d",
                             after: str | None = None, limit: int = 20, now: datetime | None = None) -> tuple[dict, list[dict], dict, dict]:
    if range_key not in {"7d", "30d", "90d"}:
        raise ValueError("Invalid performance range")
    now = now or datetime.now(timezone.utc)
    start = now-timedelta(days=RANGE_DAYS[range_key])
    page = portfolio.strategic_portfolio(client, org, environment, after=after, limit=limit)
    workspace = page["environmentId"]
    entries = {e["objectiveId"]: e for e in page["objectives"] if not e["reviewOnly"]}
    rows = list_play_business_results(client, org, limit=5000, max_limit=5000, since=start.isoformat(), paginate=True) if entries else []
    accepted, exclusions = qualified_objective_decisions(
        client, org, environment, workspace, set(entries), rows, start, now)
    # Do not expose scoped evidence for an objective changed during the read.
    current = {}
    for oid, entry in entries.items():
        goal = portfolio.load_objective(client, org, oid)
        if (goal and goal.get("status") == "active" and goal.get("org_id") == org
                and portfolio.objective_environment_id(client, org, environment, goal) == workspace
                and portfolio._objective_entry(goal) == entry):
            current[oid] = goal
    if portfolio.active_environment_id(client, org, environment) != workspace:
        raise portfolio.PortfolioUnavailable()
    grouped = defaultdict(list)
    for item in accepted:
        if item["objectiveId"] in current:
            grouped[tuple(item[k] for k in ("objectiveId", "revisionId", "playKey", "metricKey", "unit", "currency"))].append(item)
    performance = [{**dict(zip(("objectiveId", "revisionId", "playKey", "metricKey", "unit", "currency"), key)),
                    **_summarize(items), "evidenceRefs": [{"receiptId": r["receiptId"], "resultId": r["resultId"]}
                                                       for r in sorted(items, key=lambda r: r["resultId"])[:20]],
                    "evidenceRefsTruncated": len(items) > 20}
                   for key, items in sorted(grouped.items(), key=lambda p: tuple(str(x) for x in p[0]))]
    department_groups = defaultdict(list)
    total_groups = defaultdict(list)
    for item in accepted:
        if item["objectiveId"] not in current:
            continue
        key = (item["metricKey"], item["unit"], item["currency"])
        department_groups[(entries[item["objectiveId"]]["department"] or "unassigned", *key)].append(item)
        total_groups[key].append(item)

    def rollups(groups: dict, fields: tuple[str, ...]) -> list[dict]:
        return [{**dict(zip(fields, key)), **{k: v for k, v in _summarize(items).items()
                    if k in {"decidedReceipts", "verifiedSuccesses", "verifiedFailures", "receiptBackedValue", "valueBasis"}}}
                for key, items in sorted(groups.items(), key=lambda p: tuple(str(x) for x in p[0]))]
    complete = not any(count for reason, count in exclusions.items() if reason != "assisted_success_not_counted")
    # An organization can change qualification semantics after a plan is
    # saved. Until versioned, any override (or failed read) inhibits comparison,
    # not the historical receipt report.
    metrics = sorted({entries[oid]["metricKey"] for oid in current if entries[oid]["metricKey"]})
    overridden = set()
    if metrics:
        try:
            overrides = (client.table("org_metric_definitions").select("org_id,metric_key").eq("org_id", org)
                         .in_("metric_key", metrics).limit(100).execute().data or [])
            if len(overrides) >= 100 or any(r.get("org_id") != org or r.get("metric_key") not in metrics for r in overrides):
                raise PerformanceUnavailable("Ambiguous metric overrides")
            overridden = {r["metric_key"] for r in overrides}
        except Exception:
            overridden = set(metrics)
    interventions = [r for oid, goal in current.items() if entries[oid]["metricKey"] not in overridden for r in _recommend(
        entries[oid], [a for a in accepted if a["objectiveId"] == oid],
        performance_contract_identity(_map(goal.get("success_metrics")).get("contract")), workspace, range_key)] if complete else []
    report = {"environmentId": workspace, "readAt": now.isoformat(), "range": range_key, "nextCursor": page["nextCursor"],
            "scope": "current_portfolio_page", "performance": performance, "interventionRecommendations": interventions,
            "departmentPerformance": rollups(department_groups, ("department", "metricKey", "unit", "currency")),
            "portfolioPerformance": rollups(total_groups, ("metricKey", "unit", "currency")),
            "excludedDecisionCounts": dict(exclusions), "withheldChangedObjectives": len(entries)-len(current),
            "cohortStatus": "verified_subset_only" if not complete else "bounded_verified_decisions",
            "interventionsWithheldForIncompleteEvidence": not complete, "interventionsWithheldForMetricOverrides": sorted(overridden),
            "decisionAuthority": "review_only", "executionAuthorized": False, "causalImpactEstablished": False,
            "limitations": "Only independently verified, receipt-backed observed results are included. No ROI, cross-metric total, causal lift or future outcome is inferred."}

    return report, [r for r in accepted if r["objectiveId"] in current], current, entries


def performance_intelligence(client: Any, org: str, environment: str, *, range_key: str = "30d",
                             after: str | None = None, limit: int = 20, now: datetime | None = None) -> dict:
    return performance_evidence(client, org, environment, range_key=range_key, after=after, limit=limit, now=now)[0]

