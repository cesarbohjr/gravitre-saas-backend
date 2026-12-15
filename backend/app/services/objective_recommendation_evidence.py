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
