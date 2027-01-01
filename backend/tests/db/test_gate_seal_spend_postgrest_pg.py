"""N1 (Nexus 7676939960): a gate approval is bound to one write attempt, at a real PostgREST.

The binding is a conditional PATCH of the gate's decision row
(``output_snapshot->>seal_spent_by=is.null``). Two attempts racing for one approval: exactly
one is admitted. A retry that recreates the write row finds the approval bound elsewhere.
"""
import json
import os
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier

import httpx
import pytest
from postgrest import SyncPostgrestClient

from app.services import gate_write_seal
from app.services.gate_write_seal import (
    SEAL_SPENT_KEY,
    _fingerprint,
    gate_seal_is_current,
)
from tests.db.pg_harness import pg_cluster, requires_pg

_ARGS = {"deal_id": "D-7", "properties": {"hs_next_step": "Call"}}
_SHOWN = {"node_id": "update-deal", "invoke_action": "capability.crm.deal.update", "arguments": _ARGS,
          "fingerprint": _fingerprint("capability.crm.deal.update", _ARGS)}
_SEAL = {**_SHOWN, "gate_node_id": "approve"}
_DECISION = {"approved": True, "decision": "approved", "approval_context": {"proposed_writes": [_SHOWN]}}


def _schema() -> str:
    return f"""
        CREATE ROLE seal_writer;
        CREATE TABLE workflow_steps(id text PRIMARY KEY, org_id text, run_id text, step_id text,
                                    step_index int, status text, output_snapshot jsonb);
        GRANT SELECT, UPDATE ON workflow_steps TO seal_writer;
        INSERT INTO workflow_steps VALUES
            ('gate','org','run','approve',2,'completed','{json.dumps(_DECISION)}'),
            ('write','org','run','update-deal',3,'running',NULL);
    """


@pytest.fixture
def rest(monkeypatch):
    binary = os.environ.get("GRAVITRE_POSTGREST_BIN")
    if not binary:
        pytest.skip("set GRAVITRE_POSTGREST_BIN for disposable PostgREST")
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")  # PostgREST reaches the cluster over loopback TCP
    with pg_cluster(_schema()) as pg, ExitStack() as stack:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen([binary], env={
            "PGRST_DB_URI": f"postgresql://postgres@127.0.0.1:{pg.port}/postgres",
            "PGRST_DB_ANON_ROLE": "seal_writer", "PGRST_SERVER_HOST": "127.0.0.1",
            "PGRST_SERVER_PORT": str(port),
        }, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        stack.callback(process.wait, 5)
        stack.callback(process.terminate)
        url = f"http://127.0.0.1:{port}"
        with httpx.Client(trust_env=False) as probe:
            for _ in range(100):
                try:
                    if probe.get(url).is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("loopback PostgREST startup timed out")
        yield pg, url


def _client(url, hooks=None):
    http = httpx.Client(trust_env=False, event_hooks=hooks or {})
    return SyncPostgrestClient(url, http_client=http)


def _spent(pg) -> str:
    return pg.psql(f"SELECT output_snapshot->>'{SEAL_SPENT_KEY}' FROM workflow_steps WHERE id='gate'").stdout.strip()


@requires_pg
def test_the_first_attempt_binds_the_approval_and_a_retried_row_is_refused(rest):
    pg, url = rest
    with _client(url) as client:
        assert gate_seal_is_current(client, "org", "run", _SEAL)
        assert _spent(pg) == "write"
        assert gate_seal_is_current(client, "org", "run", _SEAL)  # the same attempt again
        # retry_workflow_step: the write's row is deleted and recreated as a new attempt.
        pg.psql("DELETE FROM workflow_steps WHERE id='write'; "
                "INSERT INTO workflow_steps VALUES ('write-retry','org','run','update-deal',3,'running',NULL)")
        assert not gate_seal_is_current(client, "org", "run", _SEAL)
        assert _spent(pg) == "write"
        decision = json.loads(pg.psql("SELECT output_snapshot FROM workflow_steps WHERE id='gate'").stdout)
        assert {k: v for k, v in decision.items() if k != SEAL_SPENT_KEY} == _DECISION  # nothing else changed


@requires_pg
def test_two_attempts_racing_for_one_approval_admit_exactly_one(rest):
    pg, url = rest
    barrier = Barrier(2)

    def before(request):
        if request.method == "PATCH":
            barrier.wait(timeout=10)

    def claim(attempt):
        with _client(url, {"request": [before]}) as client:
            row = client.table("workflow_steps").select("id,step_index,status,output_snapshot") \
                .eq("id", "gate").execute().data[0]
            return gate_write_seal._spend_on(client, "org", "run", row, row["output_snapshot"], attempt)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(claim, ["attempt-a", "attempt-b"]))
    assert sorted(results) == [False, True]
    assert _spent(pg) == ("attempt-a" if results[0] else "attempt-b")


@requires_pg
def test_an_approval_of_two_writes_is_spent_by_each_once_and_a_race_loses_neither_binding(rest):
    pg, url = rest
    other = {**_SHOWN, "node_id": "update-other"}
    both = json.dumps({**_DECISION, "approval_context": {"proposed_writes": [_SHOWN, other]}})
    pg.psql(f"UPDATE workflow_steps SET output_snapshot='{both}' WHERE id='gate'; "
            "INSERT INTO workflow_steps VALUES ('write-2','org','run','update-other',4,'running',NULL)")
    with _client(url) as client:
        stale = client.table("workflow_steps").select("id,step_index,status,output_snapshot").eq("id", "gate").execute().data[0]
        assert gate_seal_is_current(client, "org", "run", _SEAL)
        # Read before the first was bound: writing it would drop that binding, so nothing is written.
        assert not gate_write_seal._spend_on(client, "org", "run", stale, stale["output_snapshot"], "write-2", "update-other")
        assert gate_seal_is_current(client, "org", "run", {**_SEAL, "node_id": "update-other"})
        held = client.table("workflow_steps").select("output_snapshot").eq("id", "gate").execute().data[0]["output_snapshot"]
        assert held["seals_spent_by"] == {"update-deal": "write", "update-other": "write-2"}
        # As it was after the first: a later writer that saw only one binding is refused too.
        one = {**held, "seals_spent_by": {"update-deal": "write"}, "seals_spent": 1}
        assert not gate_write_seal._spend_on(client, "org", "run", stale, one, "write-3", "third")
        pg.psql("DELETE FROM workflow_steps WHERE id='write-2'; INSERT INTO workflow_steps VALUES ('write-2b','org','run','update-other',4,'running',NULL)")
        assert not gate_seal_is_current(client, "org", "run", {**_SEAL, "node_id": "update-other"})
