"""Ads and CRM records read together. Every business here is made up, with known answers."""
from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import marketing_to_sales as m
from app.services.business_assessment import Reading, without_removed_apps
from app.services.execution_outcome import ExecutionOutcomeEvent, _record_play_actioned_result
from app.services.outcome_learning_service import OutcomeLearningService
from app.services.play_outcome_measurement import measure_actioned_row
from app.services.recommendation_quality_engine import RecommendationQualityEngine
from tests.services import test_business_assessment as apps
from tests.services.fake_supabase_db import FakeSupabaseDB

NOW = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
ORG, OTHER = "00000000-0000-4000-8000-00000000c0de", "00000000-0000-4000-8000-0000000000ff"
BUDGET = {"amount": 50_000, "currency": "USD", "days": 30}


def ads(*campaigns, currency="USD", days=60, now=NOW):
    """Each campaign: its ID, what it spends a day, its conversions a day, and those of the last week when different."""
    noise = random.Random(7)  # Days differ, as they do. With every week alike nothing would be usual or unusual.
    return [{"id": i, "name": f"Campaign {i}", "day": now - timedelta(days=d, hours=12), "amount": spend, "currency": currency, "clicks": 100,
             "conversions": (lately[0] if lately and d < 7 else made) + (noise.choice((-3, -1, 0, 1, 3)) if made > 5 else 0)} for i, spend, made, *lately in campaigns for d in range(days)]


def deals(campaign, n, *, before=None, start=0, span=29, **more):
    """``n`` accepted in the window and as many (or ``before``) in the one before it."""
    out = []
    for period, many in ((0, n), (30, n if before is None else before)):
        for k in range(many):
            when = NOW - timedelta(days=period + 0.5 + k * span / max(many, 1))
            out.append({"id": f"{campaign}-{period}-{k + start}", "name": "A deal", "amount": 1000.0, "currency": "USD", "state": "open", "created": when - timedelta(days=3),
                        "accepted": when, "due": None, "closed": None, "campaign": campaign, **more})
    return out


def read(ad_rows, deal_rows, **how):
    return [Reading("google_ads", "Google Ads", "marketing", "ads", ad_rows, **{k[4:]: v for k, v in how.items() if k.startswith("ads_")}),
            Reading("hubspot", "HubSpot", "sales", "deals", deal_rows, **{k[4:]: v for k, v in how.items() if k.startswith("crm_")})]


def ranker(db=None, *, opted_in=(), on=True):
    settings = SimpleNamespace(outcome_learning_handler_enabled=on)
    made = RecommendationQualityEngine(settings)
    made._outcomes = OutcomeLearningService(settings)
    made._outcomes._client = lambda: db or FakeSupabaseDB(range_filters=True)

    async def consent(org):
        return "stamp" if org in opted_in else None

    made.opted_in = consent
    return made


def look(readings, **more):
    given = {"now": NOW, "org_id": ORG, "approved_spend": BUDGET, "deal_history": [], "training_approved": False, "revenue_history": [], "ranker": ranker(), **more}
    return asyncio.run(m.investigate_marketing_to_sales(readings, **given))


def line(out, name):
    return next(x for x in out["models"] if x["name"] == name)


def one(out, kind):
    return next(o for o in out["options"] if o["kind"] == kind)


def uneven():
    """Campaign a costs six times as much for each opportunity as b, on the same spend."""
    return read(ads(("a", 300, 3), ("b", 300, 3)), deals("a", 5) + deals("b", 30))


def even():
    return read(ads(("a", 300, 3), ("b", 300, 3)), deals("a", 15) + deals("b", 15))


def test_the_dear_campaign_is_found_and_part_of_its_budget_offered_to_the_other():
    out = look(uneven())
    a = next(c for c in out["campaigns"] if c["id"] == "a")
    assert (a["spend"], a["accepted"], a["pipeline"], a["cost_per_accepted"]) == (9000, 5, 5000, 1800)
    assert out["first"] == "move_budget" and one(out, "move_budget")["moves"] == [{"from": "a", "to": "b", "amount": 2700.0, "currency": "USD"}]
    assert one(out, "move_budget")["spend_after"] == 18_000 and one(out, "no_change")
    f = out["findings"][0]
    assert (f["relationship"], f["campaign"], f["areas"]) == ("conversions_without_sales", "a", ["marketing", "sales"]) and "a-0-0" in f["records"]
    assert out["goal"]["baseline"] == 35 and out["goal"]["target"] > 35


def test_no_real_difference_moves_nothing():
    out = look(even())
    assert (out["state"], out["first"], out["findings"], out["goal"]) == ("compared", "no_change", [], None)


