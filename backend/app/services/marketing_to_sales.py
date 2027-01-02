"""Which campaigns bring opportunities that sales accepts, and whether to move budget, work with partners or change nothing.

Part of Analyze my business. It counts by one fixed rule, then asks the models Gravitre already has what the counts can't show:
a campaign that stopped converting only lately, deals less likely to hold, and what worked when it was tried here before.
Each is recorded as used, with whether it changed the choice, or as left out and why. Nothing is carried out.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from math import exp, log, prod, sqrt
from statistics import mean
from typing import Any

from app.services.business_assessment import WINDOW_DAYS, Reading, count, money

DETECTOR, LOSS, FORECAST, RANKER = "workflow_anomaly_detector", "deal_loss_scorer", "revenue_forecaster", "recommendation_ranker"
STEP = 0.30  # Of what the campaign it is taken from spent in the window.
MIN_ACCEPTED = 10  # Fewer, in all campaigns together, says little about any of them.
MIN_TO_GIVE = 5  # Opportunities a campaign brought in the window before more budget goes to it.
MIN_GAP = log(1.25)  # How much less a campaign must bring for the same money, all evidence taken together.
SURE = {"accepted": 2.5, "fall": 2.5, "hold": 2.0, "partner": 2.0}  # Standard errors before it counts as more than chance.
RECENT_DAYS = 7
LOSS_FIELDS = {"deal_stage_index": "stage_index", "days_in_stage": "days_in_stage", "deal_amount": "amount",
               "engagement_score": "engagement_score", "activity_count": "activity_count"}
PLAY = "marketing_to_sales_"


class _Campaign:
    def __init__(self, row: dict[str, Any]) -> None:
        self.id, self.name, self.currency = row["id"], row.get("name") or f"Campaign {row['id']}", row.get("currency")
        self.days: list[dict[str, Any]] = []  # Both periods.
        self.deals: list[dict[str, Any]] = []
        self.spend = self.clicks = self.conversions = 0
        self.now: list[dict[str, Any]] = []  # Accepted in the window.

    def shown(self, comparable: bool) -> dict[str, Any]:
        same = [d["amount"] for d in self.now if d.get("amount") is not None and d.get("currency") == self.currency]
        return {"id": self.id, "name": self.name, "currency": self.currency, "spend": round(self.spend, 2), "clicks": self.clicks,
                "conversions": self.conversions, "accepted": len(self.now), "pipeline": round(sum(same), 2),
                "cost_per_accepted": round(self.spend / len(self.now), 2) if self.now and comparable else None,
                "deal_ids": sorted(d["id"] for d in self.now)}


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _at(d: dict[str, Any]) -> datetime | None:
    """When sales accepted it, or when it was created where the CRM has no such date."""
    return d.get("accepted") if "accepted" in d else d.get("created")


def _nothing(state: str, why: list[str], models: list[dict[str, Any]], rule: str = "accepted_date", **more: Any) -> dict[str, Any]:
    return {"state": state, "accepted_rule": rule, "campaigns": [], "unattributed": {"count": 0, "deal_ids": []}, "left_out": [], "approved": None,
            "options": [], "first": None, "findings": [], "models": models, "projection": None, "goal": None, "text": why, **more}


def stopped(why: str) -> dict[str, Any]:
    return _nothing("couldnt_check", [why], [{"name": n, "state": "skipped", "why": "The comparison didn't finish.", "changed": False} for n in (DETECTOR, LOSS, FORECAST, RANKER)])


def plain_break(rows: list[dict[str, Any]], now: datetime) -> float:
    """What is left of a campaign's earlier rate when it fell by half or more in a week, else 1."""
    def rate(some: list[dict[str, Any]]) -> float | None:
        clicks = sum(x.get("clicks") or 0 for x in some)
        return max(sum(x.get("conversions") or 0 for x in some), 0.5) / clicks if clicks else None  # None at all is a fall too, and still leaves a rate.

    new = rate([x for x in rows if (now - x["day"]).days < RECENT_DAYS])
    old = rate([x for x in rows if RECENT_DAYS <= (now - x["day"]).days < WINDOW_DAYS])
    return new / old if new is not None and old and new / old < 0.5 else 1.0


