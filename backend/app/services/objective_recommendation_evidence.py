"""Explain what the current survey supports; never predict impact from counts."""
from collections import Counter

_OUTCOMES = ("success", "failure", "undecided")


def verified_findings(source, observed, *, complete, connector):
    if complete is not True or not connector or not observed:
        return None
    seen = set()
    counts = Counter()
    for row in observed:
        record_id, read_connector = row["record"], row["connector"]
        evidence = row["evidence"]
        if (not record_id or record_id in seen or read_connector != connector
                or evidence.get("record_id") != record_id or evidence.get("system") != source.get("system")
                or evidence.get("record_type") != source.get("recordType")
                or row["decision"] not in _OUTCOMES):
            return None
        seen.add(record_id)
        counts[row["decision"]] += 1
    if not (counts["success"] or counts["failure"]):
        return None  # an enumerated but entirely undecided population is not a finding
    return {"observed":len(seen), "metMetricRule":counts["success"], "metFailureRule":counts["failure"],
            "notDecided":counts["undecided"]}


def describe_recommendations(contract, plan, packet):
    packet = packet or {}
    source, finding = packet.get("source") or {}, packet.get("verifiedFindings")
    selected = (plan.get("sourceGrounding") or {}).get("rankedPlayKeys") or []
    if not (finding and source.get("metricKey") == contract.get("metricKey")):
        return {"status":"not_established","options":[]}
    options, seen = [], set()
    for option in plan.get("steps") or []:
        actions = option.get("capabilityActions") or {}
        if option.get("playKey") not in selected or option.get("status") != "ready" or not actions:
            continue
        values = sorted({a for a in actions.values() if isinstance(a,str) and a})
        if not values or tuple(values) in seen:
            continue
        seen.add(tuple(values))
        options.append({
            "playKey":option["playKey"], "metricKey":contract["metricKey"],
            "verificationRecipe":source["recipe"], "sourceSystem":source["system"],
            "basis":"complete_scoped_source_survey",
            "observed":finding["observed"], "metMetricRule":finding["metMetricRule"],
            "metFailureRule":finding["metFailureRule"], "notDecided":finding["notDecided"],
            "limitation":"Counts describe the records observed, not a trend, forecast, causal effect or permission to run.",
        })
    return {"status":"survey_basis_available" if options else "no_distinct_eligible_option", "options":options}


def describe_finding_recommendations(contract, packet):
    """Return diagnostic next steps, never an execution or approval grant."""
    packet = packet or {}
    source = packet.get("source") or {}
    metric = contract.get("metricKey")
    if (packet.get("status") != "ok" or (packet.get("coverage") or {}).get("complete") is not True
            or not metric or source.get("metricKey") != metric or not source.get("recipe")
            or not source.get("system")):
        return []
    finding = packet.get("verifiedFindings") or {}
    counts = [finding.get(key) for key in ("observed", "metMetricRule", "metFailureRule", "notDecided")]
    if any(type(n) is not int or n < 0 for n in counts) or counts[0] != sum(counts[1:]):
        return []

    def advisory(key, evidence, next_step):
        return {"findingKey":key, "metricKey":metric, "state":"recommendation_only",
                "sourceSystem":source["system"], "measurementRecipe":source["recipe"],
                "evidence":evidence, "nextStep":next_step}

    options = []
    trend = (packet.get("targetProposal") or {}).get("observedChange")
    if (isinstance(trend, dict) and trend.get("metricKey") == metric
            and trend.get("sourceSystem") == source["system"]
            and trend.get("measurementRecipe") == source["recipe"]
            and trend.get("direction") in ("up","down") and trend.get("notCausal") is True):
        options.append(advisory(
            "observed_metric_change",
            {k:trend[k] for k in ("earlier","latest","unit","direction","notCausal")},
            "Review which underlying records contributed to the measured change before choosing an action.",
        ))
    comparisons = packet.get("closedRecordComparisons") or {}
    rate = comparisons.get("win_rate_pct")
    if (source["system"] == "hubspot" and isinstance(rate,dict) and rate.get("metricKey") == "win_rate_pct"
            and rate.get("unit") == "percent" and rate.get("method") == "closed_won_divided_by_all_closed"
            and rate.get("direction") == "down"):
        options.append(advisory(
            "observed_win_rate_decline", {**rate, "notCausal": True},
            "Compare the mix and reasons for recently lost deals before changing qualification or follow-up.",
        ))
    recency = packet.get("openRecordRecency")
    if (isinstance(recency,dict) and recency.get("method")=="verified_open_record_last_activity"
            and type(recency.get("quietRecords")) is int and recency["quietRecords"]>0):
        options.append(advisory(
            "verified_dormant_open_deals", recency,
            "Review the cited open deals with no recent activity and prioritize those that qualify for an approved follow-up.",
        ))
    lead = packet.get("qualifiedContactTrend")
    if (source["system"]=="hubspot" and isinstance(lead,dict) and lead.get("metricKey")=="sales_qualified_leads"
            and lead.get("method")=="qualified_stage_entry_date" and lead.get("unit")=="contacts"
            and lead.get("direction")=="up"):
        options.append(advisory(
            "verified_qualified_lead_increase", {**lead,"notCausal":True},
            "Check whether the team can follow up promptly on the larger qualified-lead cohort before adding more lead volume.",
        ))
    if counts[2]:
        options.append(advisory(
            "verified_failed_records", {"observed":counts[0], "records":counts[2]},
            "Review the records that missed the metric rule for recurring reasons before changing the process.",
        ))
    if counts[3]:
        options.append(advisory(
            "verified_unresolved_records", {"observed":counts[0], "records":counts[3]},
            "Review still-unresolved records for a concrete follow-up; count no result until independently verified.",
        ))
    return options