def test_the_counting_rule():
    d = deals("a", 15) + deals("b", 15)
    odd = [{**d[0], "amount": 9999.0},  # The same ID again.
           {**d[0], "id": "late", "accepted": None}, {**d[0], "id": "none", "campaign": None}, {**d[0], "id": "named", "campaign": "Campaign b"},
           {**d[0], "id": "euro", "currency": "EUR"}, {**d[0], "id": "near", "campaign": "campaign B"}, {**d[0], "id": "old", "accepted": NOW - timedelta(days=30)}]
    rows = ads(("a", 300, 3), ("b", 300, 3))
    out = look(read([*rows, rows[0]], d + odd))
    got = {c["id"]: c for c in out["campaigns"]}
    assert (got["a"]["accepted"], got["a"]["pipeline"], got["b"]["accepted"], got["a"]["spend"]) == (16, 15_000, 16, 9000)
    assert "near" not in got["b"]["deal_ids"] and "old" not in got["a"]["deal_ids"] and out["unattributed"] == {"count": 1, "deal_ids": ["none"]}
    assert {x["what"]: x["count"] for x in out["left_out"]} == {"duplicate": 1, "other_currency": 1, "repeated ad day": 1}


def test_two_campaigns_with_one_name_credit_neither():
    rows = [{**x, "name": "Spring"} for x in ads(("a", 300, 3), ("b", 300, 3))]
    out = look(read(rows, deals("Spring", 12)))
    assert out["unattributed"]["count"] == 12 and out["first"] in (None, "no_change")


def test_without_an_acceptance_date_it_says_created():
    readings = uneven()
    readings[1].rows = [{k: v for k, v in d.items() if k != "accepted"} for d in readings[1].rows]
    out = look(readings)
    assert out["accepted_rule"] == "created_date" and "accepted" not in " ".join(out["text"]) and "created in the CRM" in " ".join(out["text"])


@pytest.mark.parametrize("readings, state, said", [
    (lambda: uneven()[:1], "couldnt_check", "CRM"),
    (lambda: uneven()[1:], "couldnt_check", "marketing app that shows your ads"),
    (lambda: read(uneven()[0].rows, None, crm_reason="It needs to be signed in again."), "couldnt_check", "HubSpot couldn't be read: It needs to be signed in again."),
    (lambda: read(uneven()[0].rows, uneven()[1].rows, crm_complete=False), "couldnt_check", "Only part of HubSpot"),
    (lambda: read(uneven()[0].rows, uneven()[1].rows, ads_complete=False), "couldnt_check", "Only part of Google Ads"),
    (lambda: [*uneven(), Reading("salesforce", "Salesforce", "sales", "deals", [])], "couldnt_check", "weren't added together"),
    (lambda: read([x for x in uneven()[0].rows if x["day"] > NOW - timedelta(days=10)], uneven()[1].rows), "couldnt_check", "different days"),
    (lambda: read(uneven()[0].rows, deals("a", 2) + deals("b", 5)), "too_thin", "Only 7"),
], ids=["no CRM", "no ads", "signed out", "CRM cut short", "ads cut short", "two CRMs", "other days", "few"])
def test_what_cannot_be_compared_is_said_and_nothing_is_suggested(readings, state, said):
    out = look(readings())
    assert out["state"] == state and out["first"] is None and out["options"] == [] and said in " ".join(out["text"])
    assert len(out["models"]) == 4 and all(x["state"] == "skipped" and x["why"] for x in out["models"])


def test_spend_never_goes_above_what_was_approved_or_is_spent_now():
    out = look(uneven(), approved_spend={"amount": 10_000, "currency": "USD", "days": 30})
    assert out["approved"]["over"] and out["first"] == "no_change" and [o["kind"] for o in out["options"]] == ["no_change"]
    for unknown in (None, {"amount": 10_000, "currency": "EUR", "days": 30}):
        out = look(uneven(), approved_spend=unknown)
        assert out["approved"] is None and one(out, "move_budget")["spend_after"] == 18_000 and "approved spend" in " ".join(out["text"])


def test_no_move_goes_between_currencies_or_from_a_campaign_that_just_began():
    euros = [*ads(("a", 300, 3)), *ads(("b", 300, 3), currency="EUR")]
    assert look(read(euros, uneven()[1].rows))["first"] == "no_change"
    young = [*ads(("a", 900, 3), days=12), *ads(("b", 300, 3), ("c", 300, 3))]
    out = look(read(young, deals("a", 1, before=0) + deals("b", 15) + deals("c", 15)))
    assert out["first"] == "no_change" and "Campaign a has shown ads for only part" in " ".join(out["text"])


