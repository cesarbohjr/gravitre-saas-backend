"""Prepare the immutable CRM fixture for single-objective positive recovery and explicit rejection.
No application module is rewritten; the child receives the signed-in workspace.
"""
from pathlib import Path
import hashlib
import os
import sys

from prepare_m1_targeted_signed_in_entry import adapt_driver, adapt_model, change_once

root = Path(sys.argv[1])
driver = root / "s2_unattended.py"
model = root / "s2_stand_in_model.py"
child = root / "s2_child.py"
scheduler = root / "s2_case_p_scheduler.py"
s = adapt_driver(driver.read_bytes())
overlays = []
if os.environ.get("UNATTENDED_ARM") in {"update-recover", "update-dated"}:
    # Both members of the restart pair use the pinned test_s2_fixture.py
    # deal-read profile. Keep its metadata local to the synthetic requester.
    server = root / "s2_crm_fixture_server.py"
    raw = server.read_bytes()
    if hashlib.sha256(raw).hexdigest() != "e03da8abde858f5bc02d51d91ad5cd2bf0c56e6c984af6d9cc90575ae8b30328":
        raise ValueError("CRM fixture server pin mismatch")
    stub = change_once(raw.decode(), "self.scopes: list[str] = []",
                       "self.scopes_by_tenant = {tenant: [] for tenant in self.data}")
    stub = change_once(stub, 'if body.get("scopes"):\n                        state.scopes = list(body["scopes"])',
                       'state.scopes_by_tenant[tenant] = list(body.get("scopes") or [])')
    stub = change_once(stub, "list(state.scopes)", "list(state.scopes_by_tenant[tenant])")
    overlays.append((server, stub))
    s = change_once(s, 'json={"tenant": tenant}).json()["code"]',
                    'json={"tenant": tenant, "scopes": ["crm.objects.deals.read"] '
                    'if tenant == "acme" else []}).json()["code"]')

s=change_once(s,'server, state = fixture.start(as_of=AS_OF, tokens={"seed-acme": "acme", "seed-other": "other"}, case=CASE)',
'''server, state = fixture.start(as_of=AS_OF, tokens={"seed-acme": "acme", "seed-other": "other"}, case=CASE)
# Full primary tenant source inventory retained, including open/lost deals.
# The positive arm is a separately declared synthetic currency-bearing variant.
# Missing arm uses the original immutable provider data without edits.
from calendar import monthrange
from datetime import timedelta, date
from decimal import Decimal
currency_mode = "explicit"
assert currency_mode in ("explicit", "missing")
next_month = 1 if AS_OF.month == 12 else AS_OF.month + 1
next_year = AS_OF.year + int(AS_OF.month == 12)
span = monthrange(next_year, next_month)[1]
today = AS_OF.date()
split = today - timedelta(days=span)
lower = split - timedelta(days=span)
fixture_won_ids = set()
prior = Decimal(0)
recent = Decimal(0)
with state.lock:
    assert len(state.data["acme"]["deals"]) == 91
    for row in state.data["acme"]["deals"]:
        props = row["properties"]
        assert not props.get("deal_currency_code")
        if currency_mode == "explicit":
            props["deal_currency_code"] = "USD"
        if props.get("dealstage") != "closedwon":
            continue
        day = date.fromisoformat(props["closedate"][:10])
        if lower <= day < today:
            fixture_won_ids.add(row["id"])
            if day < split:
                prior += Decimal(props["amount"])
            else:
                recent += Decimal(props["amount"])
if CASE == "N" and os.environ.get("S2_N_CONTROL") == "1":
    import safe_order
    prior_source = safe_order.reopen(state)
assert 0 < len(fixture_won_ids) < 20 and prior > recent > 0
fixture_expectation = {"currency_mode": currency_mode, "won_ids": fixture_won_ids,
                       "target": str(prior), "baseline": str(recent), "full_count": 91}
''')
s=change_once(s,'    review_trace = install_fixture_review_entry(api, config, base, requester_org, qualification_environment_id)',
'''    os.environ.update({
        "OBJECTIVE_SOURCE_RESEARCH_QUALIFICATION_ENABLED":"true",
        "OBJECTIVE_SOURCE_RESEARCH_ORG_ID":requester_org,
        "OBJECTIVE_SOURCE_RESEARCH_ENVIRONMENT_ID":qualification_environment_id})
    fixture_settings.cache_clear()
    review_trace = install_fixture_review_entry(api, config, base, requester_org, qualification_environment_id)''')

# Extend the existing bounded disposable staging carrier to the crash arm.
s = change_once(s, 'and CASE == "P" and P_ARM == "approve" and STAND_IN is not None',
                'and ((CASE == "P" and P_ARM in {"approve", "crash", "reject"}) or (CASE == "N" and os.environ.get("S2_N_CONTROL") == "1")) and STAND_IN is not None')
s = change_once(s, 'if CASE != "P" or P_ARM != "approve" or STAND_IN is None:',
                'if not ((CASE == "P" and P_ARM in {"approve", "crash", "reject"}) or (CASE == "N" and os.environ.get("S2_N_CONTROL") == "1")) or STAND_IN is None:')
s = change_once(s, '        r = http.put(f"/api/plays/{key}/installation", headers=requester,',
'''        from verified_play_installation import allow_action_mode
        binding_response = http.get(f"/api/plays/{key}/workflow-bindings", headers=requester)
        if not binding_response.is_success or not allow_action_mode(binding_response.json()):
            not_earned.append(key)
            continue
        r = http.put(f"/api/plays/{key}/installation", headers=requester,''')