def plain_loss(history: list[dict[str, Any]]) -> Callable[[dict[str, Any]], float]:
    """Closed deals split at the middle engagement score, and the share of each half that was lost."""
    scores = sorted(h["features"]["engagement_score"] for h in history)
    middle = scores[len(scores) // 2]
    every = mean(h["lost"] for h in history)
    low, high = (mean(x) if x else every for x in ([h["lost"] for h in history if (h["features"]["engagement_score"] < middle) is side] for side in (True, False)))
    return lambda features: low if features["engagement_score"] < middle else high


async def _falls(campaigns: list[_Campaign], now: datetime, mode: str) -> tuple[dict[str, tuple[float, float]], dict[str, Any]]:
    """Campaigns whose clicks lately convert far less than their own before: what is left of the rate, and how sure that is."""
    line = {"name": DETECTOR, "state": "skipped", "why": "Left out of this comparison.", "changed": False}
    if mode == "off":
        return {}, line
    if mode == "plain":
        return {c.id: (left, SURE["fall"]) for c in campaigns if (left := plain_break(c.days, now)) < 1}, {**line, "state": "used", "why": "A fall by half in a week."}
    usual: list[dict[str, float]] = []
    latest: dict[str, tuple[dict[str, float], float, float]] = {}
    for c in campaigns:
        by_day = {(now - x["day"]).days: x for x in c.days}

        def week(first: int, by_day: dict[int, dict[str, Any]] = by_day) -> tuple[float, float]:
            some = [by_day[d] for d in range(first, first + RECENT_DAYS) if d in by_day]
            return max(sum(x.get("conversions") or 0 for x in some), 0), sum(  # An ads app can take conversions back.
                x.get("clicks") or 0 for x in some)

        weeks = [week(first) for first in range(RECENT_DAYS, max(by_day, default=0) - RECENT_DAYS + 2)]
        won, clicks = sum(x.get("conversions") or 0 for d, x in by_day.items() if d >= RECENT_DAYS), sum(x.get("clicks") or 0 for d, x in by_day.items() if d >= RECENT_DAYS)
        new, seen = week(0)
        if not weeks or not clicks or not seen or won < 10:
            continue
        rate = won / clicks
        # Against its own usual rate, and in steps of what chance alone would do, so small and large campaigns compare.
        step = lambda made, of: {"rate": (made / of - rate) / sqrt(rate / of)}  # noqa: E731
        usual += [step(made, of) for made, of in weeks if of]
        latest[c.id] = (step(new, seen), (new + 0.5) / seen / rate, sqrt(1 / (new + 0.5) + 1 / won))
    if len(usual) < 30:
        return {}, {**line, "why": "There are too few earlier days to know what is usual."}
    from app.ml.anomaly import AnomalyDetector

    # Its method for values never seen before: the other one can't tell a deep fall from the lowest usual week.
    detector = AnomalyDetector(algorithm="lof", contamination=0.02)  # Its own for this workspace, and forgotten afterwards.
    await detector.train(usual)
    odd, _ = await detector.predict([latest[i][0] for i in latest])
    found = {i: (left, -log(left) / error) for (i, (_, left, error)), strange in zip(latest.items(), odd) if strange and left < 0.75}
    return found, {**line, "state": "used", "why": "It compared each campaign's last week with its own earlier weeks."}


def _rescaled(likely: dict[str, list[float]], told: list[float], known: list[dict[str, Any]]) -> dict[str, list[float]]:
    """Chances stay near the middle, so averaged they understate how far campaigns differ.

    What the same chances averaged over deals that did hold, and over those that were lost, says by how much.
    """
    won, lost = ([p for p, h in zip(told, known) if h["lost"] == side] for side in (0, 1))
    apart = mean(won) - mean(lost) if won and lost else 0.0
    if apart <= 0.05:
        return {}
    return {i: [(p - mean(lost)) / apart for p in some] for i, some in likely.items()}


async def _holds(deals: dict[str, list[dict[str, Any]]], history: list[dict[str, Any]], approved: bool, mode: str, settings: Any) -> tuple[dict[str, list[float]], dict[str, Any]]:
    """For each campaign, how likely each of its open deals is to hold."""
    line = {"name": LOSS, "state": "skipped", "why": "Left out of this comparison.", "changed": False}
    if mode == "off":
        return {}, line
    if not approved:
        return {}, {**line, "why": "Nobody here has approved learning from your closed deals."}
    from app.ml.predictive_ops_models import MIN_DEAL_LOSS_LABELS, DealLossScorer

    known = [h for h in history if h.get("label_source") == "human_reviewed" and h.get("lost") in (0, 1)]
    if len(known) < MIN_DEAL_LOSS_LABELS:
        return {}, {**line, "why": f"It needs {MIN_DEAL_LOSS_LABELS} closed deals someone has checked, and there are {len(known)}."}
    rows = {i: [{field: d.get(here) for field, here in LOSS_FIELDS.items()} for d in some] for i, some in deals.items()}
    if not any(rows.values()) or any(v is None for some in rows.values() for row in some for v in row.values()) or any(h["features"].get(f) is None for h in known for f in LOSS_FIELDS):
        return {}, {**line, "why": "Some deals don't record everything it needs, and a gap isn't a zero."}
    if mode == "plain":
        lost = plain_loss(known)
        return _rescaled({i: [1 - lost(row) for row in some] for i, some in rows.items()}, [1 - lost(h["features"]) for h in known], known), {**line, "state": "used", "why": "How often deals like these were lost before."}
    from app.ml.bound_risk_training import risk_training_rows

    scorer = DealLossScorer()  # Its own for this workspace, and forgotten afterwards.
    try:
        features, labels, parts = risk_training_rows([
            {"input": {"entity_id": h["entity_id"], "observed_at": h["observed_at"], "outcome_observed_at": h["outcome_observed_at"], "features": h["features"]}, "expected_output": str(h["lost"])}
            for h in known], include_split=True)
        await scorer.train(features, labels, **parts)
    except (ValueError, TypeError, KeyError):
        return {}, {**line, "why": "On your newest closed deals it did no better than the average, so it isn't used."}

    async def held(some: list[dict[str, Any]]) -> list[float]:
        out: list[float] = []
        for start in range(0, len(some), 100):
            told, _ = await scorer.predict(some[start:start + 100], settings=settings)
            out += [1 - t["loss_probability"] for t in told]
        return out

    likely = {i: await held(some) for i, some in rows.items()}
    return _rescaled(likely, await held([h["features"] for h in known]), known), {**line, "state": "used", "why": "It compared open deals with your closed ones."}


async def _projection(history: list[dict[str, Any]], mode: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    line = {"name": FORECAST, "state": "skipped", "why": "Left out of this comparison.", "changed": False}
    if mode == "off":
        return None, line
    from app.ml.revenue_forecasting import RevenueForecaster

    currencies = {h.get("currency") for h in history}
    if len(history) < RevenueForecaster.MIN_HISTORY_POINTS or len(currencies) != 1:
        return None, {**line, "why": f"It needs {RevenueForecaster.MIN_HISTORY_POINTS} weeks of revenue in one currency."}
    values = [float(h["value"]) for h in history]
    if mode == "plain":
        value = mean(values[-RevenueForecaster.MIN_HISTORY_POINTS:])
    else:
        forecaster = RevenueForecaster()
        await forecaster.train(None, time_series=[{"value": v} for v in values], metric_name="won revenue")
        value = (await forecaster.predict_structured(horizon_days=28))["predicted_values"][0]
    return ({"basis": "forecast", "value": value, "unit": "a week", "currency": currencies.pop(), "weeks": len(values)},
            {**line, "state": "used", "why": "It gives the usual week as a projection. It has no say in the choice."})


def _sides(campaigns: list[_Campaign], falls: dict[str, tuple[float, float]], holds: dict[str, list[float]]) -> dict[str, Any] | None:
    """The campaign to take from, the one to give to, and the reasons. None when no move makes sense.

    Every solid sign is kept in ``signs``, also of a campaign no move starts from.
    """
    if len(campaigns) < 2:
        return None
    spend = {c.id: sum(x.get("amount") or 0 for x in c.days) for c in campaigns}
    campaigns = [c for c in campaigns if spend[c.id] > 0]
    weaker: dict[str, tuple[float, float]] = {}
    if all(len(holds.get(c.id, [])) >= 5 for c in campaigns):
        for c in campaigns:
            mine, others = holds[c.id], [p for o in campaigns if o is not c for p in holds[o.id]]
            spread = lambda xs: sum((x - mean(xs)) ** 2 for x in xs) / (len(xs) - 1) / len(xs)  # noqa: E731
            error = sqrt(spread(mine) + spread(others)) or 1e-9
            if (sure := (mean(others) - mean(mine)) / error) >= SURE["hold"]:
                weaker[c.id] = (min(1.0, max(mean(mine), 0.05) / max(mean(others), 0.05)), sure)
    worth = {c.id: (len(c.deals) + 0.5) / spend[c.id] * falls.get(c.id, (1.0,))[0] * weaker.get(c.id, (1.0,))[0] for c in campaigns}
    best: dict[str, Any] | None = None
    signs: list[tuple[_Campaign, str]] = []
    held: str | None = None  # Why a gap too wide for chance still isn't acted on.
    for c in campaigns:
        others = [o for o in campaigns if o is not c]
        if not others:
            return None
        mine, theirs = len(c.deals) + 0.5, sum(len(o.deals) for o in others) + 0.5
        gap = log(theirs / sum(spend[o.id] for o in others) / (mine / spend[c.id]))
        sure = {"accepted": gap / sqrt(1 / mine + 1 / theirs), "fall": falls.get(c.id, (1, 0))[1], "hold": weaker.get(c.id, (1, 0))[1]}
        # What the last period alone says. A campaign that has caught up since isn't one to take from.
        lately = lambda one: len(one.now) / one.spend * prod(found[one.id][0] for k, found in (("fall", falls), ("hold", weaker)) if one.id in found and found[one.id][1] >= SURE[k])  # noqa: E731
        fit = [o for o in others if len(o.now) >= MIN_TO_GIVE and worth[o.id] > worth[c.id] and lately(o) > lately(c)]
        to = max(fit, key=lambda o: (worth[o.id], o.id)) if fit else None
        brought = sum(len(o.now) for o in others)
        wide = gap >= MIN_GAP and sure["accepted"] >= SURE["accepted"]
        if brought < MIN_TO_GIVE or brought / sum(o.spend for o in others) < exp(MIN_GAP) * len(c.now) / c.spend:
            sure["accepted"] = min(sure["accepted"], SURE["accepted"] - 0.5)
        against = log(sum(worth[o.id] * spend[o.id] for o in others) / sum(spend[o.id] for o in others) / worth[c.id])
        whole = log(worth[to.id] / worth[c.id]) if to else against
        reasons = [k for k, v in sure.items() if v >= SURE[k]] if whole >= MIN_GAP else []
        score = max(v - SURE[k] for k, v in sure.items()) if whole >= MIN_GAP else -2.0
        signs += [(c, k) for k in reasons]
        if wide and "accepted" not in reasons:
            held = ("The other campaigns brought too few opportunities to compare with." if brought < MIN_TO_GIVE
                    else f"The difference between campaigns over {2 * WINDOW_DAYS} days is small or gone in the last {WINDOW_DAYS}." if sure["accepted"] < SURE["accepted"]
                    else "One campaign costs more for each opportunity, but another shows a recent fall or weaker deals.")
        if to is None:
            continue
        made = {"from": c, "to": to, "reasons": reasons, "score": score, "gap": whole, "sure": sure, "more": min(worth[to.id] - worth[c.id], lately(to) - lately(c)), "left": falls.get(c.id, (1.0,))[0], "hold": weaker.get(c.id, (1.0,))[0]}
        if best is None or (bool(reasons), whole if reasons else score) > (bool(best["reasons"]), best["gap"] if best["reasons"] else best["score"]):
            best = made
    if not best and not signs and not held:
        return None
    best = best or {"from": None, "to": None}
    return {**best, "signs": sorted(signs, key=lambda one: one[0] is not best["from"]), "left_by": {i: f[0] for i, f in falls.items()}, "held": held}


def _confidence(score: float) -> float:
    """Of an option, against 0.5 for changing nothing. 0.5 is where the evidence is just more than chance.

    At most 0.7, so that an option that failed every time it was tried here comes after changing nothing.
    """
    return round(min(0.7, max(0.3, 0.5 + 0.1 * score + (0.01 if score >= 0 else -0.01))), 3)


async def investigate_marketing_to_sales(
    readings: list[Reading], *, now: datetime, org_id: str, approved_spend: dict[str, Any] | None, deal_history: list[dict[str, Any]],
    training_approved: bool, revenue_history: list[dict[str, Any]], ranker: Any, models: dict[str, str] | None = None,
) -> dict[str, Any]:
    modes = {name: (models or {}).get(name, "on") for name in (DETECTOR, LOSS, FORECAST, RANKER)}
    projection, forecast_line = await _projection(revenue_history, modes[FORECAST])
    unasked = [{"name": n, "state": "skipped", "why": "There was nothing to compare, so it wasn't asked.", "changed": False} for n in (DETECTOR, LOSS, RANKER)]
    idle = [*unasked[:2], forecast_line, unasked[2]]
    ads_read, deals_read = ([r for r in readings if r.kind == kind] for kind in ("ads", "deals"))
    missing = []
    for what, some in (("a marketing app that shows your ads", ads_read), ("a CRM", deals_read)):
        if not some:
            missing.append(f"This needs {what}, and none is connected.")
        missing += [f"{r.label} couldn't be read{': ' + r.reason if r.reason else '.'}" for r in some if r.rows is None]
        missing += [f"Only part of {r.label} was read, so its campaigns can't be compared fairly." for r in some if r.rows is not None and not r.complete]
        if len(some) > 1:
            missing.append(f"{_listed([r.label for r in some])} may hold the same records, so they weren't added together.")
    if missing:
        return _nothing("couldnt_check", missing, idle, projection=projection)
    (ads,), (crm,) = ads_read, deals_read

    start, before = now - timedelta(days=WINDOW_DAYS), now - timedelta(days=2 * WINDOW_DAYS)
    left: dict[str, int] = {}
    campaigns: dict[str, _Campaign] = {}
    seen: set[Any] = set()
    for x in ads.rows or []:
        if not x.get("day") or not before < x["day"] <= now:
            continue
        if (x["id"], x["day"]) in seen:
            left["repeated ad day"] = left.get("repeated ad day", 0) + 1
            continue
        seen.add((x["id"], x["day"]))
        c = campaigns.setdefault(x["id"], _Campaign(x))
        c.days.append(x)
        if x["day"] > start:
            c.spend += x.get("amount") or 0
            c.clicks += x.get("clicks") or 0
            c.conversions += x.get("conversions") or 0
    shown = {i: c for i, c in campaigns.items() if any(x["day"] > start for x in c.days)}
    named: dict[str, list[str]] = {}
    for c in shown.values():
        named.setdefault(c.name, []).append(c.id)

    rows = crm.rows or []
    by_creation = not any("accepted" in d for d in rows)
    rule, arrived = ("created_date", "created in the CRM") if by_creation else ("accepted_date", "accepted by sales")
    elsewhere: dict[str, list[dict[str, Any]]] = {}
    nobody: list[str] = []
    done: set[str] = set()
    for d in rows:
        if d["id"] in done:
            left["duplicate"] = left.get("duplicate", 0) + 1
            continue
        when = _at(d)
        if not when or not before < when <= now:
            continue
        done.add(d["id"])
        said = d.get("campaign")
        ids = [said] if said in shown else named.get(said, []) if said else []
        recent = when > start
        if not said or len(ids) > 1:
            if recent:
                nobody.append(d["id"])
        elif ids:
            shown[ids[0]].deals.append(d)
            if recent:
                shown[ids[0]].now.append(d)
                if d.get("currency") != shown[ids[0]].currency:
                    left["other_currency"] = left.get("other_currency", 0) + 1
        else:
            elsewhere.setdefault(said, []).append({**d, "_recent": recent})

    all_days = [x["day"] for c in shown.values() for x in c.days]
    arrivals = [when for c in shown.values() for d in c.now if (when := _at(d))]
    # Ads for some of the window against opportunities for all of it, or the other way round, isn't a comparison.
    uneven = bool(all_days) and (min(all_days) > start + timedelta(days=3) or max(all_days) < now - timedelta(days=4))
    uneven = uneven or (len(arrivals) >= MIN_ACCEPTED and (min(arrivals) > start + timedelta(days=15) or max(arrivals) < now - timedelta(days=15)))
    total = sum(len(c.now) for c in shown.values())
    spent = round(sum(c.spend for c in shown.values()), 2)
    currencies = {c.currency for c in shown.values()}
    text: list[str] = []
    approved = None
    if approved_spend and currencies == {approved_spend["currency"]} and (approved_spend.get("days") or 0) > 0:
        limit = round(approved_spend["amount"] * WINDOW_DAYS / approved_spend["days"], 2)
        approved = {"amount": approved_spend["amount"], "currency": approved_spend["currency"], "days": approved_spend["days"], "spent": spent, "over": spent > limit + 0.01}
    figures = {"accepted_rule": rule, "campaigns": [c.shown(not uneven) for c in shown.values()], "unattributed": {"count": len(nobody), "deal_ids": sorted(nobody)},
               "left_out": [{"what": what, "count": n} for what, n in left.items()], "approved": approved, "projection": projection}
    for what, words in (("duplicate", ("duplicate deal was", "duplicate deals were")), ("repeated ad day", ("repeated ad day was", "repeated ad days were")), ("other_currency", None)):
        if left.get(what) and words:
            text.append(f"{count(left[what], *words)} counted once.")
        elif left.get(what):
            text.append(f"{count(left[what], 'opportunity is', 'opportunities are')} in another currency: counted, but left out of the amounts.")
    if nobody:
        text.append(f"{count(len(nobody), 'opportunity has', 'opportunities have')} no campaign we can tell, so {'it is' if len(nobody) == 1 else 'they are'} not credited to any.")
    if approved is None:
        text.append("We don't know the approved spend in this currency, so no move goes above what is spent now.")
    if uneven:
        return _nothing("couldnt_check", [f"{ads.label} and {crm.label} cover different days, so a cost for each opportunity would be wrong.", *text], idle, rule,
                        **{k: v for k, v in figures.items() if k != "accepted_rule"})
    if total < MIN_ACCEPTED:
        return {**_nothing("too_thin", [(f"Only {count(total, 'opportunity', 'opportunities')}" if total else "No opportunity") + f" {arrived} can be tied to a campaign in the last {WINDOW_DAYS} days. That is too few to compare them.", *text], idle), **figures}

    # A campaign that began in the window may have opportunities still on their way, and a stopped one has nothing to give.
    settled = [c for c in shown.values() if c.spend > 0 and min(x["day"] for x in c.days) <= start + timedelta(days=3)]
    young = [c.name for c in shown.values() if c.spend > 0 and c not in settled]
    if young:
        text.append(f"{_listed(young)} {'has' if len(young) == 1 else 'have'} shown ads for only part of the last {WINDOW_DAYS} days, so {'it is' if len(young) == 1 else 'they are'} not judged yet.")
    main = max(currencies, key=lambda one: (sum(c.spend for c in settled if c.currency == one), str(one)))
    if len(currencies) > 1:
        text.append("Campaigns in different currencies are shown apart, and no move goes between them.")
    settled = [c for c in settled if c.currency == main]

    falls, detector_line = await _falls(settled, now, modes[DETECTOR])
    holds, loss_line = await _holds({c.id: [d for d in c.deals if d.get("state", "open") == "open"] for c in settled}, deal_history, training_approved, modes[LOSS], ranker.settings)

    # Free only where the CRM says so. A campaign that stopped, or one whose kind isn't known, may have been paid for.
    known = {c.id for c in campaigns.values()} | {c.name for c in campaigns.values()}
    bought = {name: some for name, some in elsewhere.items() if name in known or not all(d.get("free", True) for d in some)}
    if recent := sum(d["_recent"] for some in bought.values() for d in some):
        text.append(f"{count(recent, 'opportunity comes', 'opportunities come')} from campaigns that {ads.label} shows no spend for in these {WINDOW_DAYS} days, so {'it is' if recent == 1 else 'they are'} kept apart.")
    others = [(name, [d for d in some if d["_recent"]], [d for d in some if not d["_recent"]]) for name, some in elsewhere.items() if name not in bought]
    partner = None
    if others:
        new, old = (sum(len(x[i]) for x in others) for i in (1, 2))
        paid_old = sum(len(c.deals) for c in shown.values()) - total
        growth = log((new + 0.5) / (old + 0.5)) - log((total + 0.5) / (paid_old + 0.5))
        sure = growth / sqrt(1 / (new + 0.5) + 1 / (old + 0.5) + 1 / (total + 0.5) + 1 / (paid_old + 0.5))
        itself = log((new + 0.5) / (old + 0.5)) / sqrt(1 / (new + 0.5) + 1 / (old + 0.5))  # It must have grown, not only held up better.
        partner = {"new": new, "old": old, "sure": min(sure, itself), "records": sorted(d["id"] for x in others for d in x[1]), "names": sorted(x[0] for x in others)}
    over = bool(approved and approved["over"])

    here = round(sum(c.spend for c in shown.values() if c.currency == main), 2)  # One currency's, never a sum of several.

    def options(sides: dict[str, Any] | None) -> list[dict[str, Any]]:
        out = [{"id": PLAY + "no_change", "play_key": PLAY + "no_change", "kind": "no_change", "moves": [], "spend_after": here, "confidence": 0.5}]
        if over:
            return out
        if sides and sides["to"]:
            # No more than the other campaign spends now: twice its budget is already far from what its figures show.
            amount = int(min(STEP * sides["from"].spend, sides["to"].spend) * 100) / 100
            if amount > 0:
                out.append({"id": PLAY + "move_budget", "play_key": PLAY + "move_budget", "kind": "move_budget", "spend_after": here, "confidence": _confidence(sides["score"]),
                            "moves": [{"from": sides["from"].id, "to": sides["to"].id, "amount": amount, "currency": main}]})
        if partner and partner["new"]:
            out.append({"id": PLAY + "partner", "play_key": PLAY + "partner", "kind": "partner", "moves": [], "spend_after": here, "confidence": _confidence(partner["sure"] - SURE["partner"])})
        return out

    async def choose(some: list[dict[str, Any]], learned: bool = True) -> tuple[str, bool]:
        """The kind to put first, and whether verified past results had a say."""
        if learned and modes[RANKER] != "off":
            ranked = await ranker.rank_recommendations([{k: o[k] for k in ("play_key", "kind", "confidence")} for o in some], org_id=org_id, proven_only=True)
            if any(o["past_results_used"] for o in ranked):
                return ranked[0]["kind"], True
        return max(some, key=lambda o: (o["confidence"], o["kind"] == "no_change"))["kind"], False

    sides = _sides(settled, falls, holds)
    offered = options(sides)
    first, past = await choose(offered)
    same = lambda kind, some: (kind, next((o["moves"] for o in some if o["kind"] == "move_budget"), []))  # noqa: E731
    for line, without in ((detector_line, (falls and {}, holds)), (loss_line, (falls, holds and {}))):
        if line["state"] == "used":
            other = options(_sides(settled, *without))
            line["changed"] = other != offered and same((await choose(other))[0], other) != same(first, offered)
    ranker_line = {"name": RANKER, "state": "used" if past else "skipped", "changed": past and (await choose(offered, False))[0] != first,
                   "why": "Results of earlier choices here, checked at their source, had a say." if past else "There are too few checked results of earlier choices here, or their use isn't switched on."}

    findings: list[dict[str, Any]] = []
    for c, sign in sides["signs"] if sides else []:
        records = [c.id, *sorted(d["id"] for d in (c.now if sign != "hold" else [d for d in c.deals if d.get("state", "open") == "open"]))]
        if sign == "accepted" and sides:
            rest = [o for o in settled if o is not c]
            per_spend = lambda o: o.conversions / o.spend  # noqa: E731
            others_rate = sorted(per_spend(o) for o in rest)
            looks = c.conversions >= 5 and per_spend(c) >= 0.8 * others_rate[len(others_rate) // 2]
            cost = lambda some: f"{money(sum(x.spend for x in some), main)} for {count(sum(len(x.now) for x in some), 'opportunity', 'opportunities')}"  # noqa: E731
            findings.append({"relationship": "conversions_without_sales" if looks else "spend_without_sales", "campaign": c.id, "areas": ["marketing", "sales"], "basis": "observed", "records": records,
                             "text": f"{c.name} spent {cost([c])} {arrived}; {rest[0].name if len(rest) == 1 else 'the other campaigns together'} spent {cost(rest)}." + (f" {ads.label} alone makes {c.name} look fine: it counts {c.conversions:,.0f} conversions." if looks else "")})
        elif sign == "fall" and sides:
            earlier = sum((_at(d) or now) <= now - timedelta(days=RECENT_DAYS) for d in c.now)
            findings.append({"relationship": "recent_fall", "campaign": c.id, "areas": ["marketing", "sales"], "basis": "inferred", "records": records,
                             "text": f"In the last {RECENT_DAYS} days {c.name}'s clicks converted at about {sides['left_by'][c.id]:.0%} of its usual rate."
                                     + (f" {earlier} of its {count(len(c.now), 'opportunity', 'opportunities')} {arrived} in the last {WINDOW_DAYS} days came before that, so {crm.label} may not show it yet." if 2 * earlier > len(c.now) else "")})
        elif sign == "hold":
            findings.append({"relationship": "weaker_deals", "campaign": c.id, "areas": ["marketing", "sales"], "basis": "inferred", "records": records,
                             "text": f"{c.name}'s open deals look more like the ones you lost before than the other campaigns' do, so its {count(len(c.now), 'opportunity', 'opportunities')} may be worth less than the number suggests."})
    if partner and partner["sure"] >= SURE["partner"]:
        findings.append({"relationship": "partner_growth", "campaign": None, "areas": ["marketing", "sales"], "basis": "observed", "records": partner["records"],
                         "text": f"Opportunities that didn't come from ads ({_listed(partner['names'])}) went from {partner['old']} to {partner['new']}, faster than those from campaigns."})
    notes = list(text)  # What was left out, or isn't known, whatever is put first.
    goal = None
    if first == "move_budget" and sides and sides["to"]:
        c, to = sides["from"], sides["to"]
        amount = next(o for o in offered if o["kind"] == "move_budget")["moves"][0]["amount"]
        if not findings:  # Put first by earlier results alone: what is seen now is said as it is.
            findings.append({"relationship": None, "campaign": c.id, "areas": ["marketing", "sales"], "basis": "observed", "records": [c.id, *sorted(d["id"] for d in c.now)],
                             "text": f"{c.name} spent {money(c.spend, main)} for {count(len(c.now), 'opportunity', 'opportunities')} {arrived}, {to.name} {money(to.spend, main)} for {len(to.now)}. By itself that could be chance."})
        more = amount * sides["more"]  # Above 0, or there would be no move.
        goal = {"metric": f"Opportunities {arrived}", "baseline": total, "target": total + max(1, round(more)), "unit": "opportunities", "days": WINDOW_DAYS}
        text.append(f"Put first: move {money(amount, main)} from {c.name} to {to.name}. Total spend stays the same.")
        text.append(f"A goal you could set: from {total} to {goal['target']} opportunities in {WINDOW_DAYS} days. That is a target, not a forecast."
                    + (f" It assumes the fall in {c.name} lasts." if "fall" in sides["reasons"] else ""))
    elif first == "partner":
        text.append("Put first: work with the partners and other free sources that already bring opportunities, and leave the budget as it is.")
    elif over and approved:
        text.append(f"Ads have already cost {money(spent, main)}, above the approved {money(approved['amount'], main)}. Only leaving things as they are, or spending less, fits that.")
    else:
        text.append("Put first: change nothing. " + (
            "Earlier results here count against the other choices." if ranker_line["changed"]
            else "What is said above isn't enough by itself to act on." if findings
            else "There are fewer than two campaigns that can be compared." if len(settled) < 2
            else sides["held"] if sides and sides["held"]
            else "The differences between campaigns are small enough to be chance."))
    if past:
        text.append("Earlier results here, checked at their source, had a say in this order.")
    if projection:
        text.append(f"A projection, not a promise: won revenue of about {money(projection['value'], projection['currency'])} a week, the average of the last weeks.")
    text.append("These things happened together. That doesn't show that one led to the other.")
    return {"state": "compared", **figures, "options": offered, "first": first, "findings": findings,
            "models": [detector_line, loss_line, forecast_line, ranker_line], "goal": goal, "notes": notes, "text": [*(f["text"] for f in findings), *text]}
