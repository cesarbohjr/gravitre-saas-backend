"""Fresh installed OAuth slot only. No contact with HubSpot or dispatch."""
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
import pytest
from postgrest.exceptions import APIError

import qualify_hubspot_confirm_full as signed
from qualify_hubspot_confirm_full import setup  # noqa: F401
from qualify_hubspot_rotation_full import case, client, db, oauth, platform, verify_value  # noqa: F401


def clear(c):
    platform.clear_connector_oauth_tokens(c.app,c.cid,org_id=c.org)


def config(c, value=None):
    q = c.peer.table("connectors")
    q = q.select("config") if value is None else q.update({"config":value})
    rows = q.eq("id",c.cid).eq("org_id",c.org).execute().data
    assert len(rows)==1
    return rows[0]["config"]


def delayed_clear(c, patch):
    # Pause the actual old unversioned request after key selection. A second
    # PostgREST client clears and completes an entirely different installation.
    original=httpx.Client.send
    winners,returned=[],[]
    active=False
    def delayed(self,request,*args,**kwargs):
        nonlocal active
        if active or request.method!="DELETE" or request.url.path!="/rest/v1/connector_secrets":
            return original(self,request,*args,**kwargs)
        active=True
        before=c.state()
        c.pending()
        assert c.state()[2] is None
        c.connect("second")
        winner=c.state()
        assert winner[0]=="active" and all(winner[i]!=before[i] for i in (1,2,3))
        winners.append(winner)
        reply=original(self,request,*args,**kwargs)
        returned.append(reply.status_code)
        return reply
    with patch.context() as p:
        p.setattr(httpx.Client,"send",delayed)
        clear(c)
    assert len(winners)==len(returned)==1 and returned[0] in (200,204)
    return winners[0]


def mode_transition(c):
    old=config(c)
    assert old.get("auth_provider") is None
    original=c.state()
    config(c,dict(old,auth_provider="managed"))
    switched=c.state()
    config(c,old)
    return original,switched,c.state()


def test_prior_delete(case,monkeypatch):
    delayed_clear(case,monkeypatch)
    assert case.state()[0]=="active" and case.state()[2] is None


def test_prior_mode(case):
    before,during,after=mode_transition(case)
    assert before==during==after
    tokens,version=oauth._snapshot(client(),case.org,case.cid,"staging",case.settings)
    assert version==tuple(map(str,after[1:4]))
    verify_value(tokens,"old")


def test_guard_delete(case,monkeypatch):
    winner=delayed_clear(case,monkeypatch)
    assert case.state()==winner
    verify_value(case.load(),"second")
    case.disable()
    clear(case)
    assert case.state()[2] is None


def test_guard_mode(case):
    initial=case.state()
    config(case,dict(config(case),display="same-account"))
    assert case.state()==initial
    before,during,after=mode_transition(case)
    assert during[1] is after[1] is None and after[2:]==before[2:]
    assert oauth._snapshot(client(),case.org,case.cid,"staging",case.settings)==(None,None)
    case.pending()
    assert case.state()[2] is None
    case.connect("third")
    assert case.state()[1]!=before[1]
    verify_value(case.load(),"third")


def test_guard_pending_publication(case,monkeypatch):
    case.pending()
    saved=[]
    finish=oauth.mark_connector_oauth_success
    def race(*args,**kwargs):
        pending=case.state()
        assert pending[0]=="pending_auth" and pending[3]
        clear(case)
        assert case.state()==pending
        saved.append(pending)
        return finish(*args,**kwargs)
    monkeypatch.setattr(oauth,"mark_connector_oauth_success",race)
    case.connect("pending")
    assert len(saved)==1 and case.state()[1:]==saved[0][1:]
    verify_value(case.load(),"pending")


def test_guard_busy_cleanup(case):
    before=case.state()
    with db() as peer, peer.transaction():
        peer.execute("SELECT id FROM connectors WHERE org_id=%s AND id=%s FOR UPDATE",(case.org,case.cid))
        with pytest.raises(APIError) as busy:
            case.app.table("connector_secrets").delete().eq("connector_id",case.cid).eq(
                "org_id",case.org).eq("key_name","oauth_tokens").execute()
        assert busy.value.code=="55P03"
    clear(case)
    assert case.state()==before
    case.pending()
    assert case.state()[2] is None


@pytest.mark.parametrize("setup",["wait"],indirect=True)
def test_guard_expiry_while_blocked(setup,monkeypatch):
    c=setup
    published=Event()
    deadline=[]
    ipc=signed.bridge
    def short(op,args):
        if op!="publish":
            return ipc(op,args)
        deadline.append(signed.micros()+3_000_000)
        answer=ipc(op,dict(args,until=deadline[0]))
        published.set()
        return answer
    monkeypatch.setattr(signed,"bridge",short)
    with ThreadPoolExecutor(max_workers=1) as pool, db() as peer:
        with peer.transaction():
            # A plain read of the Goal remains possible. Only the RPC's FOR UPDATE waits.
            peer.execute("SELECT id FROM goals WHERE id=%s AND org_id=%s FOR UPDATE",(c.goal,c.org))
            request=pool.submit(c.send)
            assert published.wait(5)
            while True:
                assert not request.done()
                peer.execute("SELECT pg_stat_clear_snapshot()")
                waiting,now=peer.execute("""SELECT EXISTS(
                  SELECT FROM pg_stat_activity WHERE datname=current_database()
                    AND usename='authenticator'
                    AND pg_backend_pid()=ANY(pg_blocking_pids(pid))),
                  (extract(epoch FROM clock_timestamp())*1000000)::bigint""").fetchone()
                assert now<deadline[0]
                if waiting:
                    break
                time.sleep(.02)
            time.sleep((deadline[0]-now)/1e6+.1)
            assert not request.done()
        result=request.result(timeout=8)
    assert result["status"]=="clarification_required" and result["reason"].endswith("P7702")
    assert c.published==1
    signed.snapshot(c,"unused")