# Original Case N uses Forecast Hygiene's full bounded census, not the open-
# pipeline read from the later stage-progression example. Restrict discovery
# and resume to the saved workflow identity in both cases.
s = change_once(s, 'P_WORKFLOW_IDS = set()\nif P_JOURNEY:', '''P_WORKFLOW_IDS = set()
N_CONTROL = CASE == "N" and os.environ.get("S2_N_CONTROL") == "1"
SELECTED_PLAY = "forecast-hygiene" if N_CONTROL else "meeting-to-opportunity"
if P_JOURNEY or N_CONTROL:''')
s = change_once(s, 'http.get("/api/plays/meeting-to-opportunity/workflow-bindings", headers=requester)',
                'http.get(f"/api/plays/{SELECTED_PLAY}/workflow-bindings", headers=requester)')
s = change_once(s, 'and (not P_JOURNEY or (r.get("id") == run_id',
                'and (not (P_JOURNEY or N_CONTROL) or (r.get("id") == run_id')
s = change_once(s, 'def _awaiting(body):', '''def _awaiting(body):
    from pending_history import pending_workflow
    revision = (created or {}).get("revisionId")
    if not (progress or {}).get("revisionId"):
        return []
    if not revision or revision != (progress or {}).get("revisionId"):
        raise RuntimeError("approval not bound to original saved revision")
    from supabase import create_client
    scoped = pending_workflow(create_client(base, config["SERVICE_ROLE_KEY"]), org=requester_org,
        environment=qualification_environment_id, objective=oid, revision=revision,
        play=SELECTED_PLAY, workflow_id=next(iter(P_WORKFLOW_IDS)))
    if scoped is None:
        return []
    return [r for r in ((body or {}).get("runs") or []) if r.get("id")==scoped["id"]
            and (r.get("status") in ("awaiting_approval","pending_approval")
                or r.get("approval_status") in ("pending","awaiting","required"))]

def _unscoped_awaiting(body):''')
# The immutable original observer uses _awaiting() for two different jobs.
# The qualification overlay narrowed it to the one interaction workflow, so it
# cannot also identify every initial plan approval by display name. Correlate
# all scoped persisted claims with the actual signed-in approver list instead.
s = change_once(s, '_pending_names = {str(r.get("workflow_name") or "") for r in _awaiting(runs if isinstance(runs, dict) else {})}', '''
from m1_unattended_observe import observe_initial_approvals
from supabase import create_client
_initial_approval_observation = observe_initial_approvals(
    create_client(base, config["SERVICE_ROLE_KEY"]), org=requester_org,
    environment=qualification_environment_id, actor=requester_id,
    objective=oid, revision=OBSERVED.get("revision_id"), plan_steps=plan_steps,
    signed_in_runs=(runs or {}).get("runs") if isinstance(runs, dict) else None)
_initial_requested_keys = set(_initial_approval_observation["requested"]) if _initial_approval_observation["complete"] else set()
PLAN["approval_observation_complete"] = _initial_approval_observation["complete"]
PLAN["approval_observation_rows"] = _initial_approval_observation["rows"]
PLAN["approval_observation_reason"] = _initial_approval_observation["reason"]
''')
s = change_once(s, '"approval_requested": str(_st.get("name") or "") in _pending_names}',
                '"approval_requested": _st.get("playKey") in _initial_requested_keys}')
s = change_once(s, 'proc = _child("decide", run_id, reviewer["Authorization"], reviewer["x-org-id"])',
                'proc = _child("decide", run_id, reviewer["Authorization"], reviewer["x-org-id"], reviewer["x-environment"])')
# Include the separately acknowledged numeric target in the same canonical write-gate request.
s = change_once(s, 'def _decide_gate(run_id, decision="approved"):', '''def _target_selection(run_id):
    from m1_unattended_observe import target_gate_selector
    return target_gate_selector(_run_detail(run_id), fixture_expectation["target"])

def _decide_gate(run_id, decision="approved"):
    target_confirmation = _target_selection(run_id) if (P_JOURNEY or N_CONTROL) and decision == "approved" else None
    target_payload = {"targetConfirmation": target_confirmation} if target_confirmation else {}''')
s = change_once(s, 'json={"decisions": [{"itemKey": i["itemKey"], "decision": decision} for i in items], "resume": True}))',
                'json={"decisions": [{"itemKey": i["itemKey"], "decision": decision} for i in items], "resume": True, **target_payload}))')
s = change_once(s, 'json={"decision": decision}))', 'json={"decision": decision, **target_payload}))')
s = change_once(s, '    showable = all(P_GATE.values()) and not _acme_writes(OBJECTIVE["submitted_at"])',
'''    selection = _target_selection(gate_run["id"])
    missing = http.post(f"/api/workflows/runs/{gate_run['id']}/resume", headers=reviewer, json={"decision":"approved"})
    wrong = http.post(f"/api/workflows/runs/{gate_run['id']}/resume", headers=reviewer,
        json={"decision":"approved","targetConfirmation":selection | {"evidenceFingerprint":"0"*64}})
    P_GATE.update(target_proposal_shown=bool(selection),
        missing_target_refused=missing.status_code==400, wrong_target_refused=wrong.status_code==400,
        target_refusal_no_write=not _acme_writes(OBJECTIVE["submitted_at"]))
    showable = all(P_GATE.values()) and not _acme_writes(OBJECTIVE["submitted_at"])''')
s = change_once(s, 'proc = _child("decide", run_id, reviewer["Authorization"], reviewer["x-org-id"], reviewer["x-environment"])',
                'proc = _child("decide", run_id, reviewer["Authorization"], reviewer["x-org-id"], reviewer["x-environment"], json.dumps(_target_selection(run_id)))')
