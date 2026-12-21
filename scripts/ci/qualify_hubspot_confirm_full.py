"""Signed v2 on real local PostgREST. Seed the predecessor only. No execution endpoint."""
import hashlib
import json
import sys
import time
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from postgrest.exceptions import APIError
from psycopg.types.json import Jsonb

from app.config import Settings
from app.routers import goals
from app.services import sealed_read_execution
from app.services.objective_capability_binding import CapabilityBindingRequired
from crm_introspection_probe import _matches
from msp_local_config import local_stack_config
from qualify_crm_deal_preflight import CHANGE, DEAL, signed
from qualify_crm_introspection import BOUND, payload
from qualify_hubspot_rotation_full import case, client, db, oauth, synthetic, verify_value  # noqa: F401

ACTION = "hubspot.deals.update"
PLAY = "pipeline-progression"


def bridge(op, args):
    print("\nHS_PROOF "+json.dumps([op,args]), file=sys.__stdout__, flush=True)
    result = json.loads(sys.__stdin__.readline())
    assert isinstance(result,list)
    return result


def micros():
    with db() as clock:
        return clock.execute("SELECT (extract(epoch FROM clock_timestamp())*1000000)::bigint").fetchone()[0]


def arrange(c, managed):
    c.actor, c.other, c.goal, c.parent = (str(uuid4()) for _ in range(4))
    c.action, c.play = ("freshservice.tickets.update_status","sla-rescue") if managed else (ACTION,PLAY)
    c.connector = str(uuid4()) if managed else c.cid
    with db() as setup:
        for uid in (c.actor,c.other):
            setup.execute("INSERT INTO auth.users(id,email) VALUES (%s,%s)", (uid,uid+"@example.invalid"))
            setup.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'admin')",(c.org,uid))
        # Same workspace existed before the OAuth connector in the synthetic timeline.
        setup.execute("""INSERT INTO environments(id,org_id,name,is_active,created_at)
            SELECT gen_random_uuid(),org_id,'staging',true,created_at-interval '1 day'
            FROM connectors WHERE id=%s AND NOT EXISTS
             (SELECT FROM environments WHERE org_id=%s AND name='staging')""",(c.cid,c.org))
        c.env = setup.execute("SELECT id::text FROM environments WHERE org_id=%s AND name='staging' AND is_active",
                              (c.org,)).fetchone()[0]
        if managed:
            setup.execute("""INSERT INTO connectors(id,org_id,name,environment,type,vendor,status,config)
                VALUES (%s,%s,'Baseline','staging','freshservice','freshservice','active',%s)""",
                (c.connector,c.org,Jsonb({"auth_provider":"managed"})))
        setup.execute("""INSERT INTO goals(id,org_id,objective,category,status,success_metrics)
            VALUES (%s,%s,'Test','objective','draft',%s)""",
            (c.goal,c.org,Jsonb({"contract":{"environmentId":c.env}})))
        step = dict(playKey=c.play, capabilityActions={"w":c.action},capabilityVendors={"w":c.action.split(".")[0]})
        setup.execute("""INSERT INTO goal_plans(id,org_id,goal_id,proposed_steps,estimated_impact)
            VALUES (%s,%s,%s,%s,%s)""",(c.parent,c.org,c.goal,Jsonb([step]),Jsonb(dict(environmentId=c.env,revision=1))))
    c.body = dict(revisionId=c.parent,playKey=c.play,action=c.action,confirmed=True,connectorId=c.connector,
                  arguments={"ticket_id":42,"status":4} if managed else {"deal_id":DEAL,"properties":CHANGE})
    c.route = f"/api/goals/objectives/{c.goal}/inputs/confirm"