def test_a_fall_that_only_just_began_is_seen_by_the_detector_and_by_nothing_else():
    readings = read(ads(("a", 300, 12, 2), ("b", 300, 12), ("c", 300, 12)), deals("a", 15) + deals("b", 15) + deals("c", 15))
    out = look(readings)
    assert out["first"] == "move_budget" and one(out, "move_budget")["moves"][0]["from"] == "a" and line(out, m.DETECTOR)["changed"]
    assert [(f["relationship"], f["basis"]) for f in out["findings"]] == [("recent_fall", "inferred")]
    without = look(readings, models={m.DETECTOR: "off"})
    assert without["first"] == "no_change" and line(without, m.DETECTOR)["state"] == "skipped"


def history(n=120, seed=1):
    r, out = random.Random(seed), []
    for k in range(n):
        lost = k % 2
        when = NOW - timedelta(days=300 - k)
        out.append({"entity_id": f"h{k}", "features": {"deal_stage_index": 2, "days_in_stage": 10 + 10 * lost, "deal_amount": 1000.0, "engagement_score": r.gauss(70 - 40 * lost, 8), "activity_count": 9 - 6 * lost},
                    "observed_at": when.isoformat(), "outcome_observed_at": (when + timedelta(days=5)).isoformat(), "lost": lost, "label_source": "human_reviewed"})
    return out


def scored(rows, weak):
    return [{**d, "stage_index": 2, "days_in_stage": 20 if d["campaign"] == weak else 10, "activity_count": 3 if d["campaign"] == weak else 9, "engagement_score": 30.0 if d["campaign"] == weak else 70.0} for d in rows]


def test_weaker_deals_are_seen_by_the_loss_model_once_training_is_approved():
    readings = even()
    readings[1].rows = scored(readings[1].rows, "a")
    out = look(readings, deal_history=history(), training_approved=True)
    assert out["first"] == "move_budget" and line(out, m.LOSS)["changed"] and [f["relationship"] for f in out["findings"]] == ["weaker_deals"]
    assert look(readings, deal_history=history(), training_approved=False)["first"] == "no_change"


@pytest.mark.parametrize("change, why", [
    (lambda h, d: (h[:24], d), "25 closed deals"),
    (lambda h, d: ([{**x, "label_source": "guessed"} for x in h], d), "there are 0"),
    (lambda h, d: (h, [{**d[0], "engagement_score": None}, *d[1:]]), "a gap isn't a zero"),
    (lambda h, d: ([{**h[0], "features": {**h[0]["features"], "activity_count": None}}, *h[1:]], d), "a gap isn't a zero"),
    (lambda h, d: ([{**x, "lost": x["lost"] if k < 90 else 1 - x["lost"]} for k, x in enumerate(h)], d), "no better than the average"),
], ids=["too few", "not reviewed", "open deal gap", "closed deal gap", "can't tell them apart"])
def test_the_loss_model_is_left_out_when_it_has_no_sound_basis(change, why):
    readings = even()
    closed, readings[1].rows = change(history(), scored(readings[1].rows, "a"))
    out = look(readings, deal_history=closed, training_approved=True)
    assert line(out, m.LOSS)["state"] == "skipped" and why in line(out, m.LOSS)["why"] and out["first"] == "no_change"


def test_each_workspace_gets_models_of_its_own(monkeypatch):
    from app.ml import anomaly, predictive_ops_models

    made = []
    for where, name in ((anomaly, "AnomalyDetector"), (predictive_ops_models, "DealLossScorer")):
        real = getattr(where, name)
        monkeypatch.setattr(where, name, lambda *a, real=real, **k: made.append(real(*a, **k)) or made[-1])
    readings = even()
    readings[1].rows = scored(readings[1].rows, "a")
    first = look(readings, deal_history=history(), training_approved=True)
    look(uneven(), org_id=OTHER)
    look(even(), org_id=OTHER, deal_history=history(seed=2), training_approved=True)
    assert look(readings, deal_history=history(), training_approved=True) == first
    assert len({id(x) for x in made}) == len(made) >= 6


def test_the_projection_is_the_plain_average_and_has_no_say():
    weeks = [{"week_ending": f"w{k}", "value": 1000.0 + k, "currency": "USD"} for k in range(20)]
    out = look(uneven(), revenue_history=weeks)
    assert out["projection"]["basis"] == "forecast" and abs(out["projection"]["value"] - sum(1000 + k for k in range(6, 20)) / 14) < 1e-6
    assert not line(out, m.FORECAST)["changed"] and out["options"] == look(uneven())["options"]
    assert line(look(uneven(), revenue_history=weeks[:13]), m.FORECAST)["state"] == "skipped"