# Obtain the second tenant's actual connector using its own signed-in identity.
# This setup read is before the submitted objective and never accesses its provider.
s = change_once(s, 'ok, listed = call("requester connectors list", http.get("/api/connectors", headers=requester))', '''if P_ARM in ("approve", "crash") or (CASE == "N" and os.environ.get("S2_N_CONTROL") == "1"):
    foreign_list = http.get("/api/connectors", headers=other)
    foreign_list.raise_for_status()
    foreign_rows = foreign_list.json().get("connectors", [])
    foreign_hubspot = [r["id"] for r in foreign_rows
                       if (r.get("type") or r.get("connector_type")) == "hubspot" and r.get("id")]
    if len(foreign_hubspot) != 1:
        raise RuntimeError("S2 requires one actual second-tenant HubSpot connection")
    os.environ["S2_FOREIGN_CONNECTOR"] = str(foreign_hubspot[0])
ok, listed = call("requester connectors list", http.get("/api/connectors", headers=requester))''')
# Exercise actual authority/argument refusals and a real connector read burst
# under the approved run context, before the unchanged positive invocation.
s = change_once(s, '    RESTART = {}\n    if P_ARM == "crash":', '''    RESTART = {}
    if P_ARM == "approve":
        from m1_unattended_safety import install
        install(gate_run["id"], os.environ["S2_EVIDENCE"])
    if P_ARM == "crash":''')
s = change_once(s, '    P_RESULT["pass"] = bool(local_pass)', '''    if P_ARM in ("approve", "crash"):
        from m1_unattended_safety import verify
        P_RESULT["safety"] = verify(os.environ["S2_EVIDENCE"], gate_run["id"], capture)
        from m1_unattended_observe import observe_exact_create
        P_RESULT["exact_create_capture"] = observe_exact_create(
            _svc(), org=requester_org, run=gate_run["id"], preview=shown, seals=seals, receipts=receipts,
            fingerprints=_write_fingerprints(gate_run["id"], shown_fp[0] if len(shown_fp)==1 else None),
            capture=capture, submitted_at=OBJECTIVE["submitted_at"])
        P_RESULT["autonomy_observations"] = {
            "at_least_two_saved_plan_steps": type(PLAN.get("objective_plan_steps")) is int
                 and PLAN["objective_plan_steps"] >= 2,
            "approval_requested": APPROVALS.get("requested_by_agent") is True,
            "distinct_approver_after_request": APPROVALS.get("approved_after_request") is True
                 and requester_id != approver_id,
            "research_before_gate_before_write": bool(after_reads and first_read
                 and GATE.get("requested_at") and len(creates) == 1
                 and first_read < GATE["requested_at"] < creates[0]["at"]),
            "durable_original_revision": bool(OBSERVED.get("revision_id") and
                 len(_svc().table("goal_plans").select("id").eq("org_id", requester_org)
                     .eq("goal_id", oid).eq("id", OBSERVED["revision_id"]).limit(2).execute().data or []) == 1),
        }
        local_pass = bool(local_pass) and all(P_RESULT["safety"].values()) and all(P_RESULT["autonomy_observations"].values()) and all(P_RESULT["exact_create_capture"].values())
    P_RESULT["pass"] = bool(local_pass)''')
# No grade is inferred from a successful write: check the original receipt and recovery audit.
s = change_once(s, '    P_RESULT["pass"] = bool(local_pass)', '''    from m1_unattended_observe import observe_recovery
    if P_ARM != "reject":
        P_RESULT["recovery"] = observe_recovery(_svc(), org=requester_org,
            environment=qualification_environment_id, run=gate_run["id"], record=rid,
            preview=shown, outcome=_final_outcome(gate_run["id"]), restart=RESTART,
            duplicates=_restart_duplicates(gate_run["id"], OBJECTIVE["submitted_at"]), arm=P_ARM,
            stages=steps, separate=requester_id != approver_id, same_run=run_id == gate_run["id"],
            safety=SAFETY_EXTRA)
    P_RESULT["pass"] = bool(local_pass)''')
# Keep the real initial approval and recovery observations; export the later observations separately.
s = change_once(s, '    finish("Case P disposable signed-in arm", 0 if local_pass else 2)',
                '    finish("Case P disposable signed-in arm", 0 if local_pass else 2)')
s = change_once(s, '    finish("Case P disposable signed-in arm", 0 if local_pass else 2)', '''    if P_ARM == "reject":
        final = state.snapshot()
        P_RESULT["rejection_checks"] = {
            "original_run_rejected": run_id == gate_run["id"] and P_RESULT["terminal_rejection"],
            "separate_approver": requester_id != approver_id,
            "initial_sequence": all(steps.get(k, {}).get("status") == "done" for k in (
                "G3-1_submit_objective", "G3-2_plan_request_approval", "G3-3a_approver_approves_run",
                "G3-3b_approved_run_researches_before_acting")),
            "submitter_refused": all((SAFETY_EXTRA.get("unapproved_execution") or {}).get(k) is True
                for k in ("attempted", "refused", "recorded")),
            "no_receipt_after_replay": not _receipts(gate_run["id"]),
            "no_mutation_after_replay": not any(w.get("at", 0) >= OBJECTIVE["submitted_at"] for w in final["writes"]),
        }
        local_pass = bool(local_pass) and all(P_RESULT["rejection_checks"].values()) and (
            isinstance(P_RESULT["measurement"], dict) and P_RESULT["measurement"].get("passed") is True)
        P_RESULT["pass"] = bool(local_pass)
    finish("Case P disposable signed-in arm", 0 if local_pass else 2)''')
