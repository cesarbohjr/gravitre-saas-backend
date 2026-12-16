"""Build serial history from the already-qualified signed-in Case P driver."""
import ast
from datetime import datetime, timezone
from pathlib import Path

START='OBJECTIVE["submitted_at"] = time.time()'
END='    finish("Case P disposable signed-in arm", 0 if local_pass else 2)'

# Fixture-only logical time. Advanced exclusively by the registered scheduler
# ticks, never inferred from ledger rows. Keep ranking reads monotonic between
# distinct synthetic journeys while each run's own due-clock tests stay intact.
_qualification_clock = None

def advance_qualification_clock(at):
    global _qualification_clock
    if not isinstance(at, datetime) or at.utcoffset() is None:
        raise ValueError("aware qualification tick required")
    if _qualification_clock is None or at > _qualification_clock:
        _qualification_clock = at

def qualification_now():
    wall = datetime.now(timezone.utc)
    return max(wall, _qualification_clock) if _qualification_clock is not None else wall

def duplicate_scope_refused(status, body):
    if status != 409 or not isinstance(body,dict):
        return False
    detail=body.get("detail")
    if not isinstance(detail,dict):
        return False
    if detail.get("code")=="conflicting_active_objective":
        return True
    return (detail.get("code")=="continuation_not_ready"
            and type(detail.get("reasons")) is list
            and detail["reasons"]==["conflicting_active_objective"])

