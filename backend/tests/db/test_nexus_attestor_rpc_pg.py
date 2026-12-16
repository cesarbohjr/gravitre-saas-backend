"""Local PostgREST mapping only. No hosted roles or credentials."""
import os
import secrets
import socket
import subprocess
import time
from contextlib import ExitStack
from uuid import uuid4

import httpx
import jwt
import psycopg
import pytest
from postgrest import SyncPostgrestClient

from app.services.nexus_attestation_repository import attest_observed_recommendation
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, registration_dependencies


@requires_pg
def test_mapped_attestor_only(tmp_path, monkeypatch):
    binary = os.environ.get("GRAVITRE_POSTGREST_BIN")
    if not binary:
        pytest.skip("requires a disposable PostgREST executable")
    # PostgREST's URI is TCP; the shared PostgreSQL harness is Unix-socket
    # only unless the test explicitly enables disposable loopback.
    monkeypatch.setenv("GRAVITRE_PG_LOOPBACK", "1")
    migration = MIGRATIONS / "20261210004000_observed_pending_step_registration.sql"
    mapping = """
        CREATE ROLE fixture_api LOGIN NOINHERIT;
        GRANT anon,service_role,gravitre_model_attestor TO fixture_api;
    """
    with pg_cluster(DDL, *registration_dependencies(), migration.read_text(), mapping) as pg, ExitStack() as stack:
        db = stack.enter_context(psycopg.connect(host=pg.host, port=pg.port, user="postgres",
                                                dbname="postgres", autocommit=True))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        secret = secrets.token_hex(32)
        process = subprocess.Popen([binary], env={
            "HOME": str(tmp_path), "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port),
            "PGRST_DB_URI": f"postgresql://fixture_api@127.0.0.1:{pg.port}/postgres",
            "PGRST_DB_ANON_ROLE": "anon", "PGRST_JWT_SECRET": secret,
        }, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        stack.callback(process.wait, 5)
        stack.callback(process.terminate)
        url = f"http://127.0.0.1:{port}"
        with httpx.Client(trust_env=False) as http:
            for _ in range(100):
                try:
                    if http.get(url).is_success:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("disposable PostgREST unavailable")
        def client(role):
            token = jwt.encode({"role": role, "exp": int(time.time()) + 120}, secret, algorithm="HS256")
            return stack.enter_context(SyncPostgrestClient(url, headers={"Authorization": f"Bearer {token}"}))
        logger = client("service_role")
        producer = client("gravitre_model_attestor")
        org, call, env, decision = (uuid4() for _ in range(4))
        db.execute("INSERT INTO organizations VALUES (%s)", (org,))
        logger.from_("model_calls").insert(dict(id=str(call), org_id=str(org), task_type="decision_reasoning",
                                                provider="fixture", model_name="fixture-model")).execute()
        args = dict(model_call_id=call, org_id=org, environment_id=env, decision_id=decision,
                    model="fixture-model", provider="fixture", recommendation_id="rec-one", action_key="fixture.create")
        assert not attest_observed_recommendation(None, **args)
        assert not attest_observed_recommendation(logger, **args)
        assert db.execute("SELECT count(*) FROM nexus_model_call_attestations").fetchone() == (0,)
        assert attest_observed_recommendation(producer, **args)
        assert not attest_observed_recommendation(producer, **args)
        assert db.execute("""SELECT model_call_id,org_id,environment_id,decision_id,requested_model,provider,
                                    recommendation_id,action_key FROM nexus_model_call_attestations""").fetchall() == [
            (call, org, env, decision, "fixture-model", "fixture", "rec-one", "fixture.create")]
        assert db.execute("""SELECT (SELECT count(*) FROM core_planner_step_handoffs),
                                    (SELECT count(*) FROM nexus_step_consent_pins)""").fetchone() == (0, 0)