def snapshot(c, used, revision=None):
    # Fresh independent sessions for both the application and private side.
    expected = [] if used is None else [used]
    assert bridge("inspect",dict(goal=c.goal))==expected
    with db() as reader:
        reader.execute("SET default_transaction_read_only=on")
        plans = reader.execute("""SELECT id::text,estimated_impact FROM goal_plans
             WHERE org_id=%s AND goal_id=%s AND id<>%s""",(c.org,c.goal,c.parent)).fetchall()
        events = reader.execute("""SELECT actor_id::text,metadata FROM audit_events
             WHERE org_id=%s AND resource_id::text=%s AND action='goal.inputs_confirmed'""",(c.org,c.goal)).fetchall()
        assert reader.execute("SELECT count(*) FROM play_runs WHERE org_id=%s",(c.org,)).fetchone()==(0,)
        if not revision:
            assert plans==events==[]
            return
        assert len(plans)==len(events)==1 and plans[0][0]==revision
        info = plans[0][1]
        assert info["bindingParentId"]==c.parent and info["bindingDispatchable"] is False
        b = info["capabilityInputBinding"]
        assert b["action"]==c.action and b["arguments"]==dict(c.body["arguments"],connector_id=c.connector)
        assert b["scope"]==dict(org_id=c.org,actor_id=c.actor,environment_id=c.env,environment_name="staging",
                               objective_id=c.goal,revision_id=c.parent,play_key=c.play)
        if used:
            assert info["qaSnapshot"]==dict(zip(("link","slot","generation"),c.version),portal="23501")
            assert b["record_id"]==DEAL and info["qaUntil"]
        else:
            assert "qaSnapshot" not in info
        assert events==[(c.actor,dict(revisionId=revision,parentRevisionId=c.parent,environmentId=c.env,
                                     bindingVersion=2,action=c.action))]


def proof(c, binding, selection):
    assert binding.scope.actor_id==c.actor and binding.scope.org_id==c.org and binding.connector_id==c.cid
    assert binding.record_id==DEAL and binding.arguments==dict(c.body["arguments"],connector_id=c.cid)
    started = time.monotonic()
    now = micros()
    current, version = oauth._snapshot(client(),c.org,c.cid,"staging",c.settings)
    verify_value(current,"winner")
    assert version==c.version
    # Synthetic issuer reply tied to the exact credential returned by the rotation overlay.
    data = payload()
    data.update(token="winner",hub_id=23501)
    data["signed_access_token"]["hubId"]=23501
    if c.mode=="scope":
        data["scopes"]=["crm.objects.deals.read"]
    if c.mode=="portal":
        data["hub_id"]=999
    bound=replace(BOUND,org=c.org,workspace="staging",connector=c.cid,portal=23501)
    app_id,_=oauth.hubspot_credentials(c.settings,"staging")
    if not _matches(data,bound,app_id,current["access_token"]):
        raise CapabilityBindingRequired("Observation refused")
    if c.mode=="spoof":
        return
    assert 0<=time.monotonic()-started<5
    data = dict(org=c.org,actor=c.actor,env=c.env,goal=c.goal,parent=c.parent,connector=c.cid,
                revision=binding.connector_revision,selection=selection,observed=binding.observed_digest,
                field_digest=hashlib.sha256(CHANGE["hs_next_step"].encode()).hexdigest(),
                link=version[0],slot=version[1],generation=version[2],until=now+25_000_000)
    if c.mode=="foreign":
        data["actor"]=c.other
    if c.mode=="wrong_connector":
        data["connector"]=str(uuid4())
    if c.mode=="changed_field":
        data["field_digest"]=hashlib.sha256(b"other").hexdigest()
    if c.mode=="expired":
        data["until"]=now+3_000_000
    assert bridge("publish",data)==[]
    c.published+=1
    if c.mode=="expired":
        time.sleep(3.1)
    if c.mode=="rotate":
        rotate(c)
    if c.mode=="revoke":
        c.peer.table("organization_members").update({"role":"member"}).eq("org_id",c.org).eq("user_id",c.actor).execute()
    if c.mode=="fault":
        with db() as setup:
            setup.execute("""CREATE FUNCTION public.qa_abort_audit() RETURNS trigger LANGUAGE plpgsql
                SET search_path=pg_catalog AS $$ BEGIN RAISE SQLSTATE 'P7709'; END $$""")
            setup.execute(f"""CREATE TRIGGER qa_abort_audit BEFORE INSERT ON audit_events FOR EACH ROW
                WHEN (NEW.org_id='{c.org}' AND NEW.action='goal.inputs_confirmed')
                EXECUTE FUNCTION public.qa_abort_audit()""")


def rotate(c):
    newer=oauth.store_oauth_tokens(c.peer,c.org,c.cid,synthetic("replacement"),c.settings,version=c.version)
    assert newer and newer[:2]==c.version[:2] and newer[2]!=c.version[2]