def test_sources_that_cost_nothing_are_told_from_ads_this_app_does_not_list():
    grown = deals("Referrals", 25, before=3)
    out = look(read(even()[0].rows, even()[1].rows + grown))
    assert out["first"] == "partner" and [f["relationship"] for f in out["findings"]] == ["partner_growth"]
    out = look(read(even()[0].rows, even()[1].rows + [{**d, "free": False} for d in grown]))
    assert out["first"] == "no_change" and not out["findings"] and "25 opportunities come from campaigns that Google Ads shows no spend for" in " ".join(out["notes"])
    stopped = [x for x in ads(("c", 300, 3)) if x["day"] < NOW - timedelta(days=31)]  # An ad campaign of theirs that stopped.
    for name in ("c", "Campaign c"):
        out = look(read(even()[0].rows + stopped, even()[1].rows + deals(name, 25, before=5)))
        assert out["first"] == "no_change" and not out["findings"]


@pytest.mark.parametrize("new, old", [(48, 55), (50, 50), (12, 9)])
def test_free_sources_that_only_held_up_better_have_not_grown(new, old):
    out = look(read(even()[0].rows, deals("a", 20, before=60) + deals("b", 20, before=60) + deals("Referrals", new, before=old)))
    assert out["first"] == "no_change" and not out["findings"]


def test_a_campaign_that_caught_up_is_not_one_to_take_from():
    out = look(read(ads(("a", 300, 3), ("b", 300, 3)), deals("a", 16, before=2) + deals("b", 15, before=70)))
    assert out["first"] == "no_change" and not out["findings"] and out["goal"] is None and not [o for o in out["options"] if o["kind"] == "move_budget" and o["moves"][0]["from"] == "a"]


@pytest.mark.parametrize("small, to", [((3, 0), "b"), ((1, 1), "b"), ((3, 6), "c")])
def test_budget_goes_only_to_a_campaign_that_brings_opportunities(small, to):
    before, now = small
    out = look(read(ads(("a", 300, 3), ("b", 300, 3), ("c", 5, 3)), deals("a", 5) + deals("b", 30) + deals("c", now, before=before)))
    (move,) = one(out, "move_budget")["moves"]
    assert (move["from"], move["to"]) == ("a", to) and move["amount"] <= {"b": 2700, "c": 150}[to]
    alone = look(read(ads(("a", 300, 3), ("c", 5, 3)), deals("a", 12) + deals("c", 0, before=3)))
    assert alone["first"] == "no_change" and [o["kind"] for o in alone["options"]] == ["no_change"]


@pytest.mark.parametrize("small", [0, 1])
def test_a_campaign_is_not_called_costly_beside_one_that_brought_nothing(small):
    out = look(read(ads(("a", 300, 3), ("b", 5, 3)), deals("a", 15) + deals("b", small, before=8)))
    assert out["first"] == "no_change" and not out["findings"]


def test_a_goal_rests_on_the_lower_of_the_last_days_and_the_whole_period():
    out = look(read(even()[0].rows, deals("a", 5, before=5) + deals("b", 20, before=60)))
    assert out["goal"]["target"] == 25 + round(2700 * 15 / 9000)


def test_looking_fine_counts_the_same_days_it_shows():
    rows = [{**x, "conversions": 40 if x["id"] == "a" and x["day"] < NOW - timedelta(days=30) else x["conversions"]} for x in ads(("a", 300, 0.2), ("b", 300, 4))]
    assert "look fine" not in " ".join(look(read(rows, uneven()[1].rows))["text"])


def test_conversions_an_ads_app_took_back_do_not_stop_it():
    rows = [{**x, "conversions": -2 if x["id"] == "a" and x["day"] > NOW - timedelta(days=7) else x["conversions"]} for x in even()[0].rows]
    out = look(read(rows, even()[1].rows))
    assert out["state"] == "compared" and out["findings"][0]["relationship"] == "recent_fall"


def test_the_plain_rules_stand_a_week_without_any_conversion():
    plain = {m.DETECTOR: "plain", m.LOSS: "plain", m.FORECAST: "plain"}
    rows = [{**x, "conversions": 0 if x["id"] == "a" and x["day"] > NOW - timedelta(days=7) else x["conversions"]} for x in even()[0].rows]
    assert look(read(rows, even()[1].rows), models=plain)["findings"][0]["relationship"] == "recent_fall"


def test_changing_nothing_says_why_and_calls_it_chance_only_where_it_is():
    last = lambda out: [t for t in out["text"] if t.startswith("Put first: change nothing.")]  # noqa: E731
    assert "chance" in last(look(read(*[r.rows for r in even()])))[0]
    alone = look(read(ads(("a", 300, 3)), deals("a", 20)))
    euros = look(read(ads(("a", 300, 3)) + ads(("b", 300, 3), currency="EUR"), deals("a", 20) + deals("b", 20)))
    assert "fewer than two campaigns" in last(alone)[0] and "fewer than two campaigns" in last(euros)[0]
    small = look(read(ads(("a", 900, 3), ("b", 100, 3), ("c", 100, 3), ("d", 100, 3)), deals("a", 4) + deals("b", 4) + deals("c", 4) + deals("d", 4)))
    assert small["findings"] and "isn't enough by itself" in last(small)[0]


