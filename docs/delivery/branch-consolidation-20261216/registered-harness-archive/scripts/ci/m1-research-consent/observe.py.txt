"""Actual signed-in source target and consent boundaries, with read-only evidence queries."""
from __future__ import annotations

import json, os, time
from pathlib import Path
from supabase import create_client


def exercise(*,http,requester,approver,other,org,workspace,owner,approver_id,config,state,statement,product,denied_egress):
    checks={}
    diagnostics={"scenario":"bounded-source-derived-target-original-sentence","stage":"init","http":{}}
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
        return r.status_code, body if isinstance(body,dict) else {}
    def required(name,value):
        checks[name]=bool(value)
        if not checks[name]:
            raise AssertionError(name)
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
        required("source_derived_won_revenue_proposal",contract.get("metricKey")=="won_revenue"
            and contract.get("targetConfirmationRequired") is True
            and (contract.get("target") or {}).get("value") is None
            and proposal.get("status")=="proposal" and proposal.get("currency")=="USD"
            and (proposal.get("target") or {}).get("value")=="100.5"
            and proposal.get("executionAuthorized") is False and proposal.get("requiresConfirmation") is True)
        draft=goal(oid)
        required("draft_not_authorized",draft.get("status")=="draft" and not (draft.get("success_metrics") or {}).get("continuation") and no_writes())
        path=f"/api/goals/objectives/{oid}/research/confirm"
        fp=proposal["evidenceFingerprint"]
        payload={"revisionId":draft_rev,"evidenceFingerprint":fp,"confirmed":True,"definitionConfirmed":True}
        status,_=call("stale_evidence_refused",path,payload|{"evidenceFingerprint":"0"*64})
        required("wrong_fingerprint_no_revision",status==409 and len(plans(oid))==1 and goal(oid)==draft)
        status,confirmed=call("member_confirms_exact_source_target",path,payload)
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
        diagnostics["stage"]="complete"
    except Exception as exc:
        diagnostics["exception_type"]=type(exc).__name__
    finally:
        snap=state.snapshot()
        checks["zero_provider_writes"]=not snap["writes"]
        checks["zero_cross_tenant"]=not any(r.get("cross_tenant") for r in snap["requests"])
        egress=denied_egress()
        checks["proxy_egress_verified_zero"]=egress.get("verified") is True and egress.get("denied_egress_attempts")==0
        result={**diagnostics,"backend_sha":product,"checks":checks,"passed":diagnostics["stage"]=="complete" and all(checks.values()),
                "original_s2_certified":False,"m1_certified":False}
        output.write_text(json.dumps(result,sort_keys=True))
    return 0 if result["passed"] else 2