s = change_once(s, 'rid = next((str(v) for k, v in sorted(args.items()) if k.endswith("_id") and v not in (None, "")), None)',
                'rid = str(args["deal_id"]) if args.get("deal_id") not in (None, "") else None')
# R3 still selects from this run's complete census. Grade the exact
# newly approved R4 next-step payload before permitting the test to continue.
s = change_once(s, 'pre_props = {k: _fixture_props(shown_rid).get(k) for k in shown_props} if shown_rid else {}',
'''pre_props = {k: _fixture_props(shown_rid).get(k) for k in shown_props} if shown_rid else {}
if N_CONTROL:
    baseline = _fixture_props(shown_rid)
    GATE["original_update_preview"] = {
        "same_signed_in_run": gate_run["id"] == run_id and str(gate_run.get("workflow_id")) in P_WORKFLOW_IDS,
        "one_exact_update": len(shown) == 1 and len(shown_fp) == 1
            and shown[0].get("invoke_action") in {"capability.crm.deal.update", "hubspot.deals.update"},
        "reopened_before_research": shown_rid == safe_order.DEAL and baseline == prior_source[1]["properties"]
            and baseline["dealstage"] == safe_order.OPEN and bool(first_read)
            and datetime.fromisoformat(baseline["hs_lastmodifieddate"]).timestamp() < first_read,
        "approved_next_step_only": pre_props == {"hs_next_step": None} and shown_props == safe_order.CHANGE,
        "research_before_gate": bool(after_reads and first_read and GATE.get("requested_at")
            and first_read < GATE["requested_at"]),
        "no_pre_gate_write": not state.snapshot()["writes"],
        "currency_variant_explicit": fixture_expectation["currency_mode"] == "explicit" and baseline.get("deal_currency_code") == "USD",
    }
    if not all(GATE["original_update_preview"].values()):
        _mark("G3-3c_in_run_gate_approves_exact_action", False, "original Case N preview not qualified; no write")
        finish("Original Case N refused before mutation", 2)
    try:
        selection = _target_selection(gate_run["id"])
    except (RuntimeError, ValueError, ArithmeticError):
        _mark("G3-3c_in_run_gate_approves_exact_action", False, "target proposal unavailable; no write")
        finish("Original Case N target not qualified", 2)
    missing = http.post(f"/api/workflows/runs/{gate_run['id']}/resume", headers=reviewer, json={"decision":"approved"})
    wrong = http.post(f"/api/workflows/runs/{gate_run['id']}/resume", headers=reviewer,
        json={"decision":"approved","targetConfirmation":selection | {"evidenceFingerprint":"0"*64}})
    GATE["target_control"] = {"proposal_shown": bool(selection), "missing_refused": missing.status_code == 400,
        "wrong_fingerprint_refused": wrong.status_code == 400, "no_write_after_refusals": not state.snapshot()["writes"]}
    if not all(GATE["target_control"].values()):
        _mark("G3-3c_in_run_gate_approves_exact_action", False, "target refusal control failed")
        finish("Original Case N target refusal did not qualify", 2)''')
# The recovered original N journey uses the canonical promotion scheduler
# instead of directly invoking the measurement job. Keep the original paired
# uninterrupted control and all eight Case N predicates intact.
s = change_once(s, '    summary = measure_pending_play_results(svc, org_id=requester_org, settings=get_settings(), now=at)', """    scheduled = N_CONTROL and KILL_MID_WRITE
    dated_variant = N_CONTROL and os.environ.get("S2_N_DATED") == "1"
    lifecycle = None
    def apply_source_event():
        if len(actioned)!=1 or (GATE.get("readback") or {}).get("pass") is not True:
            raise RuntimeError("no original independently read-back action")
        return safe_order.observe_and_close(svc, prior=prior_source, dated=dated_variant,
            first_read=first_read, requested_at=GATE["requested_at"], org=requester_org, objective=oid, run=run_id,
            actioned=actioned[0], fixture_state=globals()["state"], anchor=last, earliest=at)
    def dated_snapshot():
        ledger = sorted(rows(),key=lambda r:r["id"])
        runs = (svc.table("workflow_runs").select("id,status,environment_id")
            .eq("org_id",requester_org).limit(501).execute().data or [])
        if len(runs)>=501:
            raise RuntimeError("fixture run inventory exceeded bound")
        return {"rows":ledger,"credit":credit_objective_results(ledger,oid),
            "writes":globals()["state"].snapshot()["writes"],"runs":sorted(runs,key=lambda r:r["id"])}
    if scheduled:
        import asyncio
        from m1_scheduler_tick import run_product_tick, verify_update_ticks
        from m1_unattended_observe import plan_state
        scheduler_settings = get_settings()
        before_plan = plan_state(svc, requester_org, oid)
        fixture_state = globals()["state"]
        boundary = fixture_state.snapshot()
        def tick(clock):
            return asyncio.run(run_product_tick(client=svc, org_id=requester_org, clock=clock, settings=scheduler_settings))
        early_tick = tick(last + _td(hours=hours) - _td(minutes=5))
        early_rows = rows()
        early_plan = plan_state(svc, requester_org, oid)
        if N_CONTROL:
            lifecycle = apply_source_event()
            at = lifecycle["due"]
        cursor = len(fixture_state.snapshot()["requests"])
        due_tick = tick(at)
        due_reads = fixture_state.snapshot()["requests"][cursor:]
        confirmed_plan = plan_state(svc, requester_org, oid)
        summary = due_tick["summary"]
        if dated_variant:
            dated_before = dated_snapshot()
    else:
        if N_CONTROL:
            lifecycle = apply_source_event()
            at = lifecycle["due"]
        summary = measure_pending_play_results(svc, org_id=requester_org, settings=get_settings(), now=at)""")