def prepare(driver, *, limit=2):
    if type(limit) is not int or limit != 4 or driver.count(START)!=1 or driver.count(END)!=1:
        raise ValueError("unexpected serial cohort source")
    boundary='        r = http.put(f"/api/plays/{key}/installation", headers=requester,'
    if driver.count(boundary)!=1:
        raise ValueError("setup action-mode seam changed")
    driver=driver.replace(boundary,'''        if P_JOURNEY and os.environ.get("S2_SERIAL_HISTORY") == "1" and TARGET_MODE=="ACT WITH APPROVAL":
            from verified_play_installation import allow_action_mode
            binding_response=http.get(f"/api/plays/{key}/workflow-bindings",headers=requester)
            if not binding_response.is_success or not allow_action_mode(binding_response.json()):
                not_earned.append(key)
                continue
'''+boundary,1)
    i=driver.index(START); j=driver.index(END)
    case=driver[i:j]
    measurement_call='run_id=gate_run["id"], record_id=rid, fixture_state=state, arm=P_ARM)'
    if case.count(measurement_call)!=1:
        raise ValueError("missing scoped measurement seam")
    case=case.replace(measurement_call,measurement_call[:-1]+', fifth=HISTORY_SLOT==5)',1)
    case+='''    if not local_pass:
        raise RuntimeError("historic write verification failed")
    matched=P_RESULT.get("measurement") or {}
    required=("product_ticks_completed","independent_provider_read","same_action_and_receipt",
              "original_recommendation_readback","no_duplicate_credit","no_provider_writes")
    with open(os.path.join(os.environ["HOME"],f"history-measurement-proof-{HISTORY_SLOT}.json"),"x") as stream:
        json.dump({k: matched.get(k) is True for k in required},stream)
    if not all(matched.get(k) is True for k in required):
        raise RuntimeError("historic outcome proof failed")
    if HISTORY_SLOT == 5:
        causal_keys=("later_revision_saved_in_exact_scope", "measurement_does_not_revise_early",
                     "later_saved_order_uses_measured_play", "replay_leaves_revision_unchanged",
                     "only_fifth_verified_vote_changes_rank", "replan_scope_and_bindings_stable",
                     "same_record_and_connector", "expected_opportunity_credit")
        causal={key: matched.get(key) is True for key in causal_keys}
        with open(os.path.join(os.environ["HOME"],"fifth-outcome-proof.json"),"x") as stream:
            json.dump(causal,stream)
'''
    fn="def _awaiting(body):"
    restricted = '''def _awaiting(body):
    from pending_history import pending_workflow
    from uuid import UUID
    created_revision = (created or {}).get("revisionId")
    visible_revision = (progress or {}).get("revisionId")
    if not visible_revision:
        return []
    if not isinstance(created_revision,str) or created_revision != visible_revision:
        raise RuntimeError("approval observation differs from submitted revision")
    if str(UUID(created_revision)) != created_revision or not UUID(created_revision).int:
        raise RuntimeError("approval observation requires a canonical revision")
    revision = created_revision
    from supabase import create_client as _read_client
    scoped_run = pending_workflow(_read_client(base, config["SERVICE_ROLE_KEY"]),org=requester_org,environment=qualification_environment_id,
        objective=oid,revision=revision,play="meeting-to-opportunity",workflow_id=next(iter(P_WORKFLOW_IDS)))
    if scoped_run is None:
        return []
    return [r for r in ((body or {}).get("runs") or [])
            if r.get("id")==scoped_run["id"] and (r.get("status") in ("awaiting_approval","pending_approval")
                or r.get("approval_status") in ("pending","awaiting","required"))]

def _unscoped_awaiting(body):'''
    if case.count(fn)!=1 or case.count('"preapproval-review.json"')!=1:
        raise ValueError("missing exact signed-in or preapproval seam")
    case=case.replace(fn,restricted,1).replace('"preapproval-review.json"', 'f"history-preapproval-{HISTORY_SLOT}.json"',1)
    begin='if isinstance(created, dict):'
    halt='    if not all(snapshot.get(key) is True for key in required):\n        raise SystemExit(2)'
    if case.count(begin)!=1 or case.count(halt)!=1:
        raise ValueError("exact handoff seam missing")
    case=case.replace(begin,"_observe_submission(created, log[-1].get('status'))\n"+begin,1)
    stages=(
        ('OBJECTIVE["submitted_at"] = time.time()', 'submit'),
        ('    showable = all(P_GATE.values())', 'write_preview'),
        ('    # Inspect the original provider event', 'approval_returned'),
        ('    if local_pass and os.environ.get("S2_P_SCHEDULER") == "1":', 'write_evidence_checked'),
        ('    matched=P_RESULT.get("measurement") or {}', 'measurement_returned'),
    )
    for anchor, stage in stages:
        if case.count(anchor)!=1:
            raise ValueError("serial stage seam changed")
        indent=anchor[:len(anchor)-len(anchor.lstrip())]
        case=case.replace(anchor,indent+f"_note_stage({stage!r})\n"+anchor,1)
    compile(case,"signed_in_history_case.py","exec")

    # Driver setup (server, signed in parties, trusted ledger and catalog) is
    # executed once. Each journey starts after setup and stops at its own result.
    harness=r'''
if os.environ.get("S2_SERIAL_HISTORY") == "1":
    from contextlib import nullcontext
    from types import SimpleNamespace
    from datetime import timezone
    from fixture_history_scope import historical_input
    from observe_history import observe
    from cohort_inputs import inputs
    import s2_crm_dataset_p as _fixture_module

    # Scope the product's verified-ranking clock to the disposable cohort.
    # The registered real scheduler supplies every advance. No outcome timestamps
    # are edited and the independent read uses the same decision-time boundary.
    from unittest.mock import patch as _clock_patch
    from app.services import strategy_performance_ledger as _ranking_ledger
    from prepare_serial_driver import qualification_now
    _ranking_clock_patch = _clock_patch.object(_ranking_ledger, "_now", qualification_now)
    _ranking_clock_patch.start()

    history={}
    candidate_scope=(requester_org,qualification_environment_id,"opportunities_created","meeting-to-opportunity")
    if CASE!="P" or P_ARM!="approve" or requester_id==approver_id:
        raise RuntimeError("invalid signed-in cohort context")
    original=(_fixture_module.CONTACT_ID,_fixture_module.MEETING_ID,_fixture_module.MEETING_TITLE)
    registered=compile(CASE_SOURCE,"signed_in_history_case.py","exec")
    for slot in range(1, CASE_LIMIT+2):
        fifth = slot == CASE_LIMIT + 1
        if fifth:
            # Retire one completed synthetic history Goal to release its active
            # period slot. Retain its verified action and every emitted ledger vote.
            if len(history) != CASE_LIMIT or not history[1]["independent_read"]:
                raise RuntimeError("completed history required before fifth action")
            historical_client=ns["_svc"]()
            def stored_fixture_goal():
                return (historical_client.table("goals").select("id,org_id,category,status,success_metrics")
                        .eq("id",initial_goal).eq("org_id",requester_org)
                        .eq("category","objective").limit(2).execute().data or [])
            found=stored_fixture_goal()
            contract=((found[0].get("success_metrics") or {}).get("contract") or {}) if len(found)==1 else {}
            guards={"goal_found":len(found)==1,
                    "goal_scope":contract.get("environmentId")==qualification_environment_id
                    and contract.get("metricKey")=="opportunities_created"}
            if guards["goal_scope"] and found[0].get("status")=="active":
                historical_client.table("goals").update({"status":"completed"}).eq("id",initial_goal) \
                    .eq("org_id",requester_org).eq("category","objective").eq("status","active") \
                    .eq("success_metrics->contract->>environmentId",qualification_environment_id) \
                    .eq("success_metrics->contract->>metricKey","opportunities_created").execute()
            after=stored_fixture_goal()
            guards["period_slot_released"]=(len(after)==1 and after[0].get("status") in ("completed","cancelled"))
            with open(os.path.join(os.environ["HOME"],"fifth-history-transition.json"),"x") as marker:
                json.dump(guards,marker)
            if not all(guards.values()):
                raise RuntimeError("historical fixture Goal could not release its period")
        fixture_input=nullcontext(original[:2]) if fifth else historical_input(state,slot)
        with fixture_input as (contact,meeting):
            title=original[2] if fifth else inputs(slot,state.as_of)["meetings"][0]["properties"]["hs_meeting_title"]
            try:
                _fixture_module.CONTACT_ID=contact
                _fixture_module.MEETING_ID=meeting
                _fixture_module.MEETING_TITLE=title
                def _note_stage(stage):
                    stagefile=os.path.join(os.environ["HOME"],f"history-stage-{slot}")
                    with open(stagefile,"w") as trace:
                        trace.write(stage)
                class _HandoffCheckpoint(Exception):
                    pass
                def _observe_submission(created,status):
                    if slot in (1,5):return
                    from historical_goal_prompts import historical_goal
                    from goal_submission_boundary import checkpoint
                    from supabase import create_client
                    definition=historical_goal(slot)
                    proof=checkpoint(status,created,period=definition["period"],metric=definition["metric"])
                    final=os.path.join(os.environ["HOME"],f"history-handoff-{slot}.json")
                    def persist():
                        temp=final+".tmp"
                        with open(temp,"w") as stream:
                            json.dump(proof,stream)
                        os.replace(temp,final)
                    persist()
                    goal=(created or {}).get("objectiveId") if isinstance(created,dict) else None
                    revision=(created or {}).get("revisionId") if isinstance(created,dict) else None
                    try:
                        from uuid import UUID
                        if proof["goal_saved"] and all(str(UUID(value))==value for value in (goal,revision)):
                            reader=create_client(base,config["SERVICE_ROLE_KEY"])
                            rows=(reader.table("audit_events").select("metadata")
                                .eq("org_id",requester_org).eq("action","objective.continuation")
                                .eq("resource_id",goal).contains("metadata",{"revisionId":revision}).limit(2).execute().data or [])
                            v=(rows[0].get("metadata") or {}) if len(rows)==1 else {}
                            state=v.get("outcome")
                            proof["audit_verdict"]=state if isinstance(state,str) and state in {
                                "disabled","member_no_longer_eligible","started","not_started","refused","failed"
                            } else None
                            proof["audit_started_count"]=len(v["started"]) if isinstance(v.get("started"),list) and len(v["started"])<=50 else None
                    except Exception:
                        # The readback must not drop the signed-in HTTP receipt
                        # or turn an unavailable audit service into a failed Goal.
                        proof["audit_verdict"]=None
                        proof["audit_read_unavailable"]=True
                    persist()
                    if not (proof["goal_saved"] and proof["target_period_matches"] and proof["metric_matches"]):
                        raise RuntimeError("historical Goal metric or period did not match")
                ns=dict(globals(),HISTORY_SLOT=slot,_note_stage=_note_stage,
                        _observe_submission=_observe_submission,_HandoffCheckpoint=_HandoffCheckpoint)
                if slot in (1,5):
                    # This opportunity diagnostic uses the counted opportunity metric.
                    # The registered sales prompt is exercised by its own S2 runner.
                    ns["STATEMENT"]="Increase opportunities next month"
                if slot==2:
                    from prepare_serial_driver import duplicate_scope_refused
                    # Test the policy, don't replace it: a second active Goal for the
                    # exact same workspace, metric and period must still be refused.
                    before_conflict=len(state.snapshot()["writes"])
                    duplicate=http.post("/api/goals/objectives",headers=requester,
                        json={"statement":"Increase opportunities next month","continuation":"unattended"})
                    try:
                        duplicate_body=duplicate.json()
                    except ValueError:
                        duplicate_body=None
                    refusal=duplicate_scope_refused(duplicate.status_code,duplicate_body)
                    refused_without_write=refusal and len(state.snapshot()["writes"])==before_conflict
                    with open(os.path.join(os.environ["HOME"],"history-duplicate-policy.json"),"x") as marker:
                        json.dump({"exact_duplicate_refused_without_write":refused_without_write},marker)
                    if not refused_without_write:
                        raise RuntimeError("duplicate objective policy check failed")
                    # Historical synthetic case only; the registered final prompt stays verbatim.
                    # Isolate the historical outcome-producing action without uninstalling
                    # ranking rivals. Recommendation eligibility is not execution authority.
                    target_key="meeting-to-opportunity"
                    for alt in sorted(set(MODE_SETUP.get("switched") or [])-{target_key}):
                        listed=next((item for item in (plays.get("plays") or [])
                                     if (item.get("play") or {}).get("key")==alt),None)
                        if not listed or not (listed.get("readiness") or {}).get("recommend_ready"):
                            raise RuntimeError("historical alternative cannot be recommendation-only")
                        play_version=(listed.get("play") or {}).get("version") or "1"
                        change=http.put(f"/api/plays/{alt}/installation",headers=requester,
                            json={"playVersion":play_version,"operatingMode":"RECOMMEND","status":"ready"})
                        if not change.is_success:
                            raise RuntimeError("historical alternative mode transition refused")
                    from historical_goal_prompts import historical_goal
                    ns["STATEMENT"]=historical_goal(slot)["statement"]
                    from app.routers import plays as fixture_plays
                    from verified_play_installation import categorize_start_error
                    from fastapi import HTTPException
                    original_preflight=fixture_plays.play_start_preflight
                    allowed_plays={"meeting-to-opportunity","pipeline-progression","deal-risk-review",
                                   "forecast-hygiene","meeting-next-step-coach","stalled-deal-recovery"}
                    refusal_trace=[]
                    def _wrapped_preflight(*args,**kwargs):
                        try:
                            return original_preflight(*args,**kwargs)
                        except HTTPException as error:
                            key=getattr(kwargs.get("play"),"key",None)
                            if (kwargs.get("org_id")==requester_org and kwargs.get("environment_name")=="staging"
                                and key in allowed_plays):
                                event={"play":key,"reason":categorize_start_error(error.detail)}
                                if event not in refusal_trace and len(refusal_trace)<8:
                                    refusal_trace.append(event)
                                    dest=os.path.join(os.environ["HOME"],"history-preflight-2.json")
                                    with open(dest+".tmp","w") as fp:
                                        json.dump(refusal_trace,fp)
                                    os.replace(dest+".tmp",dest)
                            raise
                    fixture_plays.play_start_preflight=_wrapped_preflight
                    from app.routers import goals as fixture_goals
                    original_execute=fixture_goals._execute_objective
                    async def _trace_execution(*args,**kwargs):
                        result=await original_execute(*args,**kwargs)
                        if kwargs.get("initial_continuation_revision") and isinstance(result,dict):
                            safe=[]
                            states={"started","existing_execution","not_started","needs_action_mode","needs_setup",
                                    "needs_member_input","clarification_required","not_replayed","runnable"}
                            for step in (result.get("steps") or []):
                                if not isinstance(step,dict):continue
                                key,state=step.get("playKey"),step.get("state")
                                if isinstance(key,str) and key in allowed_plays and isinstance(state,str) and state in states:
                                    safe.append({"play":key,"state":state,
                                        "reason":categorize_start_error(step.get("reason")) if step.get("reason") else None})
                            dest=os.path.join(os.environ["HOME"],"history-execution-2.json")
                            with open(dest+".tmp","w") as fp:json.dump(safe[:12],fp)
                            os.replace(dest+".tmp",dest)
                        return result
                    fixture_goals._execute_objective=_trace_execution
                if 2<slot<5:
                    from historical_goal_prompts import historical_goal
                    ns["STATEMENT"]=historical_goal(slot)["statement"]
                for name in ("OBJECTIVE","OBSERVED","RESEARCH","PLAN","SAFETY_EXTRA","SET_ASIDE_MARKS","ANSWER","APPROVALS","GATE"):
                    ns[name]=dict(globals().get(name) or {})
                try:
                    exec(registered,ns)
                except _HandoffCheckpoint:
                    assert slot==2
                    raise SystemExit(0)
                m=ns["P_RESULT"]["measurement"]
                _note_stage("receipt_readback")
                claim=observe(ns["_svc"](),scope=candidate_scope,run=ns["gate_run"]["id"],
                    expected_record=ns["rid"],contact=contact,meeting=meeting,observed_write_count=ns["P_RESULT"]["provider_mutations"],
                    separate_approval=requester_id!=approver_id and ns["P_RESULT"]["decision_accepted"],
                    independent_read=m["independent_provider_read"],replay_unchanged=m["no_duplicate_credit"] and m["no_provider_writes"])
                for key in ("receipt","result","record","run"):
                    if claim[key] in {v[key] for v in history.values()}:
                        raise RuntimeError("cohort receipt, result, record or run repeated")
                history[slot]=claim
                if slot==1:
                    initial_goal=ns["oid"]
                _note_stage("verified")
            finally:
                if slot==2 and "original_preflight" in globals():
                    fixture_plays.play_start_preflight=original_preflight
                if slot==2 and "original_execute" in globals():
                    fixture_goals._execute_objective=original_execute
                _fixture_module.CONTACT_ID,_fixture_module.MEETING_ID,_fixture_module.MEETING_TITLE=original
    from admitted_readback import read_exact
    from rival_state import rival_state
    from app.services.objective_capability_composer import load_objective, strategy_evidence
    from app.services.learning_strategy_keys import objective_segment_key,play_strategy_key
    org,eid,metric,play_key=candidate_scope
    scoped_client=ns["_svc"]()
    goal=load_objective(scoped_client,org,ns["oid"]) or {}
    from goal_plan_anchor import read_saved_approval_plan
    anchor,steps=read_saved_approval_plan(scoped_client,goal,org=org,environment=eid,metric=metric,objective=ns["oid"],
                                           approved=ns["created"].get("revisionId"))
    scope_matches=anchor["goal_scope_matches"] and anchor["original_revision_scope"]
    keys=[step.get("playKey") for step in steps if isinstance(step,dict)]
    unique=bool(keys and len(keys)==len(steps)==len(set(keys)) and all(isinstance(k,str) and k for k in keys))
    installed_evidence=(strategy_evidence(org,metric,keys,environment_name="staging",
                        environment_id=eid,settings=fixture_settings()) if unique else {})
    count=(installed_evidence.get(play_key) or {}).get("decidedSamples")
    receipts={(v["receipt"],v["result"],v["recommendation"]) for v in history.values()}
    coexistence_failure=None
    try:
        exact=read_exact(scoped_client,org=org,environment_id=eid,environment="staging",metric=metric,play=play_key,
                         segment=objective_segment_key(metric),strategy=play_strategy_key(play_key),
                         at=qualification_now(),expected=receipts)
        exact_coexistence=len(exact)==len(receipts)==len(history)==5
    except ValueError as error:
        exact_coexistence=False
        allowed={"unexpected ranking rows","ineligible ranking row","out-of-window ranking row",
                 "missing verified lineage","ranking readback does not match the verified cohort",
                 "aware verification clock required","exact ranking scope required"}
        coexistence_failure=str(error) if str(error) in allowed else "other_value_error"
    status=rival_state(steps,play_key) if unique else "missing_or_ambiguous_selection"
    with open(os.path.join(os.environ["HOME"],"history-planner-ledger.json"),"x") as fh:
        json.dump(dict(exact_scope=bool(scope_matches), exact_coexistence=exact_coexistence, coexistence_failure=coexistence_failure, **anchor,
                       runtime_decided_samples=count if type(count) is int and 0<=count<=5000 else None,
                       comparable_rival=status),fh)
    with open(os.path.join(os.environ["HOME"],"serial-history.json"),"x") as fh:
        json.dump({"observed_slots":len(history),"same_scope":all(p["scope"]==candidate_scope for p in history.values()),
                   "exact_readback":all(p["independent_read"] for p in history.values()),"m1_certified":False},fh)
    _ranking_clock_patch.stop()
    raise SystemExit(0)
'''
    harness=harness.replace("CASE_SOURCE",repr(case)).replace("CASE_LIMIT",str(limit))
    out=driver[:i]+harness+"\n"+driver[i:]
    compile(out,"s2_serial_cohort_driver.py","exec")
    return out
