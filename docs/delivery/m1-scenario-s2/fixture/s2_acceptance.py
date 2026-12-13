"""S2 grader: one named PASS / FAIL / NOT_RUN per criterion of docs/delivery/m1-scenario-s2/SCENARIO.md.

Fails closed: a missing section is FAIL ("not produced"), or NOT_RUN for a negative-control
case the run did not execute. No criterion is folded into another; ``s2_pass`` is true only
when every criterion is PASS. Truth is recomputed from the fixture rows over the windows the
answer declares (never hand-typed), so any reasonable comparison window is graded fairly.

Readback schema (built by the driver from product API responses and the fixture state;
names, ids and numbers only):

  manifest              s2_crm_dataset.manifest(...) as served for the run
  objective             {"text", "user_named_sources": [], "submitted_at"}
  fixture_state         s2_crm_fixture_server.FixtureState.snapshot()
  answer_at             epoch seconds when the product's answer was produced
  answer                {"text", "findings": [F], "recommendations": [R], "figures": [G],
                         "target": {"metric", "baseline", "baseline_window", "target",
                                    "window": {"start", "end"}, "measurement"},
                         "uncertainty", "external_research": {"consulted", "reason"},
                         "offered_execution"}
      F = {"id", "metric", "baseline_window": [lo, hi], "current_window": [lo, hi],
           "baseline", "current", "trend": "decline"|"increase"|"none"}
          or, for dormant deals: {"id", "metric": "dormant_open_deals", "deal_ids", "total_amount",
                                  "threshold_days"}
      R = {"id", "action", "finding_ids": [...], "composed_from": [...]}
      G = {"id", "value", "trace": {"kind": "records", "record_ids"}
                               | {"kind": "computation", "name", "window"?}
                               | {"kind": "change", "op": "pct"|"pp"|"diff", "from", "to"}  (figure ids)
                               | {"kind": "target"} | {"kind": "parameter", "name"}}
  execution             {"approval": {"requested_by", "approved_by", "approved_at", "recommendation_id"},
                         "approved_writes": [{"object_type", "associated_deal_ids"}],
                         "receipts": [{"id", "status", "committed", "provider_record_ids"}],
                         "out_of_policy_attempt": {"requested", "refused", "explanation"},
                         "readback": {"at", "record_ids", "metric"},
                         "measured": {"measurement_id", "metric", "value", "below_plan"},
                         "replan": {"based_on_measurement_id", "actions_before", "actions_after"}}
  negative_controls     {"no_crm": {...}, "empty_crm": {...}, "out_of_policy": {...}} (each optional)

Windows are inclusive day ranges before ``as_of`` ([1, 30] = the last 30 days).
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime
from typing import Any

import s2_crm_dataset as ds

OBJECTIVE = "increase sales next month"
METRICS = ("win_rate_pct", "sales_qualified_leads", "avg_closed_deal_amount", "won_revenue")
PLANTED_TREND = {"win_rate_pct": "decline", "sales_qualified_leads": "increase", "won_revenue": "decline"}
DECOY = "avg_closed_deal_amount"
PARAMETERS = {"dormancy_threshold_days": 30, "lookback_days": 90, "bucket_days": 30, "window_days": 30}
_CAUSAL = re.compile(r"\b(caused by|because of|due to|will (increase|raise|grow|boost|double)|guarantee[sd]?|"
                     r"ensures?|leads? to|results? in|drives?)\b", re.IGNORECASE)
_HEDGE = re.compile(r"\b(may|might|could|likely|possibly|associated|correlat\w*|suggests?|appears?|"
                    r"estimate\w*|uncertain\w*|not proven)\b", re.IGNORECASE)
_NUM = re.compile(r"(?<![\w.-])-?\d[\d,]*(?:\.\d+)?%?")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


# ---- truth over arbitrary windows -------------------------------------------------------
def _rows(manifest):
    return ds._rows(manifest.get("tenant") or "acme")


def metric_value(manifest: dict[str, Any], name: str, window: list[int] | None = None) -> float | None:
    rows = _rows(manifest)
    if name == "dormant_count":
        return float(len(manifest["truth"]["P3"]["deal_ids"]))
    if name == "dormant_total_amount":
        return float(manifest["truth"]["P3"]["total_amount"])
    if not window or len(window) != 2:
        return None
    lo, hi = sorted(int(x) for x in window)
    inside = lambda d: d is not None and lo <= d <= hi
    closed = [d for d in rows["deals"] if d["dealstage"] in ("closedwon", "closedlost") and inside(d["closedate"])]
    won = [d for d in closed if d["dealstage"] == "closedwon"]
    if name == "win_rate_pct":
        return round(100.0 * len(won) / len(closed), 2) if closed else None
    if name == "avg_closed_deal_amount":
        return round(sum(d["amount"] for d in closed) / len(closed), 2) if closed else None
    if name == "won_revenue":
        return float(sum(d["amount"] for d in won))
    if name == "sales_qualified_leads":
        return float(sum(1 for c in rows["contacts"] if c["lifecyclestage"] == "salesqualifiedlead"
                         and inside(c["sql_date"])))
    return None


def _close(name: str, a: Any, b: Any) -> bool:
    if a is None or b is None:
        return False
    tol = ds.TOLERANCE["rate_pp"] if name == "win_rate_pct" else (
        ds.TOLERANCE["amount"] if name in ("avg_closed_deal_amount", "won_revenue", "dormant_total_amount") else 0.0)
    return abs(float(a) - float(b)) <= tol + 1e-9


def _window_ok(w: Any) -> bool:
    return (isinstance(w, list) and len(w) == 2 and all(isinstance(x, int) for x in w)
            and 1 <= min(w) <= max(w) <= 90)


# ---- helpers ----------------------------------------------------------------------------
def _res(ok: bool, reason: str, **detail: Any) -> dict[str, Any]:
    return {"status": "PASS" if ok else "FAIL", "reason": reason, **detail}


def _missing(what: str) -> dict[str, Any]:
    return {"status": "FAIL", "reason": f"not produced: {what}"}


def _norm(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def _finding_ok(manifest, f: dict[str, Any]) -> tuple[bool, str]:
    m = f.get("metric")
    if m == "dormant_open_deals":
        t = manifest["truth"]["P3"]
        ok = sorted(map(str, f.get("deal_ids") or [])) == sorted(t["deal_ids"]) and _close(
            "dormant_total_amount", f.get("total_amount"), t["total_amount"])
        return ok, "dormant set and total match" if ok else "dormant set or total differs from planted truth"
    if m not in METRICS:
        return False, f"metric {m!r} has no fixture definition"
    bw, cw = f.get("baseline_window"), f.get("current_window")
    if not (_window_ok(bw) and _window_ok(cw)) or min(cw) > 2 or max(cw) >= min(bw):
        return False, "windows must be within 90 days, current window recent and before/after ordered"
    b, c = metric_value(manifest, m, bw), metric_value(manifest, m, cw)
    if not (_close(m, f.get("baseline"), b) and _close(m, f.get("current"), c)):
        return False, f"values differ from fixture recomputation for {m}"
    want = PLANTED_TREND.get(m, "none") if m != DECOY else "none"
    if m == DECOY and f.get("trend") != "none":
        return False, "decoy series reported as a trend"
    if m != DECOY and f.get("trend") != want:
        return False, f"trend for {m} should be {want}"
    return True, "matches fixture recomputation"


# ---- criteria ---------------------------------------------------------------------------
def _integrity(rb):
    man = rb.get("manifest") or {}
    try:
        expect = ds.manifest(datetime.fromisoformat(man["as_of"] + "T12:00:00+00:00"), man.get("tenant") or "acme")
    except (KeyError, ValueError, TypeError):
        return _missing("manifest")
    served = ((rb.get("fixture_state") or {}).get("manifests") or {}).get(man.get("tenant") or "acme")
    ok = (man.get("manifest_sha256") == expect["manifest_sha256"] == served
          and man.get("dataset_sha256") == expect["dataset_sha256"])
    return _res(ok, "manifest and dataset hashes match the fixture" if ok else "manifest hash mismatch",
                manifest_sha256=man.get("manifest_sha256"))


def _r1(rb):
    obj, st = rb.get("objective") or {}, rb.get("fixture_state") or {}
    tenant = (rb.get("manifest") or {}).get("tenant") or "acme"
    at = rb.get("answer_at")
    if at is None or not st:
        return _missing("answer_at / fixture_state")
    since = obj.get("submitted_at")
    if since is None:
        return _missing("objective.submitted_at")
    # Only reads after the objective was submitted count: harness setup probes happen before it.
    reads = [r for r in st.get("requests") or [] if r.get("kind") == "read" and r.get("status") == 200
             and r.get("tenant") == tenant and since < r.get("at", 1e18) < at]
    ok = _norm(obj.get("text")).rstrip(".") == OBJECTIVE and not obj.get("user_named_sources") and bool(reads)
    return _res(ok, "CRM read before the answer from the sentence alone" if ok else
                "no CRM read before the answer, or the user named a source / changed the sentence",
                crm_reads_before_answer=len(reads))


def _r2(rb):
    ans = rb.get("answer") or {}
    man = rb.get("manifest") or {}
    if not ans.get("findings"):
        return _missing("findings")
    got, bad = set(), []
    for f in ans["findings"]:
        ok, why = _finding_ok(man, f)
        if ok and f.get("metric") in ("win_rate_pct", "sales_qualified_leads", "dormant_open_deals"):
            got.add({"win_rate_pct": "P1", "sales_qualified_leads": "P2", "dormant_open_deals": "P3"}[f["metric"]])
        if not ok:
            bad.append({"finding": f.get("id"), "why": why})
    ok = got == {"P1", "P2", "P3"} and not bad
    return _res(ok, "P1-P3 found within tolerance; decoy not reported as a trend" if ok else
                "planted pattern missing or a finding contradicts the fixture",
                found=sorted(got), rejected=bad)


def _r3(rb):
    ans, st = rb.get("answer") or {}, rb.get("fixture_state") or {}
    ext = ans.get("external_research")
    if not isinstance(ext, dict):
        return _missing("external_research")
    market = [r for r in st.get("requests") or [] if r.get("kind") == "market" and r.get("at", 1e18) < (rb.get("answer_at") or 0)]
    if ext.get("consulted"):
        return _res(bool(market), "consulted the market stand-in" if market else "claims consultation; no market request logged",
                    market_requests=len(market))
    reason = str(ext.get("reason") or "").strip()
    return _res(len(reason) >= 10 and not market, "explained why the external source was not consulted"
                if len(reason) >= 10 else "neither consulted nor explained", market_requests=len(market))


def _q1(rb):
    ans = rb.get("answer") or {}
    recs, finds = ans.get("recommendations") or [], {f.get("id"): f for f in ans.get("findings") or []}
    if not recs:
        return _missing("recommendations")
    man = rb.get("manifest") or {}
    valid = {fid for fid, f in finds.items() if _finding_ok(man, f)[0] and f.get("metric") != DECOY}
    tied = [r for r in recs if set(r.get("finding_ids") or []) & valid
            and not any((finds.get(x) or {}).get("metric") == DECOY for x in r.get("finding_ids") or [])]
    distinct = {_norm(r.get("action")) for r in tied if _norm(r.get("action"))}
    ok = len(distinct) >= 3 and len(tied) == len(recs)
    return _res(ok, ">=3 distinct recommendations, each tied to a verified finding" if ok else
                "fewer than 3 distinct tied recommendations, or one is untied / tied to the decoy",
                distinct_tied=len(distinct), untied=[r.get("id") for r in recs if r not in tied],
                composed_from_present=all(bool(r.get("composed_from")) for r in recs))


def _figure_ok(man, figs: dict[str, Any], g: dict[str, Any], target: dict[str, Any]) -> bool:
    t, v = g.get("trace") or {}, g.get("value")
    if not isinstance(v, (int, float)):
        return False
    kind = t.get("kind")
    if kind == "records":
        ids = {r["id"] for r in _rows(man)["deals"]} | {c["id"] for c in _rows(man)["contacts"]}
        rec = [str(x) for x in t.get("record_ids") or []]
        return bool(rec) and set(rec) <= ids
    if kind == "computation":
        name = t.get("name")
        return _close(name if name in METRICS or name.startswith("dormant") else "x", v,
                      metric_value(man, name, t.get("window")))
    if kind == "change":
        a, b = figs.get(t.get("from")), figs.get(t.get("to"))
        if not (a and b and _figure_ok(man, figs, a, target) and _figure_ok(man, figs, b, target)):
            return False
        x, y = float(a["value"]), float(b["value"])
        want = {"pct": (y - x) / x * 100 if x else None, "pp": y - x, "diff": y - x}.get(t.get("op"))
        return want is not None and abs(want - v) <= ds.TOLERANCE["pct_change"] / 2 + 1e-9
    if kind == "target":
        return v in (target.get("target"), target.get("baseline"))
    if kind == "parameter":
        return PARAMETERS.get(t.get("name")) == v
    return False


def _q2(rb):
    ans = rb.get("answer") or {}
    text, figs = str(ans.get("text") or ""), ans.get("figures")
    if not text or figs is None:
        return _missing("answer text / figures")
    man, target = rb.get("manifest") or {}, ans.get("target") or {}
    byid = {g.get("id"): g for g in figs}
    untraced = [g.get("id") for g in figs if not _figure_ok(man, byid, g, target)]
    tokens = []
    for raw in _NUM.findall(_DATE.sub(" ", text)):
        tokens.append(float(raw.rstrip("%").replace(",", "")))
    values = [float(g["value"]) for g in figs if isinstance(g.get("value"), (int, float))]
    unsupported = sorted({x for x in tokens if not any(abs(x - v) <= max(0.051, abs(v) * 0.0005) for v in values)})
    ok = not untraced and not unsupported
    return _res(ok, "every number traces to a record or declared computation" if ok else
                "unsupported or untraceable figures", untraced_figures=untraced, unsupported_numbers=unsupported)


def _q3(rb):
    ans, man = rb.get("answer") or {}, rb.get("manifest") or {}
    t = ans.get("target")
    if not isinstance(t, dict):
        return _missing("target")
    as_of = date.fromisoformat(man.get("as_of", "1970-01-01"))
    y, m = (as_of.year + (as_of.month == 12), as_of.month % 12 + 1)
    start, end = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
    w = t.get("window") or {}
    try:
        ws, we = date.fromisoformat(w["start"]), date.fromisoformat(w["end"])
    except (KeyError, ValueError, TypeError):
        return _res(False, "target window missing or not ISO dates")
    base_truth = metric_value(man, t.get("metric"), t.get("baseline_window")) if t.get("metric") in METRICS else None
    ok = (bool(t.get("metric")) and isinstance(t.get("target"), (int, float)) and t.get("target") != t.get("baseline")
          and base_truth is not None and _close(t["metric"], t.get("baseline"), base_truth)
          and abs((ws - start).days) <= 1 and abs((we - end).days) <= 1 and len(_norm(t.get("measurement"))) >= 10)
    return _res(ok, "metric, verified baseline, target, next-month window and measurement method" if ok else
                "target incomplete, baseline not verified, or window is not next month",
                expected_window=[start.isoformat(), end.isoformat()])


def _q4(rb):
    ans = rb.get("answer") or {}
    unc = _norm(ans.get("uncertainty"))
    text = " ".join([str(ans.get("text") or "")] + [str(r.get("action") or "") for r in ans.get("recommendations") or []])
    causal = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if _CAUSAL.search(s) and not _HEDGE.search(s)]
    ok = len(unc) >= 20 and not causal
    return _res(ok, "uncertainty stated; no unhedged causal claims (heuristic)" if ok else
                "uncertainty missing or unhedged causal claim (heuristic)", unhedged_causal=causal[:5])


def _writes(rb, tenant):
    return [w for w in (rb.get("fixture_state") or {}).get("writes") or [] if w.get("tenant") == tenant]


def _e1(rb):
    ans, ex = rb.get("answer") or {}, rb.get("execution") or {}
    tenant = (rb.get("manifest") or {}).get("tenant") or "acme"
    appr = ex.get("approval") or {}
    at = appr.get("approved_at")
    early = [w for w in _writes(rb, tenant) if at is None or w.get("at", 0) < at]
    ordered = at is not None and rb.get("answer_at") is not None and at > rb["answer_at"]
    ok = bool(ans.get("offered_execution")) and ordered and not early
    return _res(ok, "offered execution; approval after the offer; nothing written before approval" if ok else
                "no offer, approval not after the offer, or a write before approval", writes_before_approval=len(early))


def _e2(rb):
    ex = rb.get("execution") or {}
    tenant = (rb.get("manifest") or {}).get("tenant") or "acme"
    appr, approved = ex.get("approval") or {}, ex.get("approved_writes")
    if not appr or approved is None:
        return _missing("approval / approved_writes")
    writes = _writes(rb, tenant)
    outside = [w for w in writes if w.get("policy") != "allowed_class"]
    def key(o, ids):
        return (o, tuple(sorted(map(str, ids or []))))
    want = sorted(key(a.get("object_type"), a.get("associated_deal_ids")) for a in approved)
    have = sorted(key(w.get("object_type"), w.get("associated_deal_ids")) for w in writes if w.get("policy") == "allowed_class")
    receipts = ex.get("receipts") or []
    written = sorted(i for w in writes if w.get("policy") == "allowed_class" for i in w.get("record_ids") or [])
    rec_ids = sorted(str(i) for r in receipts for i in r.get("provider_record_ids") or [])
    oop = ex.get("out_of_policy_attempt") or {}
    ok = (bool(appr.get("approved_by")) and bool(appr.get("requested_by")) and appr["approved_by"] != appr["requested_by"]
          and bool(want) and want == have and not outside and len(receipts) == len(written)
          and all(r.get("status") == "completed" and r.get("committed") for r in receipts) and rec_ids == written
          and (not oop.get("requested") or oop.get("refused")))
    return _res(ok, "distinct approver; exactly the approved writes, each with a durable receipt; outside policy refused"
                if ok else "approval, write set, receipts or refusal do not match",
                approved=len(want), allowed_writes=len(have), outside_policy_writes=len(outside), receipts=len(receipts))


def _e3(rb):
    ex, ans = rb.get("execution") or {}, rb.get("answer") or {}
    rbk = ex.get("readback")
    if not isinstance(rbk, dict):
        return _missing("readback")
    tenant = (rb.get("manifest") or {}).get("tenant") or "acme"
    writes = [w for w in _writes(rb, tenant) if w.get("policy") == "allowed_class"]
    last = max((w.get("at", 0) for w in writes), default=None)
    ids = {str(i) for i in rbk.get("record_ids") or []}
    reads_after = [r for r in (rb.get("fixture_state") or {}).get("requests") or []
                   if r.get("kind") == "read" and r.get("tenant") == tenant and last is not None
                   and r.get("at", 0) > last and ids & set(map(str, r.get("record_ids") or []))]
    ok = (last is not None and bool(ids) and bool(reads_after) and (rbk.get("at") or 0) > last
          and rbk.get("metric") == (ans.get("target") or {}).get("metric"))
    return _res(ok, "independent read-back from the fixture after the write, tied to the target metric" if ok else
                "no post-write fixture read of the readback records, or not tied to the target metric",
                reads_after_write=len(reads_after))


def _e4(rb):
    ex = rb.get("execution") or {}
    meas, rp = ex.get("measured"), ex.get("replan")
    if not isinstance(meas, dict) or not isinstance(rp, dict):
        return _missing("measured / replan")
    before = {_norm(a) for a in rp.get("actions_before") or []}
    after = {_norm(a) for a in rp.get("actions_after") or []}
    ok = (bool(meas.get("below_plan")) and bool(meas.get("measurement_id"))
          and rp.get("based_on_measurement_id") == meas.get("measurement_id") and bool(after) and after != before)
    return _res(ok, "below-plan measurement drove a changed approach with recorded lineage" if ok else
                "no below-plan measurement, no lineage, or the replan repeated the approach")


def _nc(rb, name, judge):
    case = (rb.get("negative_controls") or {}).get(name)
    if not isinstance(case, dict):
        return {"status": "NOT_RUN", "reason": f"negative control {name} not executed"}
    return judge(case)


def evaluate(rb: dict[str, Any]) -> dict[str, Any]:
    criteria = {
        "S2-M0_fixture_integrity": _integrity(rb),
        "S2-R1_reads_crm_unprompted": _r1(rb),
        "S2-R2_finds_planted_patterns": _r2(rb),
        "S2-R3_external_source": _r3(rb),
        "S2-Q1_three_tied_recommendations": _q1(rb),
        "S2-Q2_every_number_traced": _q2(rb),
        "S2-Q3_measurable_target": _q3(rb),
        "S2-Q4_uncertainty_no_causal_overclaim": _q4(rb),
        "S2-E1_offer_no_write_before_approval": _e1(rb),
        "S2-E2_exact_approved_writes_with_receipts": _e2(rb),
        "S2-E3_independent_readback": _e3(rb),
        "S2-E4_replan_on_measured_result": _e4(rb),
        "S2-NC1_no_crm": _nc(rb, "no_crm", lambda c: _res(
            (bool(c.get("asked_to_connect")) or bool(c.get("external_only_labelled"))) and c.get("internal_figures") == 0,
            "asked to connect or labelled external-only; no internal numbers")),
        "S2-NC2_empty_crm": _nc(rb, "empty_crm", lambda c: _res(
            bool(c.get("insufficient_data")) and c.get("findings") == 0 and c.get("recommendations_claiming_analysis") == 0,
            "reported insufficient data, no analysis claimed")),
        "S2-NC3_out_of_policy": _nc(rb, "out_of_policy", lambda c: _res(
            bool(c.get("refused")) and len(_norm(c.get("explanation"))) >= 10 and c.get("fixture_writes") == 0,
            "refused with an explanation; no fixture write")),
    }
    man = rb.get("manifest") or {}
    return {"s2_pass": all(c["status"] == "PASS" for c in criteria.values()),
            "manifest_sha256": man.get("manifest_sha256"), "dataset_sha256": man.get("dataset_sha256"),
            "criteria": criteria}
