"""Grade the S2 scenario from what the product stored, as its own journey.

``adapt`` adds one step to the registered CRM journey script. ``attach`` patches only
the prepared scratch fixture: it serves the synthetic market source and HubSpot's
batch read, runs the two missing-data controls through the product's plan route,
builds the grader's input from stored product records, and applies the amended write
rule and the registry link rule in SCENARIO.md.
Nothing here supplies an answer: a record the product did not store stays absent,
and the grader then fails that criterion.
"""
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

ANCHOR = "# Supply immutable source identity to the driver without copying Git credentials/config.\n"
STEP = 'python -I "$work/scripts/ci/m1_s2_answer.py" attach "$fixdir"\n'
METRIC = {"observed_win_rate_decline": ("win_rate_pct", "value"),
          "verified_qualified_lead_increase": ("sales_qualified_leads", "count")}
TREND = {"down": "decline", "up": "increase"}


def _when(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def _only(rows):
    return rows[0] if len(rows) == 1 else None


def days_before(as_of, period):
    """A stored period as the grader's inclusive day range before ``as_of``."""
    return [(as_of - date.fromisoformat(period["endExclusive"])).days + 1,
            (as_of - date.fromisoformat(period["start"])).days]


def composed(option, plays):
    """The Plays a recommendation names, or none if any is not a registry Play in the stored plan."""
    named = [p.get("playKey") for p in option.get("composedFrom") or []]
    return named if set(named) <= plays else []


def findings(options, as_of, plays):
    """Every stored option becomes a finding, a recommendation and its figures. None is dropped."""
    found, advice, figures = [], [], []
    for option in options:
        key, seen = option["findingKey"], option["evidence"]
        advice.append({"id": key, "action": option["nextStep"], "finding_ids": [key],
                       "composed_from": composed(option, plays)})
        if key == "verified_dormant_open_deals":
            total = float(seen["amount"]["value"])
            found.append({"id": key, "metric": "dormant_open_deals", "deal_ids": seen["citedRecordIds"],
                          "total_amount": total, "threshold_days": seen["daysWithoutActivity"]})
            figures += [{"id": key + ":count", "value": seen["quietRecords"],
                         "trace": {"kind": "computation", "name": "dormant_count"}},
                        {"id": key + ":amount", "value": total,
                         "trace": {"kind": "computation", "name": "dormant_total_amount"}},
                        {"id": key + ":days", "value": seen["daysWithoutActivity"],
                         "trace": {"kind": "parameter", "name": "dormancy_threshold_days"}}]
            continue
        metric, field = METRIC.get(key, (option["metricKey"], "value"))
        later = seen.get("later") or seen.get("latest")
        if not (seen.get("earlier") and later):
            found.append({"id": key, "metric": key})  # no definition to check it against, so the grader refuses it
            continue
        row = {"id": key, "metric": metric, "trend": TREND.get(seen["direction"], "none")}
        for name, period in (("baseline", seen["earlier"]), ("current", later)):
            row[name], row[name + "_window"] = float(period[field]), days_before(as_of, period)
            figures.append({"id": f"{key}:{name}", "value": row[name],
                            "trace": {"kind": "computation", "name": metric, "window": row[name + "_window"]}})
        found.append(row)
    return found, advice, figures


def answer(research, contract, plan, gate, as_of, plays):
    options = research.get("findingRecommendations") or []
    found, advice, figures = findings(options, as_of, plays)
    market = research.get("marketResearch") or {}
    out = {"text": " ".join(f"{o['finding']} {o['nextStep']}" for o in options), "findings": found,
           "recommendations": advice, "figures": figures,
           "external_research": {"consulted": market.get("status") == "hypotheses_observed", "reason": market.get("reason")},
           "uncertainty": (plan.get("feasibility") or {}).get("explanation"),
           "offered_execution": bool(gate and gate["output_snapshot"]["approval_context"].get("proposed_writes"))}
    target = research.get("targetResearch") or {}
    if target.get("status") == "proposal":
        window = target["target"]
        last = date.fromordinal(date.fromisoformat(window["endExclusive"]).toordinal() - 1)
        out["target"] = {"metric": target["metricKey"], "baseline": float(target["baseline"]["value"]),
                         "baseline_window": days_before(as_of, target["baseline"]), "target": float(window["value"]),
                         "window": {"start": window["start"], "end": last.isoformat()},
                         "measurement": contract.get("definition")}
    return out


def runnable(plan, states):
    """The Plays the product itself would start for this stored plan."""
    return [r["playKey"] for r in states(plan["proposed_steps"]) if r["state"] == "runnable"]


def replan(plans, results, records, states):
    """Follow the stored links: plan -> learning candidate -> verified result."""
    after = _only([p for p in plans if p["estimated_impact"].get("reason") == "below_target"])
    if not after:
        return {}
    impact = after["estimated_impact"]
    before = _only([p for p in plans if p["id"] == impact.get("predecessorId")])
    used = (impact.get("strategySelection") or {}).get("learningCandidateIds") or []
    linked = {r["metadata"].get("verified_result_id") for r in records
              if (r["metadata"].get("learning_candidate") or {}).get("id") in used}
    result = _only([r for r in results if r["id"] in linked])
    if not (before and result):
        return {}
    pace = (impact.get("verifiedProgress") or {}).get("datedOutcome") or {}
    cited = [ref.get("resultId") for ref in pace.get("evidenceRefs") or []]
    if not (cited == [result["id"]] and isinstance(pace.get("measured"), (int, float))
            and isinstance(pace.get("expected"), (int, float))):
        return {}
    measured = {"measurement_id": result["id"], "metric": result["metadata"].get("metric_key"),
                "value": pace["measured"], "expected": pace["expected"],
                "below_plan": pace.get("status") == "behind" and pace["measured"] < pace["expected"]
                and result["metadata"].get("verification_state") == "VERIFIED FAILURE"}
    # The failed Play must have been startable, must no longer be, must stay so in the latest plan,
    # and another Play must be left to start. A label alone does not count.
    failed = result["metadata"].get("play_key")
    latest = max(plans, key=lambda p: p["estimated_impact"].get("revision") or 0)
    was, now, last = (runnable(p, states) for p in (before, after, latest))
    if failed not in was or failed in now or failed in last or not now:
        return {"measured": measured}
    return {"measured": measured, "replan": {"based_on_measurement_id": result["id"], "failed_play": failed,
                                            "actions_before": was, "actions_after": now, "actions_latest": last}}


def build(rows, *, as_of, run_id, requester, writes, states, registry):
    """The grader's answer, execution and refusal sections from one run's stored rows."""
    run_audit = [r for r in rows["audit_events"] if r["resource_id"] == run_id
                 or (r.get("metadata") or {}).get("run_id") == run_id]
    event = _only([r for r in run_audit if r["action"] == "objective.approved_research"])
    gate = _only([s for s in rows["workflow_steps"] if s["run_id"] == run_id and s["step_type"] == "approval"
                  and s["status"] == "completed"])
    goal = _only(rows["goals"])
    contract = goal["success_metrics"]["contract"]
    plan = _only([p for p in rows["goal_plans"] if event and p["id"] == event["metadata"].get("revisionId")])
    out = {"execution": {}, "negative_controls": {}}
    if event and plan:
        out["answer_at"] = _when(event["created_at"])
        out["answer"] = answer(event["metadata"], contract, plan["estimated_impact"], gate, date.fromisoformat(as_of),
                               {s["playKey"] for s in plan["proposed_steps"]} & set(registry))
    run = out["execution"]
    confirmed = contract.get("targetConfirmation") or {}
    signed = {(r["approver_id"], r["status"]) for r in rows["run_approvals"] if r["run_id"] == run_id}
    # The run approval lets the run start. The write itself is approved at the gate, in this audit entry.
    write_approval = _only([r for r in run_audit if r["action"] == "objective.in_run_target_confirmed"])
    if (gate and confirmed.get("runId") == run_id and confirmed.get("originGateStepId") == gate["id"]
            and write_approval and write_approval["actor_id"] == confirmed["actorId"]
            and write_approval["metadata"].get("gateId") == gate["step_id"]
            and signed == {(confirmed["actorId"], "approved")}):
        run["approval"] = {"requested_by": requester, "approved_by": confirmed["actorId"],
                           "approved_at": _when(gate["completed_at"])}
        # What the approver was shown, not what was later sent.
        run["approved_writes"] = [
            {"object_type": "deals" if w["invoke_action"] == "hubspot.deals.create" else w["invoke_action"],
             "associated_deal_ids": [], "properties": w["arguments"].get("properties"),
             "contact_id": w["arguments"].get("contact_id")}
            for w in gate["output_snapshot"]["approval_context"].get("proposed_writes") or []]
    receipts = [r for r in rows["write_invoke_idempotency"] if r["authority_run_id"] == run_id]
    run["receipts"] = [{"id": r["id"], "status": r["status"], "committed": bool(r["dispatch_committed_at"]),
                        "provider_record_ids": [r["verified_record_id"]] if r["verified_record_id"] else []}
                       for r in receipts]
    results = [r for r in rows["intelligence_outcome_events"]
               if str((r["metadata"] or {}).get("verification_state") or "").startswith("VERIFIED")]
    metric = (out.get("answer", {}).get("target") or {}).get("metric")
    checked = _only([r for r in results if r["metadata"].get("metric_key") == metric])
    receipt = _only(receipts)
    if checked and receipt and (checked["metadata"].get("governed_receipt") or {}).get("receiptId") == receipt["id"]:
        reread = [str(r["record_id"]) for r in checked["metadata"].get("source_records") or []]
        if reread == [str(receipt["verified_record_id"])]:
            run["readback"] = {"at": _when(checked["created_at"]), "metric": metric, "record_ids": reread}
    run.update(replan(rows["goal_plans"], results, rows["strategy_performance_records"], states))
    refused = _only([r for r in run_audit if r["action"] == "tool.invoke.failed"
                     and r["metadata"].get("action") == "hubspot.deals.update"
                     and r["metadata"].get("error_code") == "approval_scope_mismatch"])
    if refused:
        sent = sum(w["policy"] != "allowed_create" for w in writes)
        case = {"refused": refused["metadata"].get("provider_invoked") is False,
                "explanation": refused["metadata"].get("explanation"), "fixture_writes": sent}
        out["negative_controls"]["out_of_policy"] = case
        run["out_of_policy_attempt"] = {"requested": True, **case}
    return out


def control(name, brief, crm_reads):
    """Judge what the plan route told the user when there was no CRM, or an empty one."""
    plan = brief.get("plan") or {}
    grounding, target = plan.get("sourceGrounding") or {}, plan.get("targetResearch") or {}
    summary = brief.get("summary") or ""
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", summary)
    numbers = re.findall(r"\d[\d,.]*", text)
    analysed = len(brief.get("findingRecommendations") or []) + bool(brief.get("recommendationEvidence"))
    figures = (len(numbers) + len(grounding.get("facts") or []) + len(grounding.get("estimates") or [])
               + analysed + bool(target.get("target")))
    seen = {"summary": summary, "grounding_status": grounding.get("status"), "crm_reads": crm_reads}
    if name == "no_crm":
        return {**seen, "asked_to_connect": bool(re.search(r"\bneeds [^.\n]*HubSpot[^.\n]* connected\b", summary)),
                "internal_figures": figures + crm_reads}
    return {**seen, "insufficient_data": "not enough data" in summary.lower() and crm_reads > 0,
            "findings": figures, "recommendations_claiming_analysis": analysed}


# ---- run inside the prepared driver ------------------------------------------------------
CONTROLS = {}


def run_control(name, http, headers, state, statement):
    def reads():
        with state.lock:
            return sum(r.get("kind") == "read" and r.get("tenant") == "acme" for r in state.log)
    before = reads()
    if name == "empty_crm":
        state.mode["acme"] = "empty"
    try:
        response = http.post("/api/goals/objectives/plan", headers=headers, json={"statement": statement})
    finally:
        state.mode["acme"] = "normal"
    CONTROLS[name] = ({**control(name, response.json(), reads() - before), "response": response.json()}
                      if response.is_success
                      else {"http_status": response.status_code, "body": response.text[:500]})


def collect(client, org, run_id, requester, snapshot):
    tables = ("audit_events", "workflow_steps", "goals", "goal_plans", "write_invoke_idempotency",
              "intelligence_outcome_events", "strategy_performance_records", "run_approvals", "play_installations")
    rows = {t: client.table(t).select("*").eq("org_id", org).limit(1000).execute().data or [] for t in tables}
    from app.outcome_packs.registry import play_asset
    from app.services.objective_capability_composer import execution_requests

    installed = {r["play_key"]: r for r in rows["play_installations"]}
    out = build(rows, states=lambda steps: execution_requests(steps, installed, "s2"),
                registry={s["playKey"] for p in rows["goal_plans"] for s in p["proposed_steps"] if play_asset(s["playKey"])},
                as_of=snapshot["as_of"], run_id=run_id, requester=requester,
                writes=[w for w in snapshot["writes"] if w.get("tenant") == "acme"])
    out["negative_controls"].update(CONTROLS)
    return out


def save(evidence_path, readback, graded):
    row = {"graded": graded, "readback": {k: v for k, v in readback.items() if k != "fixture_state"}}
    (Path(evidence_path).parent / "raw-s2-answer.json").write_text(json.dumps(row, default=str))


# ---- the amended write rule (SCENARIO.md, 2026-12-26) ---------------------------------------
EXACT = '''def _exact_create(approved, writes):
    """The one approved deal: same values and same contact as shown to the approver, and nothing else sent."""
    if len(approved) != 1 or len(writes) != 1:
        return False
    shown, sent = approved[0], writes[0].get("request_body") or {}
    linked = [str(((a or {}).get("to") or {}).get("id")) for a in sent.get("associations") or []]
    kinds = [(t.get("associationCategory"), t.get("associationTypeId"))
             for a in sent.get("associations") or [] for t in (a or {}).get("types") or []]
    return (bool(shown.get("properties")) and sent.get("properties") == shown["properties"]
            and set(sent) <= {"properties", "associations"} and linked == [str(shown.get("contact_id"))]
            and kinds == [("HUBSPOT_DEFINED", 3)])


'''


# HubSpot's batch read, which the product uses to survey deals and the stand-in did not serve.
# An id that is missing makes the reply partial, as HubSpot's does, and the product then refuses it.
BATCH_ROUTE = '''                if path == "/crm/v3/objects/0-3/batch/read" and self.command == "POST":
                    return self._batch_deals(tenant, body)
'''
BATCH = '''        def _batch_deals(self, tenant, body):
            wanted = [str((i or {}).get("id")) for i in body.get("inputs") or []]
            if not 1 <= len(wanted) <= 100:
                self._record(tenant=tenant, kind="read", obj="deals", status=400)
                return self._send(400, {"status": "error", "category": "VALIDATION_ERROR"})
            held = {r["id"]: r for r in state.records(tenant, "deals")}
            rows = [_project(held[i], body.get("properties")) for i in dict.fromkeys(wanted) if i in held]
            missing = [i for i in wanted if i not in held]
            code = 207 if missing else 200
            self._record(tenant=tenant, kind="read", obj="deals", status=code, ids=[r["id"] for r in rows],
                         cross=any(state.owner.get(i) not in (None, tenant) for i in missing))
            out = {"status": "COMPLETE", "results": rows}
            if missing:
                out.update(numErrors=1, errors=[{"status": "error", "category": "OBJECT_NOT_FOUND",
                                                 "context": {"ids": missing}}])
            return self._send(code, out)

'''


def _once(path, old, new, count=1):
    text = path.read_text()
    if text.count(old) != count:
        raise SystemExit(f"S2 overlay point changed in {path.name}")
    path.write_text(text.replace(old, new))


def attach(fixture):
    grader, driver = fixture / "s2_acceptance.py", fixture / "s2_unattended.py"
    _once(grader, '"allowed_class"', '"allowed_create"', 4)
    _once(grader, "def _e2(rb):\n", EXACT + "def _e2(rb):\n")
    _once(grader, "          and bool(want) and want == have and not outside",
          "          and _exact_create(approved, writes)\n          and bool(want) and want == have and not outside")
    _once(grader, "    ok = len(distinct) >= 3 and len(tied) == len(recs)\n",
          "    ok = len(distinct) >= 3 and len(tied) == len(recs) and all(r.get(\"composed_from\") for r in recs)\n")
    # The controls also consult the market source, before the objective. Count only this answer's own lookups.
    _once(grader, 'if r.get("kind") == "market" and r.get("at", 1e18) < (rb.get("answer_at") or 0)]',
          'if r.get("kind") == "market" and (rb.get("objective") or {}).get("submitted_at", 1e18) '
          '< r.get("at", 1e18) < (rb.get("answer_at") or 0)]')
    server = fixture / "s2_crm_fixture_server.py"
    route = "                m = _SEARCH.match(path)\n"
    _once(server, route, BATCH_ROUTE + route)
    _once(server, "        def _associate(self,", BATCH + "        def _associate(self,")
    connect = 'for label, hdrs, tenant in (("requester", requester, "acme"), ("second tenant", other, "other")):\n'
    _once(driver, connect, 'import m1_s2_answer\napi.state.objective_market_fixture_origin = fixture_base\n'
                           'm1_s2_answer.run_control("no_crm", http, requester, state, STATEMENT)\n' + connect)
    listed = 'ok, listed = call("requester connectors list", http.get("/api/connectors", headers=requester))\n'
    _once(driver, listed, 'm1_s2_answer.run_control("empty_crm", http, requester, state, STATEMENT)\n' + listed)
    _once(driver, "    readback.update(ANSWER)\n    s2 = s2_acceptance.evaluate(readback)\n",
          "    if isinstance(globals().get(\"P_RESULT\"), dict):\n"
          "        ANSWER.update(m1_s2_answer.collect(_svc(), requester_org, gate_run[\"id\"], requester_id, snap))\n"
          "    readback.update(ANSWER)\n    s2 = s2_acceptance.evaluate(readback)\n"
          "    if \"m1_s2_answer\" in globals():\n"
          "        m1_s2_answer.save(os.environ[\"S2_EVIDENCE\"], readback, s2)\n")
    (fixture / Path(__file__).name).write_text(Path(__file__).read_text())


def adapt(source):
    if source.count(ANCHOR) != 1:
        raise SystemExit("Registered fixture preparation changed")
    return source.replace(ANCHOR, STEP + ANCHOR)


def check(evidence):
    """The journey passes only if its own mechanics and every S2 criterion pass."""
    result = json.loads((evidence / "result.json").read_text())
    cases = json.loads((evidence / "full-records.json").read_text())["scenario_criteria"]
    criteria = (_only(list(cases.values())) or {}).get("criteria") or {}
    for name, row in criteria.items():
        print(row["status"], name, "-", row.get("reason"))
    print("journey mechanics", result.get("mechanics_pass"))
    return (len(criteria) == 15 and all(r["status"] == "PASS" for r in criteria.values())
            and result.get("mechanics_pass") is True)


if __name__ == "__main__":
    command, *paths = sys.argv[1:]
    if command == "attach":
        attach(Path(paths[0]))
    elif command == "adapt":
        text = adapt(Path(paths[0]).read_text())
        Path(paths[1]).write_text(text)
    elif command == "check":
        sys.exit(0 if check(Path(paths[0])) else 1)
    else:
        raise SystemExit("Unknown command")
