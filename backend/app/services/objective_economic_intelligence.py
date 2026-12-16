"""Read-only resource accounting for canonical Objective execution cohorts.

Costs are recorded model estimates, not invoices, labor, connector or total
operating expense. Verified outcomes are not causal profit. No budget is changed.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import math
from typing import Any

from app.plays.impact import RANGE_DAYS
from app.services import objective_performance_intelligence as perf
from app.services import objective_strategic_portfolio as portfolio
from app.services.execution_outcome import TERMINAL_STATUSES
from app.services.objective_performance_identity import performance_contract_identity
from app.services.objective_strategic_intelligence import _digest
from app.services.run_cost_summary import recorded_cost


def _bounded(query: Any, org: str, cap: int = 5000) -> list[dict]:
    rows = []
    cursor = None
    while len(rows) < cap:
        q = query().order("id").limit(min(250, cap-len(rows)))
        if cursor is not None:
            q = q.gt("id", cursor)
        batch = q.execute().data or []
        for row in batch:
            if (row.get("org_id") != org or not perf._uuid(row.get("id"))
                    or (cursor is not None and row["id"] <= cursor)):
                raise perf.PerformanceUnavailable("Ambiguous economic cohort")
            cursor = row["id"]
            rows.append(row)
        if len(rows) >= cap:
            break
        if len(batch) < 250:
            return rows
    raise perf.PerformanceUnavailable("Economic cohort exceeds bounded read")


def _money(value: Decimal | None) -> str | None:
    return format(value, "f") if value is not None else None


def economic_intelligence(client: Any, org: str, environment: str, *, range_key: str = "30d",
                          after: str | None = None, limit: int = 20, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    report, decisions, current, entries = perf.performance_evidence(
        client, org, environment, range_key=range_key, after=after, limit=limit, now=now)
    workspace = report["environmentId"]
    start = now-timedelta(days=RANGE_DAYS[range_key])
    plays = _bounded(lambda: client.table("play_runs").select("*").eq("org_id", org)
                     .in_("metadata->>objective_id", sorted(current))
                     .eq("metadata->objective_execution->>environment_id", workspace)
                     .gte("started_at", start.isoformat()).lte("started_at", now.isoformat()), org, 1000) if current else []
    plans = perf._indexed(client, "goal_plans", org, {
        str(perf._map(perf._map(p.get("metadata")).get("objective_execution")).get("revision")) for p in plays})
    groups = defaultdict(list)
    gaps = Counter()
    ownership = Counter(r for p in plays for r in (p["workflow_run_ids"] if isinstance(p.get("workflow_run_ids"), list) else [])
                        if isinstance(r, str))
    # Reverse lookup detects children committed before a failed Play link update.
    reverse = defaultdict(set)
    for i in range(0, len(plays), 100):
        ids = [p["id"] for p in plays[i:i+100]]
        for row in _bounded(lambda: client.table("workflow_runs").select("*").eq("org_id", org)
                            .in_("parameters->play->>run_id", ids), org, 1000):
            reverse[perf._map(perf._map(row.get("parameters")).get("play")).get("run_id")].add(row["id"])
    runs = perf._indexed(client, "workflow_runs", org, set(ownership))
    eligible = {}
    for p in plays:
        meta = perf._map(p.get("metadata"))
        oid = meta.get("objective_id")
        key = p.get("play_key")
        if oid not in current or not isinstance(key, str) or not key:
            raise perf.PerformanceUnavailable("Invalid economic objective identity")
        group = groups[(oid, key)]
        group.append({"playId": p["id"], "runs": [], "gap": False})
        attempt = group[-1]
        linked = p.get("workflow_run_ids")
        if (not isinstance(linked, list) or not linked or any(not isinstance(r, str) for r in linked)
                or len(set(linked)) != len(linked) or set(linked) != reverse[p["id"]]):
            attempt["gap"] = True
            gaps["unresolved_play_links"] += 1
            continue
        plan = plans.get(perf._map(meta.get("objective_execution")).get("revision"), {})
        for rid in linked:
            run = runs.get(rid, {})
            created = perf._time(run.get("created_at"))
            started = perf._time(p.get("started_at"))
            if (ownership[rid] != 1 or not started or not created or not start <= started <= created <= now
                    or not perf._lineage(run, p, plan, workspace, environment, require_approval=False)):
                attempt["gap"] = True
                gaps["unproven_run_lineage"] += 1
                continue
            eligible[rid] = (run, perf._map(plan.get("estimated_impact")).get("performanceContractId"))
            attempt["runs"].append(rid)
    costs = defaultdict(list)
    for i in range(0, len(eligible), 100):
        ids = sorted(eligible)[i:i+100]
        for row in _bounded(lambda: client.table("model_calls").select("id,org_id,run_id,cost_usd,created_at")
                            .eq("org_id", org).in_("run_id", ids), org):
            rid = row.get("run_id")
            if rid not in ids:
                raise perf.PerformanceUnavailable("Foreign model cost attribution")
            stamp = perf._time(row.get("created_at"))
            created = perf._time(eligible[rid][0].get("created_at"))
            costs[rid].append((row["id"], recorded_cost(row.get("cost_usd")) if stamp and created <= stamp <= now else None))
    by_run = defaultdict(list)
    for r in decisions:
        if r["workflowRunId"] in eligible:
            by_run[r["workflowRunId"]].append(r)
    summaries, comparisons, allocation_evidence = [], [], []
    for (oid, key), attempts in sorted(groups.items()):
        ids = [r for a in attempts for r in a["runs"]]
        values = defaultdict(list)
        known, final, complete_decisions, primary = {}, set(), set(), []
        entry = entries[oid]
        contract_id = performance_contract_identity(perf._map(current[oid].get("success_metrics")).get("contract"))
        for rid in ids:
            run, historical_contract = eligible[rid]
            if costs[rid] and all(c is not None for _, c in costs[rid]):
                known[rid] = sum((c for _, c in costs[rid]), Decimal(0))
            completed = perf._time(run.get("completed_at"))
            if run.get("status") in TERMINAL_STATUSES and completed and perf._time(run["created_at"]) <= completed <= now:
                final.add(rid)
            for d in by_run[rid]:
                values[(d["metricKey"], d["unit"], d["currency"])].append(d)
            matched = [d for d in by_run[rid] if d["metricKey"] == entry["metricKey"] and d["unit"] == entry["unit"]
                       and contract_id and historical_contract == contract_id]
            if len(matched) == 1:
                complete_decisions.add(rid)
                primary.extend(matched)
        coverage = bool(ids) and not any(a["gap"] for a in attempts) and len(known) == len(ids)
        complete = (coverage and len(final) == len(ids) and len(complete_decisions) == len(ids)
                    and len({d["claimKey"] for d in primary}) == len(ids)
                    and not report["interventionsWithheldForIncompleteEvidence"])
        total = sum(known.values(), Decimal(0)) if coverage else None
        wins = sum(d["won"] for d in primary)
        unit_cost = total/Decimal(wins) if complete and wins and total is not None else None
        summary = {"objectiveId": oid, "playKey": key, "playAttempts": len(attempts),
                   "linkedWorkflowRuns": len(ids), "terminalWorkflowRuns": len(final),
                   "modelCostKnownRuns": len(known), "primaryDecidedRuns": len(complete_decisions),
                   "recordedModelCostUsd": _money(total),
                   "knownRecordedModelCostSubtotalUsd": _money(sum(known.values(), Decimal(0))) if known else None, "costCoverageCompleteForLinkedRuns": coverage,
                   "comparableOutcomeCoverage": complete, "recordedModelCostPerVerifiedSuccessUsd": _money(unit_cost),
                   "observedValues": [{**dict(zip(("metricKey", "unit", "currency"), k)), **perf._summarize(v)}
                                      for k, v in sorted(values.items(), key=lambda item: str(item[0]))]}
        # A planning trial is exactly one canonical Play attempt and one child
        # run; multi-child Plays have a different cost/outcome denominator.
        eligible_trial = (complete and len(ids) >= 5 and all(len(a["runs"]) == 1 for a in attempts)
                          and all(c > 0 for c in known.values()) and entry["definitionConfirmed"]
                          and not entry["confirmedInputsHeld"] and not entry["audience"]
                          and entry["unit"] != "currency" and key in entry["readyPrimaryPlays"]
                          and entry["metricKey"] not in report["interventionsWithheldForMetricOverrides"])
        if eligible_trial:
            stats = perf._summarize(primary)
            interval = stats["historicalInterval95"]
            quantities = [d["result"] if d["aggregation"] == "avg" else d["delta"] for d in primary if d["won"]]
            if interval and quantities and all(math.isclose(q, quantities[0], rel_tol=1e-9, abs_tol=1e-9) for q in quantities):
                allocation_evidence.append({"objectiveId": oid, "revisionId": entry["revisionId"], "playKey": key,
                    "metricKey": entry["metricKey"], "unit": entry["unit"], "verifiedSuccessQuantity": quantities[0],
                    "contractId": contract_id, "trialCount": len(ids), "verifiedSuccesses": wins,
                    "historicalInterval95": interval, "meanRecordedModelCostUsd": _money(total/len(ids)),
                    "maxRecordedModelCostUsd": _money(max(known.values())),
                    "cohortId": _digest([sorted((rid, cid, _money(v)) for rid in ids for cid, v in costs[rid]),
                                         sorted((d["receiptId"], d["resultId"]) for d in primary)]),
                    "savedPlanningObservation": entry["planningObservation"],
                    "savedScenarioAssessment": entry["scenarioAssessment"]})
        # Only compare all-success, independent primary cohorts with the same
        # current frozen contract; disjoint observed cost ranges, not predictions.
        summaries.append(summary)
        if (complete and len(ids) >= 5 and wins == len(ids) and all(c > 0 for c in known.values())
                and entry["definitionConfirmed"] and not entry["confirmedInputsHeld"] and not entry["audience"]
                and entry["unit"] != "currency" and key in entry["readyPrimaryPlays"]
                and entry["metricKey"] not in report["interventionsWithheldForMetricOverrides"]):
            comparisons.append((oid, key, known, primary, summary, contract_id))
    recommendations = []
    if not gaps:
        for oid, better, a, ad, sa, contract in comparisons:
            for oid2, worse, b, bd, sb, _ in comparisons:
                if oid != oid2 or better == worse or max(a.values()) >= min(b.values()):
                    continue
                # Equal success labels alone do not establish comparable value.
                # Require the same observed outcome quantity on every trial.
                outcomes = [d["result"] if d["aggregation"] == "avg" else d["delta"] for d in ad+bd]
                if not all(math.isclose(v, outcomes[0], rel_tol=1e-9, abs_tol=1e-9) for v in outcomes):
                    continue
                pair = [oid, better, worse, range_key]
                evidence = {"economicRange": range_key, "metricKey": entries[oid]["metricKey"],
                            "performanceContractId": contract, "preferredPlay": better, "reviewPlay": worse,
                            "preferredEvidence": sa, "reviewEvidence": sb, "cohortId": _digest([
                                sorted((rid, cid, _money(v)) for rid in (*a, *b) for cid, v in costs[rid]),
                                sorted((d["receiptId"], d["resultId"]) for d in ad+bd)]),
                            "basis": "disjoint_observed_model_cost_ranges_all_verified_successes"}
                revision = entries[oid]["revisionId"]
                recommendations.append({"kind": "review_relative_model_cost_efficiency", "objectiveId": oid,
                    "revisionId": revision, "preferredPlay": better, "reviewPlay": worse,
                    "opportunityFamilyId": "strategy-family:"+_digest([workspace, "economic", pair]),
                    "opportunityId": "strategy:"+_digest([workspace, pair, revision, evidence]),
                    "objectives": [{"objectiveId": oid, "revisionId": revision}], "evidence": evidence,
                    "impactEstimate": None, "decisionAuthority": "review_only", "executionAuthorized": False})
    for oid in current:
        fresh = portfolio.load_objective(client, org, oid)
        if not fresh or fresh.get("status") != "active" or portfolio._objective_entry(fresh) != entries[oid] or portfolio.objective_environment_id(client, org, environment, fresh) != workspace:
            raise perf.PerformanceUnavailable("Objective changed during economic assessment")
    if portfolio.active_environment_id(client, org, environment) != workspace:
        raise portfolio.PortfolioUnavailable()
    return {"environmentId": workspace, "readAt": now.isoformat(), "range": range_key,
            "nextCursor": report["nextCursor"], "scope": "current_portfolio_page_play_start_cohort",
            "executionEconomics": summaries, "investmentRecommendations": recommendations,
            "allocationTrialEvidence": allocation_evidence if not gaps else [],
            "alignmentConflicts": portfolio._alignment_conflicts(list(entries[oid] for oid in current)),
            "unresolvedLinkCounts": dict(gaps), "excludedOutsideLinkedCostCohort": sum(
                d["workflowRunId"] not in eligible for d in decisions),
            "costBasis": "recorded_model_cost_estimates_only", "totalExecutionCostUsd": None,
            "financialRoi": None, "causalImpactEstablished": False, "budgetChangesAuthorized": False,
            "decisionAuthority": "review_only", "executionAuthorized": False,
            "limitations": "No invoice, full resource expense, profit, currency conversion or causal ROI is inferred. Missing rows are unknown; recorded coverage cannot prove all usage was metered."}
