"""Every recommendation names a finding, and the finding states only its own numbers."""
from app.services.objective_recommendation_evidence import describe_finding_recommendations

SOURCE = {"metricKey": "won_revenue", "system": "hubspot", "recipe": "crm-deal-progress"}
DAYS = ({"start": "2026-10-27", "endExclusive": "2026-11-26"}, {"start": "2026-11-26", "endExclusive": "2026-12-26"})
RATE = {"metricKey": "win_rate_pct", "unit": "percent", "method": "closed_won_divided_by_all_closed", "direction": "down",
        "earlier": {**DAYS[0], "value": "25"}, "later": {**DAYS[1], "value": "18.18181818"}}
QUIET = {"method": "verified_open_record_last_activity", "daysWithoutActivity": 30, "asOf": "2026-12-26",
         "quietRecords": 7, "amount": {"status": "verified", "currency": "USD", "value": "184500"}}
LEADS = {"metricKey": "sales_qualified_leads", "method": "qualified_stage_entry_date", "unit": "contacts",
         "direction": "up", "earlier": {**DAYS[0], "count": 38}, "later": {**DAYS[1], "count": 48}}


def _describe(**found):
    packet = {"status": "ok", "coverage": {"complete": True}, "source": SOURCE,
              "verifiedFindings": {"observed": 91, "metMetricRule": 18, "metFailureRule": 53, "notDecided": 20}, **found}
    return {o["findingKey"]: o["finding"] for o in describe_finding_recommendations({"metricKey": "won_revenue"}, packet)}


def test_specific_findings_replace_the_plain_counts_and_state_their_numbers():
    assert _describe(closedRecordComparisons={"win_rate_pct": RATE}, openRecordRecency=QUIET, qualifiedContactTrend=LEADS) == {
        "observed_win_rate_decline": "The share of closed deals that were won went from 25% (2026-10-27 until 2026-11-26) "
                                     "to 18.18% (2026-11-26 until 2026-12-26).",
        "verified_dormant_open_deals": "7 open deals had no activity for 30 days or more as of 2026-12-26, worth 184,500 USD.",
        "verified_qualified_lead_increase": "New qualified leads went from 38 (2026-10-27 until 2026-11-26) "
                                            "to 48 (2026-11-26 until 2026-12-26).",
    }


def test_counts_remain_when_nothing_more_specific_covers_them():
    assert _describe() == {"verified_failed_records": "53 of 91 records missed the metric rule.",
                           "verified_unresolved_records": "20 of 91 records are still unresolved."}
    assert set(_describe(openRecordRecency=QUIET)) == {"verified_dormant_open_deals", "verified_failed_records"}


def test_an_amount_that_was_not_verified_is_not_stated():
    text = _describe(openRecordRecency={**QUIET, "amount": {"status": "unknown"}})["verified_dormant_open_deals"]
    assert text == "7 open deals had no activity for 30 days or more as of 2026-12-26."


def test_a_change_in_the_goal_metric_is_stated_with_its_unit():
    change = {"metricKey": "won_revenue", "sourceSystem": "hubspot", "measurementRecipe": "crm-deal-progress",
              "direction": "down", "notCausal": True, "unit": "USD",
              "earlier": {**DAYS[0], "value": "74000"}, "latest": {**DAYS[1], "value": "48000"}}
    text = _describe(targetProposal={"observedChange": change})
    assert text["observed_metric_change"] == (
        "Won revenue went from 74,000 USD (2026-10-27 until 2026-11-26) to 48,000 USD (2026-11-26 until 2026-12-26).")
    assert "verified_failed_records" not in text