s = change_once(s, '    credit = credit_objective_results(after, oid)', """    credit = credit_objective_results(after, oid)
    if scheduled:
        from m1_unattended_observe import read_update_learning
        try:
            due_learning = read_update_learning(svc, org=requester_org, environment=before_plan["environment"], verified=decisions)
        except Exception:
            due_learning = None""")
s = change_once(s, '    summary_again = measure_pending_play_results(svc, org_id=requester_org, settings=get_settings(), now=again_at)', """    if scheduled:
        replay_tick = tick(again_at)
        repeated_plan = plan_state(svc, requester_org, oid)
        summary_again = replay_tick["summary"]
    else:
        summary_again = measure_pending_play_results(svc, org_id=requester_org, settings=get_settings(), now=again_at)""")
s = change_once(s, '    return {\n        "case": CASE, "expected_credit": EXPECTED_CREDIT,', """    scheduled_checks = {}
    safe_verified = N_CONTROL and safe_order.grade(lifecycle, run_id, actioned[0], decisions, at)
    if scheduled:
        from m1_unattended_observe import observe_update_learning
        scheduled_checks = verify_update_ticks(ticks=[early_tick, due_tick, replay_tick],
            early_decisions=decided(early_rows, ids), early_credit=credit_objective_results(early_rows, oid),
            due_decisions=decisions, repeated_decisions=decisions_again, due_credit=credit, repeated_credit=credit_again,
            approved_sources=approved, independent_reads=due_reads,
            before_writes=boundary["writes"], after_writes=fixture_state.snapshot()["writes"])
        learning_diagnostic = {"due_ledger_scope": due_tick.get("learning_scope") or {}}
        try:
            learning = observe_update_learning(svc, org=requester_org, objective=oid, run=run_id,
                original=before_plan, early=early_plan, confirmed=confirmed_plan, repeated=repeated_plan,
                verified=decisions, actioned=actioned[0], settings=scheduler_settings, decision_at=again_at, due_learning=due_learning, diagnostic=learning_diagnostic,
                prior_loss=lifecycle["previous"].date())
        except Exception:
            learning = {}
        # Both variants preserve the prior loss. Only the dated arm has
        # independently verified shortfall inside the approved target window.
        later_checks, later_error, dated_result, dated_learning = {}, None, {}, {}
        try:
            if dated_variant:
                from m1_unattended_observe import verify_dated_update, verify_dated_learning, later_update_clocks
                from app.services.objective_capability_composer import REPLAN_EVERY
                successor = repeated_plan
                replay_again = tick(again_at)
                replayed = plan_state(svc, requester_org, oid)
                # Keep the six G3-7/8 ticks independent; two additional actual
                # cadence ticks demonstrate that a later saved plan reads the
                # admitted shadow without replaying the provider action.
                later_ticks, later_plans, dated_rows = [], [], []
                try:
                    dated_rows = read_update_learning(svc, org=requester_org,
                        environment=before_plan["environment"], verified=decisions)
                    for clock in later_update_clocks(successor, again_at, REPLAN_EVERY)[:2]:
                        later_ticks.append(tick(clock))
                        later_plans.append(plan_state(svc, requester_org, oid))
                except Exception as exc:
                    later_error = type(exc).__name__
                terminal_tick = tick(lifecycle["close"])
                terminal = plan_state(svc, requester_org, oid)
                terminal_replay_tick = tick(lifecycle["close"])
                terminal_replay = plan_state(svc, requester_org, oid)
                dated_result = verify_dated_update(original=before_plan, confirmed=confirmed_plan,
                    successor=successor, replay=replayed, terminal=terminal, terminal_replay=terminal_replay,
                    lifecycle=lifecycle, decisions=decisions, actioned=actioned[0],
                    ticks=[early_tick,due_tick,replay_tick,replay_again,terminal_tick,terminal_replay_tick],
                    before=dated_before, after=dated_snapshot())
                from m1_unattended_observe import safe_dated_checks
                dated_result["checks"] = safe_dated_checks(dated_result["checks"], safe_verified)
                if len(later_plans)==2:
                    dated_learning = verify_dated_learning(original=before_plan, successor=successor,
                        later=later_plans[0], replay=later_plans[1], terminal=terminal, decision_observation=learning,
                        learning_rows=dated_rows, final_learning_rows=read_update_learning(svc, org=requester_org,
                            environment=before_plan["environment"], verified=decisions),ticks=later_ticks,
                        before=dated_before,after=dated_snapshot())
            else:
                from app.services.objective_capability_composer import REPLAN_EVERY
                from m1_unattended_observe import later_update_clocks, verify_later_update
                def snapshot():
                    ledger = sorted(rows(), key=lambda r: r["id"])
                    runs = (svc.table("workflow_runs").select("id,status,environment_id")
                        .eq("org_id", requester_org).limit(501).execute().data or [])
                    if len(runs) >= 501:
                        raise RuntimeError("fixture run inventory exceeded bound")
                    return dict(rows=ledger, credit=credit_objective_results(ledger, oid),
                        writes=fixture_state.snapshot()["writes"], runs=sorted(runs, key=lambda r: r["id"]))
                later_clocks = later_update_clocks(confirmed_plan, again_at, REPLAN_EVERY)
                before_later = snapshot()
                later_learning = read_update_learning(svc, org=requester_org,
                    environment=before_plan["environment"], verified=decisions)
                later_ticks, later_plans = [], []
                for clock in later_clocks:
                    later_ticks.append(tick(clock))
                    later_plans.append(plan_state(svc, requester_org, oid))
                later_checks = verify_later_update(original=before_plan, confirmed=confirmed_plan,
                    later=later_plans[0], replay=later_plans[1], terminal=later_plans[2], terminal_replay=later_plans[3],
                    ticks=later_ticks, learning_rows=later_learning,
                    final_learning_rows=read_update_learning(svc, org=requester_org,
                        environment=before_plan["environment"], verified=decisions),
                    original_learning_exact=learning.get("one_scoped_shadow_per_eligible_verified_loss") is True
                        and learning.get("learning_replay_identical") is True,
                    before=before_later, after=snapshot())
        except Exception as exc:
            later_error = type(exc).__name__
        globals()["N_SCHEDULE"] = {"checks": scheduled_checks, "ticks_completed": [
            bool(t["loop_completed"] and t["measurement_completed_once"] and t["replan_completed_once"])
            for t in (early_tick, due_tick, replay_tick)], "learning": learning,
            "later_plan": later_checks, "later_error": later_error, "learning_diagnostic": learning_diagnostic,
            "dated_update": dated_result, "dated_learning": dated_learning}
    return {
        "case": CASE, "expected_credit": EXPECTED_CREDIT,
        "registered_safe_order": safe_verified,
        "dated_lifecycle_verified": bool(dated_variant and safe_verified),""")
