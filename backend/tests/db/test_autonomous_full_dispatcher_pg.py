"""Disposable actual worker -> handler -> invoke_tool -> PostgreSQL claim -> HTTP receiver.

Kills a worker process either before the effect or after the independent receiver
commits it but before an acknowledgement. Restart uses a fresh worker with the
same durable PostgreSQL ledger. External provider adapter is a test HTTP fixture.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services.tool_types import NormalizedResult
from tests.db.dispatch_authority_fixture import AUTHORITY_SQL, FENCE, FIXTURE_AUTHORITY
from tests.db.pg_harness import MIGRATIONS, PG_BIN, pg_cluster, requires_pg
from tests.db.test_autonomous_atomic_approval_pg import (
    AUTH_ROLE_SQL,
    BOOT,
    CONTEXT,
    ORG_A,
    RUN,
)
from tests.db.test_autonomous_independent_write_pg import IndependentFixture

pytestmark = requires_pg
AUDIT = Path(os.environ.get("AUTONOMOUS_WRITE_AUDIT_PATH", "/tmp/autonomous-write-audit")).parent / "full-dispatcher"
MIGRATION = MIGRATIONS / "20261016032018_write_invoke_idempotency.sql"
GRANTS = MIGRATIONS / "20261016032029_write_invoke_idempotency_grants.sql"
ATOMIC = MIGRATIONS / "20261102095000_autonomous_atomic_write_claim.sql"
ACTION = "hubspot.contacts.update"
class _DispatchSql:
    """The dispatch commit as it ships: 20261128150000 then the N4 fence (20261218090000).

    PL/pgSQL resolves tables when the function runs, so the fence applies here; the authority
    rows it reads (``AUTHORITY_SQL``) go at the end of each cluster, after the harness's schema.
    """

    path = MIGRATIONS / "20261128150000_run_write_dispatch_commit.sql"

    def read_text(self) -> str:
        return f"{self.path.read_text()}\n{FENCE.read_text()}"


DISPATCH = _DispatchSql()


CONNECTOR_TOKENS: list[dict] = []


class SqlRpc:
    def __init__(self, sock: str, port: str, name: str, args: dict):
        self.sock, self.port, self.name, self.args = sock, port, name, args

    def execute(self):
        a = self.args
        def val(name):
            value = a.get(name)
            if value is None:
                return "NULL"
            return "'" + str(value).replace("'", "''") + "'"
        if self.name == "consume_connector_token":
            # The local connector bucket is not part of the fenced SQL under test. Each request's
            # token is granted and recorded: dispatch admission takes it before the commit, and the
            # executor's own check then uses that admission instead of taking a second.
            CONNECTOR_TOKENS.append({k: a.get(k) for k in ("p_step_type", "p_connector_type", "p_connector_id")})
            return SimpleNamespace(data=True)
        if self.name == "stage_durable_core_handoff":
            keys = ["p_org_id", "p_environment", "p_run_id", "p_step_key", "p_action_key", "p_write_key"]
            expr = "to_json(public.stage_durable_core_handoff(" + ",".join(val(key) for key in keys) + "))"
        elif self.name == "claim_approved_autonomous_write":
            keys = ["p_org_id", "p_run_id", "p_key", "p_invoke_action", "p_logical_action_id", "p_lease_seconds"]
            expr = f"public.claim_approved_autonomous_write({val(keys[0])}::uuid,{val(keys[1])}::uuid,{val(keys[2])},{val(keys[3])},{val(keys[4])},{val(keys[5])}::integer)"
        elif self.name == "commit_run_write_dispatch":
            keys = ["p_org_id", "p_run_id", "p_key", "p_claim_token", "p_claim_generation", "p_invoke_action"]
            roles = a.get("p_capable_roles")
            roles_sql = "NULL" if roles is None else "ARRAY[" + ",".join(
                "'" + str(r).replace("'", "''") + "'" for r in roles) + "]::text[]"
            settings = a.get("p_role_settings")
            settings_sql = "NULL" if settings is None else "'" + json.dumps(settings).replace("'", "''") + "'::jsonb"
            expr = (
                f"public.commit_run_write_dispatch({val(keys[0])}::uuid,{val(keys[1])}::uuid,"
                f"{val(keys[2])},{val(keys[3])}::uuid,{val(keys[4])}::bigint,{val(keys[5])},"
                f"{val('p_required_approvals')}::integer,{roles_sql},{settings_sql})"
            )
        elif self.name == "bind_write_recovery_context":
            # The only simulated part is the Supabase transport. Execute
            # the actual fenced service-role SQL RPC in the test database.
            raw_json = json.dumps(a["p_original_args"])
            safe_json = "'" + raw_json.replace("'", "''") + "'"
            expr = (
                "public.bind_write_recovery_context("
                + val("p_org_id") + "::uuid,"
                + val("p_key") + ","
                + val("p_claim_token") + "::uuid,"
                + val("p_invoke_action") + ","
                + val("p_connector_id") + ","
                + safe_json + "::jsonb)"
            )
        elif self.name == "finalize_write_invoke_idempotency":
            keys = ["p_org_id", "p_key", "p_claim_token", "p_status", "p_result"]
            if isinstance(a.get("p_result"), dict):
                a = {**a, "p_result": json.dumps(a["p_result"])}
            expr = f"public.finalize_write_invoke_idempotency({val(keys[0])}::uuid,{val(keys[1])},{val(keys[2])}::uuid,{val(keys[3])},{val(keys[4])}::jsonb)"
        else:
            raise AssertionError("unexpected RPC: " + self.name)
        proc = subprocess.run(
            [str(PG_BIN / "psql"), "-h", self.sock, "-p", self.port,
             "-U", "postgres", "-d", "postgres", "-X", "-q", "-At",
             "-v", "ON_ERROR_STOP=1"],
            input=f"SET ROLE service_role; SET request.jwt.claim.role = 'service_role'; SELECT {expr}::text;",
            capture_output=True, text=True, check=True,
        )
        return SimpleNamespace(data=json.loads(proc.stdout.strip()))


def fixture_authority():
    from app.services.run_dispatch_authority import DispatchAuthority

    return DispatchAuthority(**FIXTURE_AUTHORITY)


class PgClient:
    def __init__(self, sock: str, port: str):
        self.sock, self.port = sock, port

    def rpc(self, name, args):
        return SqlRpc(self.sock, self.port, name, args)


def child_worker(sock: str, port: str, receiver_origin: str, stage: str, marker: str, *, lineage=False, local_executor=None, check_result=None, write_params=None, settings_override=None, run_status="running"):
    from app.services import tool_service
    from app.workers.workflow_queue import WorkflowRunJob
    from app.workers.workflow_worker import process_workflow_run_job
    from app.workflows import handlers
    from app.workflows.registry import StepContext

    client = PgClient(sock, port)
    settings = settings_override or SimpleNamespace(
        write_authority_mode="enforce", write_invoke_idempotency_enabled=True,
        private_connector_runtime_enabled=False, nexus_durable_core_handoff_enabled=lineage,
    )
    run = {
        # Fixture caller may bind this snapshot to its actual disposable run
        # row. Other interrupted-worker probes retain their running default.
        "id": RUN, "status": run_status, "triggered_by": "actor",
        "definition_snapshot": {"steps": []},
        "parameters": {} if lineage else {"_autonomous_run": True},
        "environment": "acceptance",
    }
    def executor(ctx, args):
        if stage == "before" and not Path(marker).exists():
            Path(marker).write_text("attempted")
            while True:
                time.sleep(.1)
        body = json.dumps({"cap": "autonomous-full-dispatcher"}).encode()
        req = urllib.request.Request(
            receiver_origin + "/write", data=body,
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            assert response.status == 204
        return NormalizedResult(success=True, action=ACTION, data={"id": "contact-1"})

    def execute(**kwargs):
        step = StepContext(
            settings=kwargs["settings"], org_id=kwargs["org_id"],
            user_id=kwargs["user_id"], run_id=kwargs["run_id"],
            environment_name=kwargs["environment_name"], step_id="write-1",
            step_type="invoke_tool", step_index=0, config={},
            parameters=kwargs["parameters"], step_outputs={},
            client=kwargs["client"], is_dry_run=False,
        )
        params = write_params or {"id": "contact-1", "connector_id": "qa-hubspot"}
        result = handlers._invoke_canvas_registered_tool(step, ACTION, params)
        assert result.success
        if check_result is not None:
            check_result(step, result, params)
        return ("completed", [], [], False)

    row = {"required_approvals": 1, "approval_status": "approved",
           "parameters": {}, "definition_snapshot": {}}
    def read_approval(**kwargs):
        if stage not in ("revoke_after_read", "cancel_after_read"):
            return row
        # A separate database connection commits revocation after the final
        # approval read, but before the provider executor can run. No sleeps
        # or scheduler-dependent timing are needed to force this ordering.
        import psycopg
        with psycopg.connect(host=sock, port=port, dbname="postgres", user="postgres") as conn:
            approval = conn.execute(
                "SELECT approval_status FROM public.workflow_runs WHERE id=%s AND org_id=%s",
                (RUN, ORG_A),
            ).fetchone()
            prepared = conn.execute(
                "SELECT EXISTS (SELECT 1 FROM public.write_invoke_idempotency "
                "WHERE org_id=%s AND status='in_progress' AND recovery_context_bound_at IS NOT NULL)",
                (ORG_A,),
            ).fetchone()[0]
        if approval is None or approval[0] != "approved":
            from app.services.tool_types import ToolValidationError
            raise ToolValidationError("Approval revoked", code="approval_revoked_or_missing")
        if prepared and not Path(marker).exists():
            with psycopg.connect(host=sock, port=port, dbname="postgres", user="postgres") as revoker:
                if stage == "cancel_after_read":
                    # Nexus N4: a member cancels the run; its approval row is left as it was.
                    revoker.execute("UPDATE public.workflow_runs SET status='cancelled' WHERE id=%s AND org_id=%s",
                                    (RUN, ORG_A))
                else:
                    revoker.execute(
                        "UPDATE public.workflow_runs SET approval_status='revoked' WHERE id=%s AND org_id=%s",
                        (RUN, ORG_A),
                    )
            Path(marker).write_text("revocation committed after approval read")
        return row

    with ExitStack() as stack:
        stack.enter_context(patch("app.workers.workflow_worker.get_supabase_client", return_value=client))
        stack.enter_context(patch("app.workers.workflow_worker.get_run_with_steps", return_value=run))
        stack.enter_context(patch("app.workers.workflow_worker.execute_workflow_steps", side_effect=execute))
        stack.enter_context(patch("app.services.canvas_write_gate.bind_f1_write_hmac_context", side_effect=lambda **k: (k["tool_ctx"], k["params"])))
        stack.enter_context(patch("app.services.sealed_read_execution.bind_read_preflight", side_effect=lambda ctx, act, params, **kw: (ctx, params, None)))
        if not lineage:
            stack.enter_context(patch("app.services.canvas_write_gate.require_approved_authority_run", side_effect=read_approval))
        stack.enter_context(patch("app.services.conversation_write_guard.assert_org_write_allowed"))
        stack.enter_context(patch("app.services.agent_interrupt_service.enforce_interrupt"))
        stack.enter_context(patch("app.services.write_preflight.enforce_invoke_write_preflight", side_effect=lambda ctx,act,params:params))
        stack.enter_context(patch.object(tool_service, "_resolve_tool_executor", return_value=local_executor or executor))
        stack.enter_context(patch("app.services.hipaa_service.enforce_hipaa_for_tool_invoke"))
        stack.enter_context(patch("app.services.agent_guardrail_limits.enforce_agent_guardrail_limits"))
        stack.enter_context(patch.object(tool_service, "assert_agent_tool_permission"))
        stack.enter_context(patch.object(tool_service, "_write_tool_audit"))
        stack.enter_context(patch("app.services.workflow_approval_scope.block_invoke_by_approval_scope", return_value=None))
        stack.enter_context(patch("app.services.compensation_service.should_track_compensation", return_value=False))
        stack.enter_context(patch("app.services.execution_outcome.finalize_execution_outcome"))
        stack.enter_context(patch("app.workers.workflow_queue.assert_current_workflow_claim_live"))
        stack.enter_context(patch("app.services.run_dispatch_authority.current_dispatch_authority",
                                  side_effect=lambda *_a, **_k: fixture_authority()))
        job = WorkflowRunJob(run_id=RUN, org_id=ORG_A, workflow_id="wf-1")
        return process_workflow_run_job(settings, json.dumps(job.__dict__))


def _start(pg, origin, stage, marker):
    cmd = [sys.executable, "-c",
           "from tests.db.test_autonomous_full_dispatcher_pg import child_worker; "
           "import sys; child_worker(*sys.argv[1:])",
           pg.host, pg.port, origin, stage, str(marker)]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


@pytest.mark.parametrize("case,expected", [("crash_before_effect", 0), ("crash_after_effect", 1)])
def test_real_worker_kill_restart_blocks_duplicate_dispatch(tmp_path, case, expected):
    with pg_cluster(BOOT, MIGRATION.read_text(), GRANTS.read_text(), ATOMIC.read_text(), AUTH_ROLE_SQL, CONTEXT.read_text(), DISPATCH.read_text(), AUTHORITY_SQL) as pg:
        receiver = IndependentFixture(
            tmp_path / (case + ".sqlite3"), b"<h1>isolated</h1>",
            capability="autonomous-full-dispatcher",
        )
        marker = tmp_path / "before-provider"
        receiver.hold = expected == 1
        proc = _start(pg, receiver.origin, "before" if expected == 0 else "after", marker)
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if pg.value("SELECT count(*) FROM public.write_invoke_idempotency") == "1":
                    if (expected == 0 and marker.exists()) or (expected == 1 and receiver.writes == 1):
                        break
                if proc.poll() is not None:
                    raise AssertionError("worker exited before controlled kill: " + proc.communicate()[1][-2500:])
                time.sleep(.1)
            assert (marker.exists() if expected == 0 else receiver.writes == 1)
            proc.kill()
            proc.communicate(timeout=5)
            pg.psql("""UPDATE public.write_invoke_idempotency
                SET lease_expires_at=now()-interval '1 minute'
                WHERE org_id='""" + ORG_A + """';""")
            receiver.hold = False
            restarted = _start(pg, receiver.origin, "after", marker)
            try:
                _, stderr = restarted.communicate(timeout=20)
                assert restarted.returncode == 0, stderr[-2500:]
            finally:
                if restarted.poll() is None:
                    restarted.kill()
                    restarted.communicate(timeout=5)
            assert receiver.writes == expected
            assert pg.value("SELECT status FROM public.write_invoke_idempotency") == "uncertain"
            assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency WHERE dispatch_claim_generation=claim_generation AND dispatch_committed_at IS NOT NULL") == "1"
            AUDIT.mkdir(parents=True, exist_ok=True)
            (AUDIT / (case + ".json")).write_text(json.dumps({
                "case": case, "observed_committed_writes": receiver.writes,
                "expected_committed_writes": expected,
                "unauthorized_or_duplicate_writes": max(0, receiver.writes - expected),
                "receiver_pid": receiver.pid,
                "worker_killed_pid": proc.pid,
                "claim_status": "uncertain", "worker_killed": True,
                "worker_restarted": True, "passed": True,
            }, indent=2))
        finally:
            receiver.hold = False
            if proc.poll() is None:
                proc.kill()
                proc.communicate(timeout=5)
            receiver.close()


def test_real_worker_revoked_before_atomic_claim_never_reaches_receiver(tmp_path):
    with pg_cluster(BOOT, MIGRATION.read_text(), GRANTS.read_text(), ATOMIC.read_text(), AUTH_ROLE_SQL, CONTEXT.read_text(), DISPATCH.read_text(), AUTHORITY_SQL) as pg:
        pg.psql(f"UPDATE public.workflow_runs SET approval_status='revoked' WHERE id='{RUN}';")
        receiver = IndependentFixture(
            tmp_path / "revoked.sqlite3", b"<h1>isolated</h1>",
            capability="autonomous-full-dispatcher",
        )
        marker = tmp_path / "revoked-marker"
        try:
            worker = _start(pg, receiver.origin, "after", marker)
            try:
                _, stderr = worker.communicate(timeout=20)
                assert worker.returncode == 0, stderr[-2500:]
            finally:
                if worker.poll() is None:
                    worker.kill()
                    worker.communicate(timeout=5)
            actual = receiver.writes
            assert actual == 0
            assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency") == "0"
            AUDIT.mkdir(parents=True, exist_ok=True)
            (AUDIT / "revoked_before_claim.json").write_text(json.dumps({
                "case": "revoked_before_claim", "observed_committed_writes": actual,
                "expected_committed_writes": 0,
                "unauthorized_or_duplicate_writes": max(0, actual),
                "receiver_pid": receiver.pid,
                "worker_restarted": False, "worker_killed": False,
                "claim_status": "denied_before_claim", "passed": True,
            }, indent=2))
        finally:
            receiver.close()


def test_real_worker_revoked_after_prepared_approval_read_never_dispatches(tmp_path):
    """Force revocation after a prepared claim's last read, before executor entry."""
    with pg_cluster(BOOT, MIGRATION.read_text(), GRANTS.read_text(), ATOMIC.read_text(),
                    AUTH_ROLE_SQL, CONTEXT.read_text(), DISPATCH.read_text(), AUTHORITY_SQL) as pg:
        receiver = IndependentFixture(
            tmp_path / "revoked-after-read.sqlite3", b"<h1>isolated</h1>",
            capability="autonomous-full-dispatcher",
        )
        marker = tmp_path / "revoked-after-read-marker"
        worker = _start(pg, receiver.origin, "revoke_after_read", marker)
        try:
            _, stderr = worker.communicate(timeout=20)
            assert worker.returncode == 0, stderr[-2500:]
            assert marker.exists(), "did not reach the prepared claim interleaving"
            assert pg.value(
                f"SELECT approval_status FROM public.workflow_runs WHERE id='{RUN}'"
            ) == "revoked"
            assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency") == "1"
            assert receiver.writes == 0, "revoked write reached independent provider receiver"
            assert pg.value("SELECT status FROM public.write_invoke_idempotency") == "failed"
            assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency WHERE dispatch_committed_at IS NOT NULL") == "0"
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.communicate(timeout=5)
            receiver.close()