def test_a_wide_gap_that_is_not_acted_on_is_not_called_chance():
    wide = look(read(ads(("a", 3000, 3), ("b", 100, 3)), deals("a", 30) + deals("b", 4)), approved_spend=None)
    assert wide["first"] == "no_change" and "too few opportunities to compare with" in " ".join(wide["text"]) and "chance" not in " ".join(wide["text"])


def test_nothing_looks_fine_in_ads_without_conversions():
    out = look(read(ads(("a", 300, 0), ("b", 300, 0)), uneven()[1].rows))
    assert out["findings"][0]["relationship"] == "spend_without_sales" and "look fine" not in " ".join(out["text"])


def test_a_recent_fall_only_says_when_the_opportunities_came_if_it_is_so():
    rows = ads(("a", 300, 12, 2), ("b", 300, 12), ("c", 300, 12))
    others = deals("b", 15) + deals("c", 15)
    said = look(read(rows, deals("a", 15) + others))["findings"][0]
    assert "of its 15 opportunities accepted by sales in the last 30 days came before that" in said["text"] and len(said["records"]) == 16
    assert "came before that" not in look(read(rows, deals("a", 15, span=6) + others))["findings"][0]["text"]


def past(db, kind, state, n=8, *, org=ORG, verified=True, days=5):
    """Play results as they are recorded when a run ends, then taken through the real learning step."""
    made = ranker(db, opted_in=(ORG, OTHER))
    for k in range(n):
        db.tables.setdefault("intelligence_outcome_events", []).append(
            {"id": f"result-{org}-{kind}-{state}-{k}", "org_id": org, "workflow_run_id": f"run-{org}-{kind}-{k}", "outcome_event": "play_business_result",
             "metadata": {"verification_state": state, "verified": verified, "play_key": f"marketing_to_sales_{kind}", "source_of_record": "hubspot"}})
        asyncio.run(made.learn_from_run_outcome(db, org_id=org, run_id=f"run-{org}-{kind}-{k}", play_key=f"marketing_to_sales_{kind}", department="marketing"))
    for row in db.tables["intelligence_outcome_events"]:
        row["created_at"] = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def test_a_later_choice_changes_only_once_earlier_ones_were_checked_at_their_source():
    before = look(uneven())
    assert before["first"] == "move_budget"
    db = FakeSupabaseDB(range_filters=True)
    past(db, "move_budget", "VERIFIED FAILURE")
    after = look(uneven(), ranker=ranker(db, opted_in=(ORG,)))
    assert after["first"] == "no_change" and line(after, m.RANKER) == {**line(after, m.RANKER), "state": "used", "changed": True}
    assert after["options"] == before["options"] and "Earlier results here" in " ".join(after["text"])  # The evidence itself is as it was.


def finished(db, n, play_key, *, deals_now, read=True):
    """A finished run with a change to each deal, marked approved, recorded, measured again at its source a day later, and learned from: each by the code that does it."""
    made = ranker(db, opted_in=(ORG,))
    started = datetime.now(timezone.utc) - timedelta(days=3)
    for k in range(n):
        run, ids = f"run-{k}", [str(900 + k + 100 * i) for i in range(len(deals_now))]
        db.tables.setdefault("workflow_runs", []).append({"id": run, "org_id": ORG, "status": "completed", "parameters": {"play": {"key": play_key, "version": "1"}}, "definition_snapshot": {}})
        ended = ExecutionOutcomeEvent(org_id=ORG, status="completed", source="workflow", run_id=run, workflow_id="wf-1", approval_status="approved",
                                      metadata={"connector_output_refs": [{"success": True, "invoke_action": "hubspot.deals.update", "deal_id": deal} for deal in ids]})
        assert _record_play_actioned_result(db, ended, "completed", started.isoformat())
        did = [r for r in db.tables["intelligence_outcome_events"] if r.get("workflow_run_id") == run]
        assert len(did) == len(ids) and all(r["metadata"]["verification_state"] == "ACTIONED" and r["metadata"]["play_key"] == play_key for r in did)
        told = {deal: {"evidence": {"stage_outcome": now, "amount": 500, "currency": "USD", "createdate": ago(20), "closedate": ago(1)}} for deal, now in zip(ids, deals_now)}
        for row in did:
            row["created_at"] = started.isoformat()
            measure_actioned_row(db, ORG, row, now=datetime.now(timezone.utc), reader=lambda recipe, asked, _w, t=told: {"current": t[asked] if read else None})
        asyncio.run(made.learn_from_run_outcome(db, org_id=ORG, run_id=run, play_key=play_key, department="marketing"))
    return [r for r in db.tables["intelligence_outcome_events"] if r["outcome_event"] == "play_business_result"]


def ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def test_an_approved_option_checked_at_its_source_changes_the_next_choice_and_an_unchecked_one_does_not():
    before = look(uneven())
    chosen = one(before, "move_budget")
    assert before["first"] == "move_budget"

    def after(n, **how):
        db = FakeSupabaseDB(range_filters=True)
        results = finished(db, n, chosen["play_key"], **how)
        return look(uneven(), ranker=ranker(db, opted_in=(ORG,))), results

    now, results = after(5, deals_now=["lost"])
    checked = [r for r in results if r["metadata"]["verified"]]
    assert len(checked) == 15 and {r["metadata"]["verification_state"] for r in checked} == {"VERIFIED FAILURE"}
    assert {(s["system"], s["record_type"], s["record_id"]) for r in checked for s in r["metadata"]["source_records"]} == {("hubspot", "deal", str(900 + k)) for k in range(5)}
    assert now["first"] == "no_change" and line(now, m.RANKER)["changed"] is True and now["options"] == before["options"]
    assert any("Earlier results here count against" in t for t in now["text"])
    # Measured three ways, four lost deals are still four results: too few.
    for n, how in ((4, {"deals_now": ["lost"]}), (5, {"deals_now": ["lost"], "read": False})):
        same, results = after(n, **how)
        assert (same["first"], line(same, m.RANKER)["state"]) == ("move_budget", "skipped"), how
        assert any(r["metadata"]["verified"] for r in results) is how.get("read", True)


@pytest.mark.parametrize("deals_now, score", [(["won", "lost"], 0.0), (["lost", "won"], 0.0), (["open", "lost"], 0.0), (["lost", "won", "open"], 1.0), (["won", "open", "lost"], 1.0), (["lost"], 0.0), (["won"], 1.0)])
def test_a_run_is_one_result_whichever_of_its_checks_was_written_first(deals_now, score):
    for turned in (False, True):
        db = FakeSupabaseDB(range_filters=True)
        finished(db, 5, "marketing_to_sales_move_budget", deals_now=deals_now)
        if turned:
            db.tables["intelligence_outcome_events"].reverse()
        told = asyncio.run(ranker(db, opted_in=(ORG,))._outcomes.calculate_outcome_score(ORG, "recommendation", "play:marketing_to_sales_move_budget", 90, proven_only=True))
        assert (told["score"], told["events_count"]) == (score, 5)


@pytest.mark.parametrize("how", ["not verified", "only reported", "approved", "another workspace", "no consent", "withdrawn", "too few", "too old", "learning off", "ranker off"])
def test_nothing_else_changes_a_later_choice(how):
    db = FakeSupabaseDB(range_filters=True)
    past(db, "move_budget", "ACTIONED" if how == "not verified" else "VERIFIED FAILURE", verified=how != "only reported", n=4 if how == "too few" else 8,
         org=OTHER if how == "another workspace" else ORG, days=100 if how == "too old" else 5)
    learned = [r for r in db.tables["intelligence_outcome_events"] if r.get("task_type") == "play_business_result"]
    assert bool(learned) is (how not in ("not verified", "only reported"))
    for row in learned:
        if how == "withdrawn":
            row["metadata"]["withdrawn_at"] = NOW.isoformat()
        if how == "approved":
            row |= {"outcome_event": "recommendation_rejected", "task_type": "manual", "metadata": {}}
    out = look(uneven(), ranker=ranker(db, opted_in=() if how == "no consent" else (ORG,), on=how != "learning off"), models={m.RANKER: "off"} if how == "ranker off" else None)
    assert (out["first"], out["options"]) == ("move_budget", look(uneven())["options"]) and line(out, m.RANKER)["state"] == "skipped"


def test_the_same_records_give_the_same_answer_and_are_left_as_they_were():
    readings = uneven()
    kept = [list(map(dict, r.rows)) for r in readings]
    assert look(readings) == look(readings) and [r.rows for r in readings] == kept


def hubspot_deal(n, campaign, days, now):
    at = (now - timedelta(days=days)).isoformat()
    source = {"hs_analytics_source": "PAID_SEARCH", "hs_analytics_source_data_1": campaign} if campaign else {"hs_analytics_source": "OFFLINE"}
    return {"id": str(n), "properties": {"dealname": f"Deal {n}", "amount": "1000", "deal_currency_code": "USD", "closedate": (now + timedelta(days=20)).isoformat(), "createdate": at,
                                         "hs_is_closed": "false", "hs_is_closed_won": "false", **source}}