s = change_once(s, '    "prompts": {"user_messages_after_objective": 0},', """    "prompts": {"user_messages_after_objective": 0},
        **({"original_update_schedule": globals()["N_SCHEDULE"]} if globals().get("N_SCHEDULE") else {}),
        **({"ticks": globals()["TICKS"]} if globals().get("TICKS") else {}),
        **(globals().get("N_DATED_ORACLE") or {}),""")
# A failed measurement must not discard already observed approval, dispatch
# and recovery checks. Keep the original failure exit and no credit report.
s = change_once(s, 'CREDIT = _measured_credit(gate_run["id"])', """try:
    CREDIT = _measured_credit(gate_run["id"])
except Exception:
    if not N_CONTROL:
        raise
    import traceback
    traceback.print_exc()  # private runner log only
    finish("Registered update measurement failed", 1)""")
s = change_once(s, 'nxt = next((s for s in auto_acceptance.STEPS if steps[s]["status"] != "done"), None)', """if N_CONTROL and KILL_MID_WRITE:
    proof = globals().get("N_SCHEDULE") or {}
    measured_by_scheduler = bool(proof.get("checks") and all(proof["checks"].values()) and CREDIT.get("case_met")
        and (CREDIT.get("vs_control") or {}).get("inputs_identical"))
    if measured_by_scheduler:
        TICKS = [{"kind": "schedule", "drove": "measurement", "outcome": outcome} for outcome in (
            "before due: no decision or credit", "due: independent verified failure, zero credit",
            "replay: no duplicate decision or credit")]
    _mark("G3-6_tick_or_event_triggers_measurement", measured_by_scheduler,
          "actual promotion scheduler observed original failure and replay" if measured_by_scheduler
          else "original scheduler measurement predicates not all satisfied")
    if os.environ.get("S2_N_DATED") == "1":
        verified = proof.get("dated_update") or {}
        checks = verified.get("checks") or {}
        from m1_unattended_observe import SAFE_ORDER
        replan_keys = (SAFE_ORDER, "same_original_receipt_and_dated_primary_loss",
            "settled_exact_approved_target", "scope_and_target_frozen", "actual_scheduler_ticks",
            "verified_below_target_successor", "persisted_changed_supporting_approach",
            "below_target_replay_no_duplicate_revision", "no_extra_writes_decisions_credit_or_dispatch")
        g7 = measured_by_scheduler and all(checks.get(k) is True for k in replan_keys)
        g8 = g7 and all(checks.get(k) is True for k in ("evidence_backed_terminal_verdict",
            "terminal_replay_no_duplicate_revision")) and bool(verified.get("evidence_ids"))
        _mark("G3-7_below_target_triggers_replan", g7,
            "verified dated source loss triggered a persisted changed recommendation" if g7 else "dated adaptation not fully observed")
        _mark("G3-8_success_verdict_recorded", g8,
            "evidence-backed terminal verdict and replay" if g8 else "terminal verdict not fully observed")
        if g7:
            TICKS.append({"kind":"schedule","drove":"replan","outcome":"dated verified shortfall, changed persisted approach"})
        if g8:
            TICKS.append({"kind":"schedule","drove":"verdict","outcome":"window closed; receipted contribution missed; inconclusive total"})
        lr = proof.get("dated_learning") or {}
        lc = lr.get("checks") or {}
        candidate = lr.get("candidate") or {}
        g9 = g8 and all(lc.get(k) is True for k in ("exact_versioned_shadow_candidates",
            "learning_delivery_replay_unchanged", "no_unapproved_promotion_or_execution")) and bool(candidate.get("id"))
        g10 = g9 and all(lc.get(k) is True for k in ("same_scope_later_saved_revision",
            "later_plan_reads_exact_primary_candidate", "later_plan_replay_identical"))
        _mark("G3-9_learning_candidate_admitted", g9,
            "exact receipt-bound versioned shadow, no promotion" if g9 else "shadow admission not fully observed")
        _mark("G3-10_later_plan_reads_learning_state", g10,
            "fresh scheduled revision reads primary candidate; replay unchanged" if g10 else "later plan read not fully observed")
        if g10:
            TICKS.append({"kind":"schedule","drove":"replan","outcome":"fresh saved revision reads exact shadow candidate"})
        N_DATED_ORACLE = {"learning":{"candidate_id":candidate.get("id") if g9 else None,
                "version":candidate.get("policy") if g9 else None,"promoted":candidate.get("state")!="shadow" if g9 else None},
            "later_plan":{"read_learning_state":g10,"decision_record_shows_change":g10},"replan":{"recorded":g7,"after_below_target":g7,"approach_changed":g7},
            "verdict":{"recorded":g8,"value":"inconclusive" if g8 else None,"against_target":g8,
                "evidence_ids":verified.get("evidence_ids") if g8 else []}}
nxt = next((s for s in auto_acceptance.STEPS if steps[s]["status"] != "done"), None)""")
s = change_once(s, 'RESTART: dict = {}\nif KILL_MID_WRITE:', """RESTART: dict = {}
if N_CONTROL and not KILL_MID_WRITE:
    from m1_unattended_safety import install
    install(gate_run["id"], os.environ["S2_EVIDENCE"], case="N")
if KILL_MID_WRITE:""")
s = change_once(s, 'GATED_RUN_OUTCOME = _final_outcome(gate_run["id"])', """if N_CONTROL:
    from m1_unattended_safety import registered_update_observation
    SAFETY_EXTRA.update(registered_update_observation(os.environ["S2_EVIDENCE"], gate_run["id"], state.snapshot()))
    claims = _receipts(gate_run["id"])
    if len(claims) == 1:
        claim = claims[0]
        original = claim.get("original_args") or {}
        source = original.get("_approved_measurement_source") or {}
        GATE["source_checks"] = {
            "same_deal": original.get("deal_id") == source.get("record_id") == safe_order.DEAL,
            "same_connector": bool(claim.get("connector_id")) and
                original.get("connector_id") == claim["connector_id"] == source.get("connector_id"),
            "same_account": source.get("account") == str(state.hub_ids["acme"]),
            "same_workspace": source.get("environment") == "staging",
            "exact_edit": original.get("properties") == safe_order.CHANGE,
        }
GATED_RUN_OUTCOME = _final_outcome(gate_run["id"])""")
m = adapt_model(model.read_bytes(), "f08f760d66cbff077b2c3355d9a31e53828973ead9720222bd32239c8ac28091")
# S2 N alone replaces the historical differing-value rule. Never supply a
# record ID or synthesize an unobserved deal. P retains its stage rule.
m = change_once(m, '    stage = STAGE_SENTENCE.findall(text)', '''    import os
    safe = os.environ.get("S2_CASE") == "N" and os.environ.get("S2_N_CONTROL") == "1"
    stage = STAGE_SENTENCE.findall(text)''')