@pytest.fixture
def setup(case,monkeypatch,request):
    c=case
    c.mode=request.param
    c.published=0
    managed=c.mode=="managed"
    arrange(c,managed)
    if not managed:
        result,c.version,error=oauth._refresh_current(c.app,c.org,c.cid,c.settings,"staging")
        assert error is None
        verify_value(result,"winner")
    cfg=local_stack_config()
    settings=Settings(app_env="test",supabase_url=cfg["API_URL"],supabase_anon_key=cfg["ANON_KEY"],
                      supabase_service_role_key=cfg["SERVICE_ROLE_KEY"],supabase_jwt_secret=cfg["JWT_SECRET"])
    app=FastAPI()
    app.include_router(goals.router)
    app.dependency_overrides[goals.get_settings]=lambda:settings
    monkeypatch.setattr("app.config.get_settings",lambda:settings)
    monkeypatch.setattr("app.auth.dependencies._get_cached_service_client",lambda _:client())
    monkeypatch.setattr(goals,"shared_service_client",lambda *_:client())
    monkeypatch.setitem(sys.modules,"hubspot_fixture_issuer",SimpleNamespace(check=lambda b,s:proof(c,b,s)))
    c.reads=0
    def read(ctx,action,params):
        assert ctx.connector_id==c.connector and ctx.org_id==c.org
        assert action==("freshservice.tickets.get" if managed else "hubspot.deals.get")
        c.reads+=1
        if not managed:
            assert params["deal_id"]==DEAL
        # Explicit staged read. This does not prove the live GET requests these properties.
        data={"ticket":{"id":42}} if managed else {"deal":{"id":DEAL,"properties":{
            "hs_is_closed":"false","hs_is_closed_won":"false","dealstage":"appointmentscheduled"}}}
        return SimpleNamespace(success=True,connector_id=c.connector,data=data)
    monkeypatch.setattr(sealed_read_execution,"invoke_compiled_read",read)
    with TestClient(app) as http:
        def send(actor=None,**changes):
            headers=dict(signed(actor or c.actor,settings),**{"x-org-id":c.org})
            response=http.post(c.route,headers=headers,json=dict(c.body,**changes))
            assert response.status_code==200
            result=response.json()
            assert result["dispatchable"] is False
            return result
        c.send=send
        c.http=http
        yield c


@pytest.mark.parametrize("setup",["prepare","managed"],indirect=True)
def test_exact_retry(setup):
    c=setup
    assert c.http.post(c.route,json=c.body).status_code==401
    answer=c.send()
    assert answer["status"]=="prepared"
    revision=answer["revisionId"]
    used=revision if c.mode=="prepare" else None
    snapshot(c,used,revision)
    assert c.send()==dict(answer,status="replayed")
    assert c.send(c.other)["status"]=="clarification_required"
    if used:
        assert c.send(arguments=dict(deal_id=DEAL,properties=dict(hs_next_step="Different")))["status"]=="clarification_required"
        rotate(c)
        assert c.send()["status"]=="clarification_required"
    assert c.published==int(bool(used)) and c.reads==1
    snapshot(c,used,revision)


@pytest.mark.parametrize("setup",["rotate","revoke","foreign","wrong_connector","expired","changed_field",
                                  "scope","portal","spoof","fault","fields"],indirect=True)
def test_no_commit(setup):
    c=setup
    if c.mode=="fields":
        for change in ({"dealstage":"closedwon"},{"amount":"100"},{"closedate":"2026-01-01"},
                       dict(CHANGE,amount="1"),{"hs_next_step":"  "}):
            assert c.send(arguments=dict(deal_id=DEAL,properties=change))["status"]=="clarification_required"
        assert c.reads==0
    elif c.mode=="fault":
        with pytest.raises(APIError) as error:
            c.send()
        assert error.value.code=="P7709"
    else:
        answer=c.send()
        assert answer["status"]=="clarification_required"
        if c.mode in ("scope","portal"):
            assert answer["reason"]=="Observation refused"
        elif c.mode in ("spoof","foreign","wrong_connector","changed_field","expired","rotate"):
            expected="P7702" if c.mode in ("spoof","expired") else "P7703"
            assert answer["reason"]=="Fixture authority unavailable: "+expected
        else:
            assert answer["reason"].startswith("The selected plan or connector changed")
    issued=c.mode not in {"scope","portal","spoof","fields"}
    assert c.published==int(issued)
    snapshot(c,"unused" if issued else None)


def test_direct_marker_denied():
    with db() as sql:
        with sql.transaction():
            sql.execute("SET LOCAL ROLE service_role")
            assert sql.execute("SELECT current_user").fetchone()==("service_role",)
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with sql.transaction():
                    sql.execute("INSERT INTO qa_hs.marker DEFAULT VALUES")