@pytest.fixture
def briefed(monkeypatch):
    """The whole briefing as the worker makes it, with only the apps' own answers stood in for."""
    from app.services import intelligence_overview_sweep_worker as worker

    now = datetime.now(timezone.utc)

    def go(answers):
        provider = apps.Provider(monkeypatch, answers)
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", lambda ctx, action, params, **_k: _asked(ctx, action, params))
        monkeypatch.setattr(apps.reads, "get_connector", lambda _c, org, connector, **_k: {"id": connector, "org_id": org})
        monkeypatch.setattr(worker, "load_connected_connectors", lambda *_a: [{"id": f"c-{a}", "vendor": a, "label": a, "executable": True} for a in answers])

        async def no(*_a, **_k):
            return False

        monkeypatch.setattr("app.ml.training_consent.training_is_approved", no)
        monkeypatch.setattr(RecommendationQualityEngine, "opted_in", no)
        return worker.briefing_for_org(apps.Db(intelligence_overview_sweeps=[]), SimpleNamespace(outcome_learning_handler_enabled=False), ORG, "s1"), provider.asked

    def _asked(ctx, action, params):
        try:
            return apps.tool_service._TOOL_REGISTRY[action](ctx, params)
        except apps.ToolError as exc:
            return apps.NormalizedResult(success=False, action=action, error_code=exc.code, error_message=str(exc))

    def ad(name, day, cost=300):
        return {"customer": {"currencyCode": "USD"}, "campaign": {"id": name, "name": f"{name} ads"}, "segments": {"date": (now - timedelta(days=day)).strftime("%Y-%m-%d")},
                "metrics": {"costMicros": str(cost * 1_000_000), "clicks": "100", "conversions": 3}}

    go.ads = [ad(name, d) for name in ("dear", "good") for d in range(59)]
    go.deals = [hubspot_deal(f"{name}{p}{k}", f"{name} ads", p + 0.5 + k * 29 / n, now) for name, n in (("dear", 5), ("good", 30)) for p in (0, 30) for k in range(n)] + [hubspot_deal(f"x{k}", None, 3, now) for k in range(2)]
    go.now = now
    return go


def test_the_briefing_shows_it_with_its_records_and_a_goal_to_approve(briefed):
    brief, asked = briefed({"google_ads": briefed.ads, "hubspot": apps.hubspot(*briefed.deals)})
    (f,) = [f for f in brief["findings"] if f["id"].startswith("google_ads:") and "sales" in f["areas"]]
    assert f["id"] == "google_ads:conversions_without_sales" and f["sources"] == ["Google Ads", "HubSpot"] and f["record_count"] == 5 and f["records_label"] == "5 opportunities"
    assert f["title"] == "dear ads looks fine in Google Ads, but brings fewer opportunities for the money"
    assert "We don't know the approved spend in this currency, so no move goes above what is spent now." in brief["limits"]
    assert "2 opportunities have no campaign we can tell, so they are not credited to any." in brief["limits"]
    goal = next(r for r in brief["recommendations"] if r["finding_id"] == f["id"])["goal"]
    assert goal["baseline"] == 35 and goal["target"] > 35 and goal["needs"] == ["Google Ads", "HubSpot"] and "created in the CRM" in goal["metric"]
    assert len(brief["marketing_to_sales"]["models"]) == 4 and "approved" in f["detail"] + f["why"] + " ".join(brief["marketing_to_sales"]["text"])
    wanted = next(k for app, k in asked if app == "hubspot")
    filters = {x["filters"][0]["propertyName"]: x["filters"][0] for x in wanted["filter_groups"]}
    assert set(filters) == {"hs_is_closed", "closedate", "createdate"}
    days = (briefed.now.date() - datetime.fromtimestamp(int(filters["createdate"]["value"]) / 1000, timezone.utc).date()).days
    assert filters["createdate"]["operator"] == "GTE" and days == 60, filters  # Both periods it compares.


def test_a_goal_that_rests_on_a_fall_says_so_whichever_finding_carries_it(briefed):
    week = {(briefed.now - timedelta(days=d)).strftime("%Y-%m-%d") for d in range(7)}
    fallen = [{**x, "metrics": {**x["metrics"], "conversions": (2 if x["segments"]["date"] in week else 20) if x["campaign"]["id"] == "dear" else 20}} for x in briefed.ads]
    brief, _ = briefed({"google_ads": fallen, "hubspot": apps.hubspot(*briefed.deals)})
    found = {f["id"].split(":")[1]: f for f in brief["findings"] if f["id"].startswith("google_ads:") and "sales" in f["areas"]}
    assert "recent_fall" in found and len(found) == 2, found.keys()
    (carries,) = [f for f in found.values() if "keeps the total the same" in f["why"]]
    assert carries["id"] != "google_ads:recent_fall" and "The goal assumes the fall lasts." in carries["why"]