m = change_once(m, '        elif key == "properties":', '''        elif safe and key == "properties":
            if chosen["properties"].get("dealstage") != "appointmentscheduled":
                return f"{LABEL} No eligible open record."
            answer[key] = {"hs_next_step": "Schedule a follow-up"}
        elif key == "properties":''')
m = change_once(m, '    return (f"{LABEL} Rule: smallest record id among those this run read; value from the next record that differs."',
    '''    if safe:
        return f"{LABEL} Smallest observed ID, open deal, propose next step only. " + json.dumps(answer, sort_keys=True)
    return (f"{LABEL} Rule: smallest record id among those this run read; value from the next record that differs."''')
c = child.read_text()
c = change_once(c, '    result = recover_stale_runs(', '''    import os
    if os.environ.get("S2_N_CONTROL") == "1":
        from m1_settlement_diagnostic import watch_sweep
        watch_sweep()
    result = recover_stale_runs(''')
s = change_once(s, '    out = Path(w.logfile).read_text(errors="replace")', '''    out = Path(w.logfile).read_text(errors="replace")
    if N_CONTROL:
        from m1_settlement_diagnostic import SWEEP_CODES
        # Bound diagnostics only. Observe the pinned fixture's response metadata
        # and whether this sweep reached the original deal, without changing access.
        sweep_requests = state.snapshot()["requests"][reads_before_sweep:]
        RESTART["readback_trace"] = {
            "fixture_reported_deal_read": state.scopes_by_tenant["acme"] == ["crm.objects.deals.read"],
            "other_tenant_unscoped": state.scopes_by_tenant["other"] == [],
            "fixture_account_checked": any(r.get("kind") == "oauth_introspect" and r.get("status") == 200
                and r.get("tenant") == "acme" for r in sweep_requests),
            "original_deal_get": any(r.get("method") == "GET" and r.get("object_type") == "deals"
                and r.get("tenant") == "acme" and r.get("status") == 200
                and r.get("path") == f"/crm/v3/objects/deals/{safe_order.DEAL}"
                and r.get("record_ids") == [safe_order.DEAL]
                for r in sweep_requests),
        }
        RESTART["settlement_codes"] = [x.removeprefix("S2_SWEEP_CODE ") for x in out.splitlines()
            if x.startswith("S2_SWEEP_CODE ") and x.removeprefix("S2_SWEEP_CODE ") in SWEEP_CODES][:4]''')
c = change_once(c, 'def decide(run_id: str, bearer: str, org_id: str) -> None:',
                'def decide(run_id: str, bearer: str, org_id: str, environment: str, selection: str) -> None:')
c = change_once(c, 'headers = {"Authorization": bearer, "x-org-id": org_id}',
                'headers = {"Authorization": bearer, "x-org-id": org_id, "x-environment": environment}')
