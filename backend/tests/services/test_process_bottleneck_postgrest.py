"""Real local SDK → PostgREST → disposable PostgreSQL, not deployed acceptance."""
import os
import socket
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from postgrest import SyncPostgrestClient

from app.services.optimization_suggestion_service import OptimizationSuggestionService
from app.services.process_mining_service import ProcessMiningService
from tests.audit_reader_pg_transport import tcp_pg_cluster
from tests.db.pg_harness import PG_BIN

POSTGREST = os.environ.get("GRAVITRE_POSTGREST_BIN")
pytestmark = pytest.mark.skipif(not POSTGREST or PG_BIN is None, reason="Requires disposable PostgreSQL/PostgREST")


@pytest.mark.asyncio
async def test_real_postgrest_bottleneck_joins_live_parent_before_limit():
    with tcp_pg_cluster() as pg:
        pg.psql("""
            CREATE ROLE evidence_reader NOLOGIN;
            CREATE ROLE evidence_authenticator LOGIN NOINHERIT;
            GRANT evidence_reader TO evidence_authenticator;
            CREATE TABLE workflow_runs(id int PRIMARY KEY, org_id text NOT NULL, run_type text NOT NULL);
            CREATE TABLE workflow_steps(
                id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                run_id int REFERENCES workflow_runs(id),
                org_id text NOT NULL, step_name text NOT NULL, step_type text NOT NULL,
                created_at timestamptz DEFAULT now(), status text NOT NULL,
                started_at timestamptz NOT NULL, completed_at timestamptz NOT NULL
            );
            INSERT INTO workflow_runs VALUES
                (1,'org-a','digital_twin'), (2,'org-a','dry_run'),
                (3,'org-b','execute'), (4,'org-a','execute');
            INSERT INTO workflow_steps(run_id,org_id,step_name,step_type,status,started_at,completed_at)
            SELECT r.id,'org-a',r.run_type,'tool','completed',now(),now()+interval '9 seconds'
            FROM workflow_runs r CROSS JOIN generate_series(1,3000) WHERE r.id IN (1,2,3);
            INSERT INTO workflow_steps(run_id,org_id,step_name,step_type,status,started_at,completed_at)
            SELECT 4,'org-a','Qualifying step','tool','completed',now(),now()+interval '2 seconds'
            FROM generate_series(1,3);
            GRANT USAGE ON SCHEMA public TO evidence_reader;
            GRANT SELECT ON workflow_runs,workflow_steps TO evidence_reader;
        """)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        env = {k: v for k, v in os.environ.items() if not k.startswith("PGRST_")}
        env.update(
            PGRST_DB_URI=f"postgresql://evidence_authenticator@127.0.0.1:{pg.port}/postgres",
            PGRST_DB_SCHEMAS="public", PGRST_DB_ANON_ROLE="evidence_reader",
            PGRST_SERVER_HOST="127.0.0.1", PGRST_SERVER_PORT=str(port),
        )
        with (pg.root / "bottleneck-rest.log").open("wb") as log:
            process = subprocess.Popen([POSTGREST], env=env, stdout=log, stderr=log)
            try:
                with httpx.Client(trust_env=False, timeout=5) as http:
                    for _ in range(100):
                        assert process.poll() is None, (pg.root / "bottleneck-rest.log").read_text()
                        try:
                            if http.get(base + "/workflow_steps?limit=0").is_success:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(.1)
                    else:
                        pytest.fail("PostgREST did not become ready")
                    settings = SimpleNamespace()
                    mining = ProcessMiningService(settings)
                    optimization = OptimizationSuggestionService(settings)
                    with (
                        SyncPostgrestClient(base, http_client=http) as db,
                        patch.object(mining, "_client", return_value=db),
                        patch("app.services.process_mining_service.get_process_mining_service", return_value=mining),
                        patch.object(optimization, "_insert_suggestion", AsyncMock(return_value={})) as write,
                    ):
                        await optimization._detect_process_mining_bottlenecks("org-a")
                    write.assert_awaited_once()
                    assert write.await_args.kwargs["target_entity_id"] == "Qualifying step"
                    assert write.await_args.kwargs["evidence"]["occurrences"] == 3
                    assert write.await_args.kwargs["evidence"]["avg_duration_ms"] == 2000.0
            finally:
                process.terminate()
                process.wait(timeout=5)
