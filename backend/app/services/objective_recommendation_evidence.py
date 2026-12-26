"""Explain what the current survey supports; never predict impact from counts."""
from collections import Counter
from decimal import Decimal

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
    from app.services.objective_capability_composer import _set_aside

    packet = packet or {}
    source, finding = packet.get("source") or {}, packet.get("verifiedFindings")
    selected = (plan.get("sourceGrounding") or {}).get("rankedPlayKeys") or []
    if not (finding and source.get("metricKey") == contract.get("metricKey")):
        return {"status":"not_established","options":[]}
    options, seen = [], set()
    for option in plan.get("steps") or []:
        actions = option.get("capabilityActions") or {}
        if option.get("playKey") not in selected or option.get("status") != "ready" or _set_aside(option) or not actions:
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


# What a Play must declare in the registry to work on a finding. The goal's own metric covers the rest.
_PLAY_METRICS = {
    "observed_win_rate_decline": {"win_rate", "opportunity_to_won_conversion"},
    "verified_failed_records": {"win_rate", "opportunity_to_won_conversion"},
    "verified_qualified_lead_increase": {"lead_to_meeting_conversion", "meeting_to_opportunity_conversion"},
}
_PLAY_READS = {
    "verified_dormant_open_deals": "crm.pipeline.open.read",
    "verified_unresolved_records": "crm.pipeline.open.read",
}


def _plays_for_finding(key, metric, plan):
    """This plan's ready Plays whose registry definition works on the finding, in plan order."""
    from app.outcome_packs.registry import play_asset
    from app.services.objective_capability_composer import _set_aside

    out = []
    for step in (plan or {}).get("steps") or []:
        play = play_asset(step.get("playKey"))
        if step.get("status") != "ready" or _set_aside(step) or play is None:
            continue
        if key in _PLAY_READS:
            fits = any(_PLAY_READS[key] in group for group in play.capability_groups)
        else:
            fits = bool(_PLAY_METRICS.get(key, {metric}) & set(play.kpi_keys))
        if fits:
            out.append({"kind": "play", "playKey": play.key, "name": play.name, "objective": play.objective})
    return out


def describe_finding_recommendations(contract, packet, plan=None):
    """Return diagnostic next steps composed from the plan's Plays, never an execution or approval grant."""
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
            "Check whether the team can follow up promptly with the contacts now at the sales-qualified stage before adding more lead volume.",
        ))
    # Plain counts are the fallback. A win-rate decline already covers the lost records, and
    # dormant deals are the unresolved records that need attention first.
    found = {option["findingKey"] for option in options}
    if counts[2] and "observed_win_rate_decline" not in found:
        options.append(advisory(
            "verified_failed_records", {"observed":counts[0], "records":counts[2]},
            "Review the records that missed the metric rule for recurring reasons before changing the process.",
        ))
    if counts[3] and "verified_dormant_open_deals" not in found:
        options.append(advisory(
            "verified_unresolved_records", {"observed":counts[0], "records":counts[3]},
            "Review still-unresolved records for a concrete follow-up; count no result until independently verified.",
        ))
    for option in options:
        option["finding"] = finding_text(option["findingKey"], option["evidence"], metric)
        option["composedFrom"] = _plays_for_finding(option["findingKey"], metric, plan)
        if option["composedFrom"]:
            option["nextStep"] += f" Plays in this plan for it: {', '.join(p['name'] for p in option['composedFrom'])}."
    return options


def _number(value):
    text = f"{Decimal(str(value)):,.2f}"
    return text.removesuffix(".00")


def _change(label, evidence, value, suffix="", later="later"):
    windows = [f"{_number(evidence[k][value])}{suffix} ({evidence[k]['start']} until {evidence[k]['endExclusive']})"
               for k in ("earlier", later)]
    return f"{label} went from {windows[0]} to {windows[1]}."


def finding_text(key, evidence, metric_key):
    """State one finding with only the numbers in its own evidence, or nothing if it has none."""
    if key == "observed_metric_change":
        label = metric_key.replace("_", " ").capitalize()
        return _change(label, evidence, "value", f" {evidence['unit']}", later="latest")
    if key == "observed_win_rate_decline":
        return _change("The share of closed deals that were won", evidence, "value", "%")
    if key == "verified_qualified_lead_increase":
        # Contacts that have since moved to a later stage are not in this count.
        return _change("Contacts now at the sales-qualified stage, by when they entered it,", evidence, "count")
    if key == "verified_dormant_open_deals":
        amount = evidence.get("amount") or {}
        worth = (f", worth {_number(amount['value'])} {amount['currency']}" if amount.get("status") == "verified" else "")
        deals = "open deal" if evidence["quietRecords"] == 1 else "open deals"
        return (f"{evidence['quietRecords']} {deals} had no activity for {evidence['daysWithoutActivity']} days "
                f"or more as of {evidence['asOf']}{worth}.")
    if key in ("verified_failed_records", "verified_unresolved_records"):
        state = "missed the metric rule" if key == "verified_failed_records" else "are still unresolved"
        return f"{evidence['records']} of {evidence['observed']} records {state}."
    return None
