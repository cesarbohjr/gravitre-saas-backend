"""Retention races at the DELETE boundary of a disposable PostgREST server."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
import socket
import subprocess
from threading import Barrier
import time

import httpx
from postgrest import SyncPostgrestClient
import pytest

from app.services.knowledge_retention import run_retention_prune
from tests.db.pg_harness import pg_cluster, requires_pg


@requires_pg
@pytest.mark.parametrize("race", ["refresh", "competing_workers"])
def test_retention_audit_matches_committed_deletions(monkeypatch, race):
    binary = os.environ.get("GRAVITRE_POSTGREST_BIN")
    if not binary:
        pytest.skip("set GRAVITRE_POSTGREST_BIN for disposable PostgREST")
    # This fixture's PostgREST URI uses TCP, unlike the default PG harness.
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    schema = """
        CREATE ROLE retention_reader;
        CREATE TABLE organizations(id text PRIMARY KEY, settings jsonb);
        CREATE TABLE rag_sources(id text PRIMARY KEY, org_id text, type text);
        CREATE TABLE rag_documents(id text PRIMARY KEY, org_id text, source_id text, updated_at timestamptz);
        GRANT SELECT ON organizations, rag_sources, rag_documents TO retention_reader;
        GRANT DELETE ON rag_documents TO retention_reader;
        INSERT INTO organizations VALUES ('org','{"sourceDataGovernance":{"retentionDays":{"hubspot":30}}}');
        INSERT INTO rag_sources VALUES ('source','org','hubspot'),('other','org','notion');
        INSERT INTO rag_documents VALUES ('candidate','org','source','2000-01-01'),
            ('expired','org','source','2000-01-01'), ('foreign','foreign','source','2000-01-01'),
            ('other-source','org','other','2000-01-01');
    """
    audits = []
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda _, **event: audits.append(event))
    with pg_cluster(schema) as pg, ExitStack() as stack:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen([binary], env={
            "PGRST_DB_URI": f"postgresql://postgres@127.0.0.1:{pg.port}/postgres",
            "PGRST_DB_ANON_ROLE": "retention_reader", "PGRST_SERVER_HOST": "127.0.0.1",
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
        workers = 2 if race == "competing_workers" else 1
        barrier = Barrier(workers)
        def before_request(request):
            if request.method == "DELETE":
                if race == "refresh":
                    pg.psql("UPDATE rag_documents SET updated_at=now() WHERE id='candidate'")
                barrier.wait(timeout=10)
        delete_counts = []
        def after_response(response):
            if response.request.method == "DELETE":
                delete_counts.append((response.status_code, response.headers.get("content-range")))
        def work():
            with httpx.Client(trust_env=False, event_hooks={"request": [before_request], "response": [after_response]}) as http:
                with SyncPostgrestClient(url, http_client=http) as client:
                    return run_retention_prune(client)
        with ThreadPoolExecutor(workers) as pool:
            results = list(pool.map(lambda _: work(), range(workers)))
        assert sorted(delete_counts) == ([(204, "*/0"), (204, "*/2")] if workers == 2 else [(204, "*/1")])
        expected = 2 if workers == 2 else 1
        assert [result for result in results if result] == [{"org":{"hubspot":expected}}]
        assert len(audits) == 1 and audits[0]["metadata"]["removed"] == {"hubspot":expected}
        survivors = pg.psql("SELECT id FROM rag_documents ORDER BY id").stdout.split()
        assert survivors == (["candidate"] if race == "refresh" else []) + ["foreign","other-source"]