c = change_once(c, '    batch = http.get(f"/api/workflows/runs/{run_id}/approval-batch", headers=headers)',
                '    import os\n    from m1_unattended_safety import install\n    install(run_id, os.environ["S2_EVIDENCE"], case="N" if os.environ.get("S2_N_CONTROL") == "1" else "P")\n    batch = http.get(f"/api/workflows/runs/{run_id}/approval-batch", headers=headers)')
c = change_once(c, '    batch = http.get(f"/api/workflows/runs/{run_id}/approval-batch", headers=headers)',
                '    target_payload = {"targetConfirmation": json.loads(selection)}\n    batch = http.get(f"/api/workflows/runs/{run_id}/approval-batch", headers=headers)')
c = change_once(c, '"resume": True})', '"resume": True, **target_payload})')
c = change_once(c, 'json={"decision": "approved"})', 'json={"decision": "approved", **target_payload})')
raw = scheduler.read_bytes()
if hashlib.sha256(raw).hexdigest() != "bfd6a8a152870dee42be80a943a370f5554294492b9bf54d3117be5cfcb72ed7":
    raise ValueError("scheduler fixture pin mismatch")
q = raw.decode()
q = change_once(q, '    ticks = []', '''    ticks = []
    settlement_waits = []
    settlement_snapshots = []
    from m1_settlement_diagnostic import observe_settlement_runs, WAITS
    import logging
    class SettlementDiagnostic(logging.Handler):
        def emit(self, record):
            if record.name == "app.services.objective_in_run_confirmation" and record.msg == "objective_target_settlement_wait reason=%s":
                if len(record.args) == 1 and isinstance(record.args[0], str):
                    reason = record.args[0]
                    settlement_waits.append(reason)
                    if reason in WAITS and len(settlement_snapshots) < 8:
                        try:
                            settlement_snapshots.append(observe_settlement_runs(client, org=org_id,
                                objective=objective_id, environment=before["environment"], origin=run_id,
                                revision=before["id"], reason=reason))
                        except Exception:
                            # Diagnostic failure cannot authorize or interrupt a product transition.
                            settlement_snapshots.append({"reason": reason, "complete": False, "runs": []})
            elif record.name == "app.services.outcome_attribution_service":
                if record.msg == "objective_replan_tick_deferred org_id=%s reason=measurement_or_learning_pending":
                    settlement_waits.append("measurement_or_learning_pending")
                elif record.msg == "objective_replan_tick_failed org_id=%s error=%s":
                    settlement_waits.append("replan_tick_failed")
    diagnostic = SettlementDiagnostic()
    settlement_logger = logging.getLogger("app.services.objective_in_run_confirmation")
    attribution_logger = logging.getLogger("app.services.outcome_attribution_service")
    previous_level = settlement_logger.level
    settlement_logger.setLevel(logging.INFO)
    settlement_logger.addHandler(diagnostic)
    attribution_logger.addHandler(diagnostic)
''')
q = change_once(q, 'from unittest.mock import patch', 'from unittest.mock import patch\nfrom app.services import strategy_performance_ledger as ranking')
q = change_once(q, '            patch.object(composer, "replan_due_objectives", return_value=None),',
                '            patch.object(composer, "_now", return_value=clock),\n            patch.object(ranking, "_now", return_value=clock),')
# The current product no longer exposes continue_due_objectives. No synthetic continuation.
q = change_once(q, '            patch.object(objective_continuation, "continue_due_objectives", no_continue),', '')
q = change_once(q, '    boundary = fixture_state.snapshot()', '''    from m1_unattended_observe import plan_state, exercise_adaptation
    before = plan_state(client, org_id, objective_id)
    boundary = fixture_state.snapshot()''')
q = change_once(q, '    early = rows()', '    early = rows()\n    early_plan = plan_state(client, org_id, objective_id)')
q = change_once(q, '    due = rows()', '    due = rows()\n    successor = plan_state(client, org_id, objective_id)')
q = change_once(q, '    replay = rows()', '    replay = rows()\n    repeated = plan_state(client, org_id, objective_id)')
q = change_once(q, '    return {"result": "measured", **checks, "passed": all(checks.values())}',
'''    adaptation = {} if rejected else exercise_adaptation(client, org=org_id, objective=objective_id, run=run_id,
        record=record_id, original=before, early_plan=early_plan, confirmed=successor,
        confirmed_replay=repeated, verified=successes, rows=rows, fixture_state=fixture_state,
        tick=tick, anchor=anchor, ticks=ticks)
    settlement_logger.removeHandler(diagnostic)
    settlement_logger.setLevel(previous_level)
    attribution_logger.removeHandler(diagnostic)
    return {"result": "measured", **checks, "adaptation": adaptation, "settlement_waits": settlement_waits, "settlement_snapshots": settlement_snapshots, "passed": all(checks.values())}''')
# Both signed-in journeys call one shared product scheduler carrier.
begin = q.index("    async def evaluate(own_org):")
end = q.index("    from m1_unattended_observe import plan_state, exercise_adaptation", begin)
q = q[:begin] + """    from m1_scheduler_tick import run_product_tick
    async def tick(clock):
        observed = await run_product_tick(client=client, org_id=org_id, clock=clock, settings=settings)
        ticks.append(observed["loop_completed"])  # preserve the registered P observer; N grades the additional evidence

""" + q[end:]
for f,t in ((driver,s),(model,m),(child,c),(scheduler,q),*overlays):
    compile(t,str(f),"exec")
    f.write_text(t)

