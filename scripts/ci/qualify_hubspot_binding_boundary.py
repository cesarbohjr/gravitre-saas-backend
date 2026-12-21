"""Two distinct boundaries: actual compiled read, and concurrent RPC with staged open data."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Lock
import time

import pytest

from app.connectors import hubspot
from app.services import sealed_read_execution
from app.services.sealed_read_execution import invoke_compiled_read as compiled
from qualify_hubspot_confirm_full import setup, case, db, client, oauth, verify_value  # noqa: F401
import qualify_hubspot_confirm_full as signed


@pytest.mark.parametrize("setup",["projection"],indirect=True)
def test_requested_only(setup,monkeypatch):
    c=setup
    # Undo the staged record read for this case. Only provider I/O remains synthetic.
    monkeypatch.setattr(sealed_read_execution,"invoke_compiled_read",compiled)
    app=c.http.app
    settings=app.dependency_overrides[signed.goals.get_settings]().model_copy(update=vars(c.settings))
    app.dependency_overrides[signed.goals.get_settings]=lambda:settings
    checked=[]
    reads=[]

    def introspect(access):
        reply=signed.payload()
        reply.update(token="winner",hub_id=23501,expires_in=1800)
        reply["signed_access_token"]["hubId"]=23501
        bound=replace(signed.BOUND,org=c.org,workspace="staging",connector=c.cid,portal=23501)
        app_id,_=oauth.hubspot_credentials(c.settings,"staging")
        if not signed._matches(reply,bound,app_id,access):
            pytest.fail("rejected observation",pytrace=False)
        checked.append(True)
        return reply

    def requested(method,path,access_token,*,params=None,**kwargs):
        assert method=="GET" and path=="/crm/v3/objects/deals/"+signed.DEAL and checked==[True]
        current,version=oauth._snapshot(client(),c.org,c.cid,"staging",c.settings)
        verify_value(current,"winner")
        if current["access_token"]!=access_token or version[:2]!=c.version[:2] or version[2]==c.version[2]:
            pytest.fail("different credential or unpublished observation",pytrace=False)
        slots=params["properties"].split(",")
        reads.append(slots)
        available={"dealstage":"appointmentscheduled","hs_is_closed":"false","hs_is_closed_won":"false"}
        return {"id":signed.DEAL,"properties":{k:available[k] for k in slots if k in available}}

    monkeypatch.setattr(oauth,"introspect_hubspot_access_token",introspect)
    monkeypatch.setattr(hubspot,"_request",requested)
    result=c.send()
    assert checked==[True]
    assert reads==[["dealname","dealstage","amount","closedate","pipeline"]]
    assert result["status"]=="clarification_required"
    assert result["reason"]=="The connected system did not confirm the selected record is open"
    assert c.published==0
    signed.snapshot(c,None)


@pytest.mark.parametrize("setup",["race"],indirect=True)
def test_signed_concurrent(setup,monkeypatch):
    c=setup
    ipc=signed.bridge
    published=[]
    lock=Lock()

    def issue(op,args):
        with lock:
            if op!="publish":
                return ipc(op,args)
            assert ipc("publish_once",args)==[]
            published.append({k:v for k,v in args.items() if k!="until"})
            return []

    monkeypatch.setattr(signed,"bridge",issue)
    with ThreadPoolExecutor(max_workers=2) as pool, db() as peer:
        with peer.transaction():
            peer.execute("SELECT id FROM goals WHERE org_id=%s AND id=%s FOR UPDATE",(c.org,c.goal))
            calls=[pool.submit(c.send) for _ in range(2)]
            end=time.monotonic()+6
            while True:
                if any(job.done() for job in calls):
                    for job in calls:
                        if job.done():
                            job.result()
                    pytest.fail("no overlap")
                peer.execute("SELECT pg_stat_clear_snapshot()")
                # PostgreSQL can queue the second session behind the first row locker.
                blocked=peer.execute("""WITH waiters AS (
                  SELECT pid, pg_blocking_pids(pid) AS holders FROM pg_stat_activity
                   WHERE datname=current_database() AND usename='authenticator'
                ), first AS (SELECT pid FROM waiters WHERE pg_backend_pid()=ANY(holders))
                SELECT count(DISTINCT pid) FROM waiters
                  WHERE pid IN (SELECT pid FROM first) OR holders && ARRAY(SELECT pid FROM first)""").fetchone()[0]
                if blocked==2:
                    break
                assert time.monotonic()<end
                time.sleep(.03)
            assert len(published)==2 and published[0]==published[1]
        answers=[job.result(timeout=10) for job in calls]
    assert sorted(x["status"] for x in answers)==["prepared","replayed"]
    assert answers[0]["revisionId"]==answers[1]["revisionId"]
    revision=answers[0]["revisionId"]
    signed.snapshot(c,revision,revision)
    assert c.send()["revisionId"]==revision and len(published)==2
    signed.snapshot(c,revision,revision)
