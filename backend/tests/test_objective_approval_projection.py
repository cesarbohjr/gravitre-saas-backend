"""Exact endpoint with disposable authorization/storage boundaries; no dispatch outside the test."""
import asyncio
import ast
import __future__
from pathlib import Path
from types import SimpleNamespace, ModuleType
from unittest import TestCase
from unittest.mock import patch
from contextlib import asynccontextmanager
from typing import Any, NamedTuple
import sys
from uuid import UUID

from fastapi import HTTPException, status
from app import services
from app.core.off_loop import PerKey, off_loop, turn

MODULE=Path(__file__).resolve().parents[1]/"app"/"routers"/"workflows.py"
RUN=UUID("00000000-0000-0000-0000-000000000001")

class TestObjectiveApproval(TestCase):
    def call(self, *, eligible=1, required=1, current=True, atomic="claimed",
             role_reason=None, objective=True, rejected=False, raw_count=None):
        self.events=[]
        self.voted=[]
        self.run=dict(run_type="execute",status="pending",required_approvals=required,environment="staging")
        def add(tag, value=None): self.events.append((tag,value))
        def mark(*_,**kw): add("summary",kw["status"])
        def claim(*_):
            add("claim",atomic)
            if atomic == "claimed":
                self.run.update(status="running", approval_status="approved")
            return {"claimed":atomic=="claimed","reason":atomic}
        def dispatch(settings,org,user,run_id,definition,params,client,environment,flush):
            self.assertEqual((org,user,run_id,environment),("org","reviewer",str(RUN),"staging"))
            add("dispatch")
            self.assertEqual((self.run["status"], self.run["approval_status"]), ("running", "approved"))
            self.run.update(status="completed", approval_status="approved", steps=[])
            return ("completed",[],{},False)
        def stub(name,**props):
            m=ModuleType("app.services."+name)
            m.__dict__.update(props)
            return m
        eligibility=stub("objective_review_eligibility",
            is_objective_run=lambda r:objective, reviewer_ineligibility=lambda *a,**k:role_reason,
            eligible_approval_count=lambda *a,**k:eligible, objective_revision_current=lambda *a:current,
            claim_objective_run=claim,denied_detail=lambda reason:{"code":reason},claim_hold_detail=lambda reason:{"code":reason},
        )
        mocks={
            eligibility.__name__:eligibility,
            "app.services.approval_record_service":stub("approval_record_service",finalize_contract_approval=mark),
            "app.services.transparency_service":stub("transparency_service",record_human_override=lambda *a,**k:None),
            "app.services.execution_outcome":stub("execution_outcome",VerifiedOutputRef=lambda **kw:kw,
                                                  finalize_execution_outcome=lambda *a,**k:add("cancel")),
        }
        scope=dict(_refuse_if_unpaid=lambda *_:None,_under_rules_now=lambda _c,_o,run:{**run,"required_approvals":run.get("required_approvals") or 1},Any=Any,HTTPException=HTTPException,status=status, RUN_TYPE_EXECUTE="execute",
                   RUN_STATUS_PENDING_APPROVAL="pending",get_supabase_client=lambda _:object(),
                   require_feature=lambda *_:None,get_plan_for_org=lambda *_:"control",
                   get_run_with_steps=lambda *_:self.run,
                   widen_to_member_role=lambda *_:"admin",get_user_role=lambda *_:"admin",
                   no_longer_waiting=lambda *_,**kw: self.voted.append(kw["person"]),
                   has_capability=lambda *_:True,insert_run_approval=lambda **kw:add("individual",kw["status"]),
                   emit_execute_approval_recorded=lambda *_:None,
                   get_approval_counts=lambda *_:(raw_count if raw_count is not None else eligible,rejected),
                   try_mark_run_running=lambda *_:self.run.update(status="running",approval_status="approved") is None,emit_execute_approved=lambda *_:add("approved_event"),
                   emit_execute_started=lambda *_:None,emit_execute_rejected=lambda *_:None,
                   execute_workflow_steps=dispatch,_step_to_out=lambda s:s,
                   asynccontextmanager=asynccontextmanager,NamedTuple=NamedTuple,asyncio=asyncio,
                   turn=turn,off_loop=off_loop,_setting_up=PerKey(),
                   ERROR_CODE_RAG_UNAVAILABLE="RAG",PolicyResolutionError=ValueError,logger=None)
        body=ast.parse(MODULE.read_text()).body
        node=next(n for n in body if isinstance(n,ast.AsyncFunctionDef) and n.name=="approve_run")
        node.decorator_list=[]
        # The shared approver rule a non-Objective run goes through; the real helper, not a stub.
        # and the parts approve_run is made of: taking turns, recording the decision, handing over the claimed run.
        parts=[n for n in body if getattr(n,"name",None) in
               {"_refuse_unless_run_approver","_decision_turn","_ClaimedRun","_decide_approval"}]
        self.assertEqual(len(parts),4)
        isolated_route=ast.fix_missing_locations(ast.Module(body=[*parts,node],type_ignores=[]))
        exec(compile(isolated_route,str(MODULE),"exec",flags=__future__.annotations.compiler_flag),scope)
        from app.services import interrupted_start_recovery
        with patch.object(interrupted_start_recovery,"rejected_by",lambda *_:"rejecter"),patch.dict(sys.modules,mocks),patch.object(services,"objective_review_eligibility",eligibility,create=True):
            return asyncio.run(scope["approve_run"](RUN,SimpleNamespace(comment=None),{"user_id":"reviewer"},
                                  "org","staging",SimpleNamespace(disable_execute=False,disable_connectors=False)))

    def test_red_green_individual_result_does_not_misreport_quorum(self):
        self.assertEqual(self.call(required=2)["approval_status"],"pending_approval")
        self.assertEqual(self.events,[("individual","approved")])
        self.assertEqual(self.voted,["reviewer"])  # Only their own notice stops asking.

    def test_no_projection_when_reviewer_lost_eligibility_or_revision_changed(self):
        self.assertEqual(self.call(eligible=0,raw_count=1)["approval_status"],"pending_approval")
        self.assertEqual(self.events,[("individual","approved")])
        self.assertEqual(self.call(current=False)["reason"]["code"],"objective_revision_changed")
        self.assertEqual(self.events,[("individual","approved")])
        self.assertEqual(self.voted,[])

    def test_atomic_hold_is_not_success_and_has_no_dispatch(self):
        self.assertEqual(self.call(atomic="reviewer_ineligible")["reason"]["code"],"reviewer_ineligible")
        self.assertEqual(self.events,[("individual","approved"),("claim","reviewer_ineligible")])

    def test_winning_claim_projects_and_dispatches_only_once(self):
        result = self.call()
        self.assertEqual((result["status"], result["approval_status"]), ("completed", "approved"))
        self.assertEqual(result["status"], self.run["status"])
        self.assertEqual(self.events,[("individual","approved"),("claim","claimed"),("summary","approved"),
                                      ("approved_event",None),("dispatch",None)])
        self.call(atomic="not_pending")
        self.assertEqual(self.events,[("individual","approved"),("claim","not_pending")])

    def test_rejection_stays_terminal(self):
        self.assertEqual(self.call(rejected=True)["approval_status"],"rejected")
        self.assertEqual(self.events,[("individual","approved"),("cancel",None),("summary","rejected")])

    def test_non_objective_workflow_says_approved_only_once_it_is(self):
        self.call(objective=False,required=2,eligible=1)
        self.assertEqual(self.events,[("individual","approved")])
        self.call(objective=False)
        self.assertEqual(self.events,[("individual","approved"),("summary","approved"),("approved_event",None),("dispatch",None)])

    def test_ineligible_member_rejected_before_record_or_dispatch(self):
        for reason in ("requester", "not_member", "role_not_selected", "capability"):
            with self.subTest(reason=reason):
                with self.assertRaises(HTTPException) as err:
                    self.call(role_reason=reason)
                self.assertEqual((err.exception.status_code,err.exception.detail["code"]),(403,reason))
                self.assertEqual(self.events,[])