def test_an_app_removed_since_takes_the_comparison_with_it(briefed):
    brief, _ = briefed({"google_ads": briefed.ads, "hubspot": apps.hubspot(*briefed.deals)})
    assert "marketing_to_sales" in without_removed_apps(brief, {"c-google_ads", "c-hubspot"})
    for left in ({"c-google_ads"}, {"c-hubspot"}):
        kept = without_removed_apps(brief, left)
        assert "marketing_to_sales" not in kept and not [f for f in kept["findings"] if "dear" in str(f)] and not [x for x in kept["limits"] if "campaign" in x or "spend" in x]


def test_what_could_not_be_compared_is_a_limit_and_one_app_alone_is_not(briefed):
    brief, _ = briefed({"google_ads": briefed.ads, "hubspot": "auth_failed"})
    assert "HubSpot couldn't be read: It needs to be signed in again." in brief["limits"]
    assert brief["marketing_to_sales"]["state"] == "couldnt_check"
    assert "marketing_to_sales" not in briefed({"google_ads": briefed.ads})[0]


def test_a_comparison_that_breaks_leaves_the_rest_of_the_briefing(briefed, monkeypatch):
    from app.services import business_assessment

    def broken(*_a, **_k):
        raise RuntimeError("no")

    for where, name in ((m, "investigate_marketing_to_sales"), (business_assessment, "_campaigns")):
        with monkeypatch.context() as patch:
            patch.setattr(where, name, broken)
            brief, _ = briefed({"google_ads": briefed.ads, "hubspot": apps.hubspot(*briefed.deals)})
        assert brief["metrics"] and "couldn't be compared this time" in " ".join(brief["limits"])


def test_where_a_deal_came_from_is_what_the_crm_recorded():
    def came(**p):
        row = apps.reads._hubspot({"id": "1", "properties": {"hs_is_closed": "false", **p}})
        return row["campaign"], row["free"]

    assert came(hs_analytics_source="PAID_SEARCH", hs_analytics_source_data_1="Brand") == ("Brand", False)
    assert came(hs_analytics_source="PAID_SOCIAL", hs_analytics_source_data_1="Facebook", hs_analytics_source_data_2="Spring") == ("Spring", False)
    assert came(hs_analytics_source="REFERRALS") == ("Referrals", True)
    assert came(hs_analytics_source="OFFLINE") == came() == (None, False)


def test_salesforce_is_asked_for_what_was_created_in_both_periods(monkeypatch):
    asked = []
    apps.company(monkeypatch, {"salesforce": lambda a: asked.append(a["q"]) or apps.salesforce({**apps.sf(1, 10, None), "CreatedDate": apps.ago(3)})})
    since = (datetime.fromisoformat(apps.ago(0)) - timedelta(days=60)).strftime("%Y-%m-%d")
    assert any(f"OR CreatedDate >= {since}T00:00:00Z" in q for q in asked), asked


@pytest.mark.parametrize("hidden, campaign, currency", [(("CurrencyIsoCode",), "Brand", ""), (("Campaign",), None, "USD"), (("Campaign", "CurrencyIsoCode"), None, "")])
def test_salesforce_fields_an_account_hides_do_not_lose_its_deals(monkeypatch, hidden, campaign, currency):
    def answer(asked):
        if any(h in asked["q"] for h in hidden):
            raise apps.SalesforceAPIError("INVALID_FIELD: no such column")
        row = {**apps.sf(1, 10, None), "CreatedDate": apps.ago(3)}
        return apps.salesforce({**row, **({"Campaign": {"Name": "Brand", "Type": "Advertisement"}} if "Campaign" in asked["q"] else {}), **({"CurrencyIsoCode": "USD"} if "CurrencyIsoCode" in asked["q"] else {})})

    kept = []
    real = apps.assess
    monkeypatch.setattr(apps, "assess", lambda readings, **k: kept.append(readings) or real(readings, **k))
    apps.company(monkeypatch, {"salesforce": answer})
    (row,) = kept[0][0].rows
    assert (row["campaign"], row["currency"], row["amount"]) == (campaign, currency, 10)


def test_ad_spend_in_two_currencies_is_never_added(monkeypatch):
    brief, _ = apps.company(monkeypatch, {"google_ads": [apps.ad("A", 5, 90, 10, 1), apps.ad("B", 5, 40, 10, 2, "EUR")]})
    spend = apps.figure(brief, "google_ads:ad_spend")
    assert (spend["value"], spend["currency"]) == (90, "USD") and "Left out: what was spent in EUR" in spend["meaning"]
    assert apps.figure(brief, "google_ads:clicks")["value"] == 20
