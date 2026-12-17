"""Separate synthetic positive revenue diagnostic; no product ledger mutations."""
from __future__ import annotations

import json, os, time
from decimal import Decimal
from pathlib import Path
from supabase import create_client


def exercise(*,http,requester,approver,other,org,workspace,owner,approver_id,config,state,statement,product,denied_egress,expected):
    checks={}
    diagnostics={"scenario":"synthetic-signed-in-primary-loss-shortfall","stage":"init","http":{}}
    output=Path(os.environ["HOME"])/"research-consent.json"
    client=create_client(config["API_URL"],config["SERVICE_ROLE_KEY"])
    # No ledger or goal mutations through the evidence client.
    def goal(oid):
        rows=client.table("goals").select("id,org_id,status,success_metrics").eq("id",oid).eq("org_id",org).limit(2).execute().data or []
        return rows[0] if len(rows)==1 else {}
    def plans(oid):
        return client.table("goal_plans").select("id,estimated_impact").eq("org_id",org).eq("goal_id",oid).limit(20).execute().data or []
    def runs(oid,revision):
        play=client.table("play_runs").select("id,workflow_run_ids,metadata").eq("org_id",org).contains("metadata",{
            "objective_id":oid,"objective_execution":{"version":1,"environment_id":workspace,"revision":revision}}).limit(20).execute().data or []
        ids=[i for r in play for i in r.get("workflow_run_ids") or []]
        actual=(client.table("workflow_runs").select("id,org_id,environment_id,status,approval_status,parameters")
            .eq("org_id",org).eq("environment_id",workspace).in_("id",ids).limit(20).execute().data or []) if ids else []
        linked_rows=[r for r in actual if (r.get("parameters") or {}).get("play",{}).get("objective_id")==oid]
        return linked_rows, len(ids)==len(set(ids))==len(linked_rows)
    def count_consent(oid):
        return len(client.table("audit_events").select("id").eq("org_id",org).eq("resource_id",oid)
            .eq("action","objective.continuation_consented").limit(20).execute().data or [])
    def no_writes():
        return not state.snapshot()["writes"]
    def call(label,path,payload,headers=requester):
        diagnostics["stage"]=label
        r=http.post(path,headers=headers,json=payload)
        diagnostics["http"][label]=r.status_code
        body=r.json() if r.headers.get("content-type","").startswith("application/json") else {}
        if r.status_code == 409 and isinstance(body, dict):
            detail = body.get("detail")
            if isinstance(detail, str) and detail in {"target_evidence_changed", "target_recheck_evidence_changed", "target_recheck_unavailable", "target_recheck_source_research_deadline_exceeded", "target_recheck_source_record_read_failed", "target_recheck_source_census_incomplete", "target_recheck_research_scope_changed", "target_recheck_filtered_census_changed", "target_recheck_filtered_census_record_changed", "target_recheck_currency_or_amount_unverified", "target_recheck_record_measurement_unverified", "target_recheck_governed_source_read_unavailable", "target_window_or_currency_changed", "target_not_exactly_representable", "confirmed_strategy_unavailable", "research_confirmation_conflict", "research_confirmation_scope_changed", "research_revision_changed", "research_objective_not_draft", "research_confirmation_incompatible_lineage"}:
                diagnostics.setdefault("confirmation_refusals", {})[label] = detail
        return r.status_code, body if isinstance(body,dict) else {}
    def required(name,value):
        checks[name]=bool(value)
        if not checks[name]:
            raise AssertionError(name)
    class ExpectedRefusal(Exception):
        pass
    try:
        required("exact_original_sentence",statement=="Increase sales next month")
        required("separate_signed_in_approver",owner!=approver_id)
        status,created=call("signed_in_source_intake","/api/goals/objectives",{"statement":statement})
        required("original_objective_created",status in (200,201) and created.get("objectiveId") and created.get("revisionId"))
        oid, draft_rev=created["objectiveId"],created["revisionId"]
        contract=created.get("contract") or {}
        proposal=(created.get("plan") or {}).get("targetResearch") or {}
        diagnostics["proposal_status"]=proposal.get("status")
        reason=proposal.get("reason")
        if isinstance(reason,str) and reason.replace("_","").isalnum() and len(reason)<100:
            diagnostics["proposal_reason"]=reason
        # Inspect provider traffic from the actual product after signed-in intake.
        reqs=state.snapshot()["requests"]
        successes=[r for r in reqs if r.get("tenant")=="acme" and r.get("status")==200
                   and r.get("object_type")=="deals"]
        searches=[r for r in successes if r.get("search") is True and r.get("method")=="POST"]
        observed={str(rid) for r in successes if r.get("method")=="GET"
                  for rid in r.get("record_ids") or []}
        diagnostics["census_counts"]={"expected_won":len(expected["won_ids"]),"read_won":len(observed & expected["won_ids"]),"matching_searches":sum(set(r.get("record_ids") or [])==expected["won_ids"] for r in searches)}
        required("capped_full_census_observed",expected["full_count"]==91 and
                 any(len(r.get("record_ids") or [])==20 for r in searches))
        required("actual_filtered_provider_search",any(set(r.get("record_ids") or [])==expected["won_ids"] for r in searches))
        required("independent_won_source_reads",bool(observed & expected["won_ids"]) and
                 (expected["currency_mode"]=="missing" or expected["won_ids"] <= observed))
        if expected["currency_mode"]=="missing":
            required("missing_currency_refused",proposal.get("status")=="unknown"
                and proposal.get("reason") in {"filtered_census_record_changed","currency_or_amount_unverified","record_measurement_unverified"}
                and (contract.get("target") or {}).get("value") is None
                and contract.get("targetConfirmationRequired") is True)
            row=goal(oid)
            required("draft_not_authorized",row.get("status")=="draft" and
                     not row.get("success_metrics",{}).get("continuation") and no_writes())
            status,_=call("unconfirmed_continuation_refused",f"/api/goals/objectives/{oid}/research/continuation",
                          {"revisionId":draft_rev,"evidenceFingerprint":"0"*64,"confirmed":True,"continuation":"unattended"})
            required("missing_currency_no_dispatch",status==409 and goal(oid)==row
                     and len(plans(oid))==1 and not runs(oid,draft_rev)[0] and count_consent(oid)==0 and no_writes())
            diagnostics["stage"]="complete"
            raise ExpectedRefusal
        required("filtered_cohort_rechecked",sum(set(r.get("record_ids") or [])==expected["won_ids"] for r in searches)>=2)
        required("source_derived_won_revenue_proposal",contract.get("metricKey")=="won_revenue"
            and contract.get("targetConfirmationRequired") is True
            and (contract.get("target") or {}).get("value") is None
            and proposal.get("status")=="proposal" and proposal.get("currency")=="USD"
            and Decimal(str((proposal.get("target") or {}).get("value")))==Decimal(expected["target"])
            and proposal.get("sourceCensusScope")=="provider_won_marker_two_historical_windows"
            and Decimal(str((proposal.get("baseline") or {}).get("value")))==Decimal(expected["baseline"])
            and proposal.get("executionAuthorized") is False and proposal.get("requiresConfirmation") is True)
        draft=goal(oid)
        required("draft_not_authorized",draft.get("status")=="draft" and not (draft.get("success_metrics") or {}).get("continuation") and no_writes())
        path=f"/api/goals/objectives/{oid}/research/confirm"
        fp=proposal["evidenceFingerprint"]
        payload={"revisionId":draft_rev,"evidenceFingerprint":fp,"confirmed":True,"definitionConfirmed":True}
        status,_=call("stale_evidence_refused",path,payload|{"evidenceFingerprint":"0"*64})
        required("wrong_fingerprint_no_revision",status==409 and len(plans(oid))==1 and goal(oid)==draft)
        def front_control(kind, revision):
            read=http.get(f"/api/goals/objectives/{oid}/progress",headers=requester)
            diagnostics["http"]["front_"+kind]=read.status_code
            control=(read.json().get("researchControl") or {}) if read.is_success else {}
            tgt=control.get("target") or {}
            return (control.get("kind")==kind and control.get("revisionId")==revision
                and control.get("objectiveId")==oid and control.get("evidenceFingerprint")==fp
                and control.get("executionAuthorized") is False and tgt.get("currency")=="USD"
                and Decimal(str(tgt.get("value",0)))==Decimal(expected["target"]))
        checks["front_confirm_control_matches_core"]=front_control("confirm_target",draft_rev)
        before_confirm=len(state.snapshot()["requests"])
        status,confirmed=call("member_confirms_exact_source_target",path,payload)
        recent=state.snapshot()["requests"][before_confirm:]
        diagnostics["census_counts"]["confirm_provider_requests"]=len(recent)
        diagnostics["census_counts"]["confirm_won_reads"]=len({str(rid) for r in recent
            if r.get("method")=="GET" and r.get("status")==200 and r.get("object_type")=="deals"
            for rid in r.get("record_ids") or []} & expected["won_ids"])
        receipt=confirmed.get("targetConfirmation") or {}
        rev=confirmed.get("revisionId")
        required("exact_research_confirmation",status==200 and confirmed.get("objectiveId")==oid and rev!=draft_rev
            and receipt.get("parentRevisionId")==draft_rev and receipt.get("revisionId")==rev
            and receipt.get("actorId")==owner and receipt.get("environmentId")==workspace
            and receipt.get("evidenceFingerprint")==fp and confirmed.get("executionAuthorized") is False)
        saved=goal(oid)
        metric=saved.get("success_metrics") or {}
        required("confirmed_draft_no_dispatch",saved.get("status")=="draft" and "continuation" not in metric
            and metric.get("contract",{}).get("targetConfirmation")==receipt and len(plans(oid))==2 and no_writes()
            and not runs(oid,rev)[0])
        required("confirmed_numeric_status_converges",metric.get("contract",{}).get("target",{}).get("numericStatus")=="specified" and receipt.get("target",{}).get("numericStatus")=="specified")
        checks["front_continuation_control_matches_core"]=front_control("enable_continuation",rev)
        path=f"/api/goals/objectives/{oid}/research/continuation"
        opt={"revisionId":rev,"evidenceFingerprint":fp,"confirmed":True,"continuation":"unattended"}
        status,_=call("stale_revision_continuation_refused",path,opt|{"revisionId":draft_rev})
        required("stale_revision_no_consent",status==409 and goal(oid)==saved and count_consent(oid)==0)
        status,continuing=call("explicit_same_revision_opt_in",path,opt)
        c=continuing.get("continuation") or {}
        required("same_revision_consent",status==200 and continuing.get("status")=="consented"
            and continuing.get("objectiveId")==oid and continuing.get("revisionId")==rev
            and c.get("actorId")==owner and c.get("environmentId")==workspace and c.get("revisionId")==rev
            and c.get("targetEvidenceFingerprint")==fp and continuing.get("executionAuthorized") is False)
        active=goal(oid)
        required("same_contract_and_plan",active.get("status")=="active"
            and active.get("success_metrics",{}).get("contract")==metric.get("contract")
            and active.get("success_metrics",{}).get("continuation")==c and len(plans(oid))==2 and count_consent(oid)==1)
        # Pending canonical workflow, not a mere run response. No provider mutation.
        deadline=time.monotonic()+30
        pending=[]
        while time.monotonic()<deadline:
            pending, linked=runs(oid,rev)
            if pending:
                break
            time.sleep(1)
        has_approval=lambda row: row.get("status") in {"awaiting_approval","pending_approval"} or row.get("approval_status") in {"pending","pending_approval","awaiting","required"}
        required("canonical_pending_approval",bool(pending) and linked and all(has_approval(r) for r in pending) and no_writes())
        # Separate reviewer sees the canonical run(s) through the normal signed-in route.
        reviewer={"Authorization":approver["Authorization"],"x-org-id":org,"x-environment":"staging"}
        seen=http.get("/api/workflows/runs",headers=reviewer)
        diagnostics["http"]["reviewer_sees_pending"]=seen.status_code
        visible={r.get("id") for r in seen.json().get("runs",[])} if seen.is_success else set()
        required("separate_reviewer_sees_pending",all(r["id"] in visible for r in pending))
        status,replayed=call("replay_same_explicit_opt_in",path,opt)
        after,linked=runs(oid,rev)
        required("replay_identical_consent_and_runs",status==200 and replayed.get("status")=="replayed"
            and replayed.get("continuation")==c and linked and {r["id"] for r in after}=={r["id"] for r in pending}
            and count_consent(oid)==1 and len(plans(oid))==2 and no_writes())
        from positive_execution import exercise_positive
        exercise_positive(http=http, requester=requester, reviewer=reviewer, client=client,
            org=org, workspace=workspace, oid=oid, rev=rev, contract=metric["contract"],
            pending=pending, state=state, required=required, diagnostics=diagnostics)
        diagnostics["stage"]="complete"
    except ExpectedRefusal:
        pass
    except Exception as exc:
        diagnostics["exception_type"]=type(exc).__name__
    finally:
        snap=state.snapshot()
        checks["one_provider_write_only"]=len(snap["writes"])==1 and snap["writes"][0].get("tenant")=="acme"
        checks["zero_cross_tenant"]=not any(r.get("cross_tenant") for r in snap["requests"])
        egress=denied_egress()
        checks["proxy_egress_verified_zero"]=egress.get("verified") is True and egress.get("denied_egress_attempts")==0
        result={**diagnostics,"currency_mode":expected["currency_mode"],"backend_sha":product,"checks":checks,"passed":diagnostics["stage"]=="complete" and all(checks.values()),
                "original_s2_certified":False,"m1_certified":False}
        output.write_text(json.dumps(result,sort_keys=True))
    return 0 if result["passed"] else 2

