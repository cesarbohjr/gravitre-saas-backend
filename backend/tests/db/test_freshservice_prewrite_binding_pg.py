"""Pre-write Freshservice binding on the real write spine (disposable PostgreSQL).

A prepared (sealed) Objective run reaches ``invoke_tool`` through the workflow
worker. Before dispatch commits, the shared connector contract re-verifies the
tenant, the original Freshservice account and the ticket scope against the
provider. Real: the worker, ``invoke_tool``, staging/claim/recovery-binding/
dispatch-commit/finalize RPCs and the real ``freshservice.tickets.update_status``
executor. Fixture boundary: Nango and Freshservice answer from the documented
response fixtures (no network). The run is placed in its approved state
directly; the approval route itself is proven in the Freshservice receipt test.
"""
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.config import Settings
from app.services import managed_service_desk_tools as desk
from tests.db import test_autonomous_full_dispatcher_pg as worker
from tests.db import test_objective_freshservice_receipt_pg as receipt
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import ENV, Query
from tests.db.test_objective_reviewer_eligibility_pg import _rpc
from tests.services.test_freshservice_write_binding import CONNECTOR, Provider, _binding

pytestmark = requires_pg
ORG, RUN = worker.ORG_A, worker.RUN
WRITE = {"connector_id": CONNECTOR, "ticket_id": 4242, "status": 4}


def _register_observed_lineage(db, step):
    """The prepared write's observed step lineage, registered as test_observed_handoff_staging_pg does."""
    decision, call = uuid4(), uuid4()
    with db.transaction():
        db.execute("SET LOCAL request.jwt.claim.role='service_role'")
        db.execute("INSERT INTO model_calls(id,org_id,task_type,provider,model_name) "
                   "VALUES(%s,%s,'decision_reasoning','fixture','model')", (call, ORG))
        db.execute("SET LOCAL ROLE gravitre_model_attestor")
        assert db.execute("SELECT attest_nexus_moderated_model_call(%s,%s,%s,%s,'model','fixture','rec',%s)",
                          (call, ORG, ENV, decision, desk.FRESHSERVICE_STATUS_WRITE)).fetchone() == (True,)
        db.execute("SET LOCAL ROLE service_role")
        assert db.execute("""SELECT register_nexus_observed_handoff(%s,%s,'acceptance',%s,%s,%s,%s,
                    'model-selector','v1','seg','llm:fast',%s,'model','fixture','rec')""",
                          (ORG, ENV, RUN, step, desk.FRESHSERVICE_STATUS_WRITE, decision, call)).fetchone() == ("unconsented",)
        db.execute("RESET ROLE")


@pytest.mark.parametrize("case,refusal", [
    ("verified", None),
    ("account_moved", "freshservice_binding_account"),
    ("ticket_moved", "freshservice_binding_ticket"),
    ("tenant_moved", "freshservice_binding_tenant"),
])
def test_sealed_freshservice_write_is_reverified_before_dispatch(case, refusal, monkeypatch):
    with pg_cluster(*receipt._schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        step = receipt._seed(db)
        binding = {**_binding(), "scope": {**_binding()["scope"], "org_id": ORG}}
        db.execute("UPDATE workflow_runs SET definition_snapshot = definition_snapshot || %s WHERE id=%s",
                   (Jsonb({"_core_objective_binding": binding}), RUN))
        _register_observed_lineage(db, step)
        db.execute("UPDATE workflow_runs SET status='running', approval_status='approved' WHERE id=%s", (RUN,))
        db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s", (step,))
        db.execute("SET request.jwt.claim.role='service_role'")
        monkeypatch.setattr(worker, "ACTION", desk.FRESHSERVICE_STATUS_WRITE)
        route_client = SimpleNamespace(table=lambda t: Query(db, t, lambda: None), rpc=_rpc(db))
        monkeypatch.setattr(worker.PgClient, "table", lambda _, t: route_client.table(t), raising=False)
        monkeypatch.setattr("app.services.write_success_verification.schedule_write_success_verification",
                            lambda **_: None)

        provider = Provider()
        provider.connection["tags"]["organization_id"] = ORG
        provider.connector["org_id"] = ORG
        db.execute("""INSERT INTO connectors(id,org_id,environment,type,status,config,updated_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET
                   org_id=excluded.org_id,environment=excluded.environment,type=excluded.type,
                   status=excluded.status,config=excluded.config,updated_at=excluded.updated_at""",
                   (CONNECTOR, ORG, provider.connector["environment"], provider.connector["type"],
                    provider.connector["status"], Jsonb(provider.connector["config"]), provider.connector["updated_at"]))
        provider.install(monkeypatch)
        # What changed at the provider after the reviewer approved.
        if case == "account_moved":
            provider.connection["connection_config"]["subdomain"] = "other-msp"
        elif case == "ticket_moved":
            provider.ticket["ticket"]["workspace_id"] = 8
        elif case == "tenant_moved":
            provider.connection["tags"]["connector_id"] = "22222222-2222-4222-8222-222222222222"

        rpc_trace, original = [], worker.SqlRpc.execute

        def traced(request):
            result = original(request)
            rpc_trace.append((request.name, result.data.get("outcome") if isinstance(result.data, dict) else result.data))
            return result
        monkeypatch.setattr(worker.SqlRpc, "execute", traced)

        refusals = []
        original_verify = desk.verify_freshservice_write_binding

        def watched_verify(*args, **kwargs):
            try:
                return original_verify(*args, **kwargs)
            except desk.ToolValidationError as exc:
                refusals.append(exc.code)
                raise
        monkeypatch.setattr(desk, "verify_freshservice_write_binding", watched_verify)

        def run_worker():
            try:
                return worker.child_worker(pg.host, pg.port, "", "lineage", "", lineage=True,
                                           local_executor=desk._freshservice_ticket_update_status,
                                           write_params=dict(WRITE), settings_override=Settings(
                                               write_authority_mode="enforce", write_invoke_idempotency_enabled=True,
                                               private_connector_runtime_enabled=False, nexus_durable_core_handoff_enabled=True,
                                               nango_secret_key="fixture-only", nango_webhook_signing_key="fixture-only"))
            except AssertionError:
                return None

        done = run_worker()
        receipts = db.execute("""SELECT status, dispatch_committed_at IS NOT NULL, authority_run_id::text
                                 FROM write_invoke_idempotency""").fetchall()
        writes = [c for c in provider.calls if c[0] == "PUT"]
        if refusal is None:
            assert done
            assert provider.calls == [("GET", "/api/v2/tickets/4242"), ("PUT", "/api/v2/tickets/4242")]
            assert receipts == [("completed", True, RUN)]
            return

        # Refused before dispatch: nothing sent, the reservation released as failed, never uncertain.
        assert not done and writes == []
        assert ("commit_run_write_dispatch", "committed") not in rpc_trace
        assert not any(name == "commit_run_write_dispatch" for name, _ in rpc_trace)
        assert receipts == [("failed", False, RUN)]
        # The refusal names which scope moved; only the ticket check needed a provider read.
        assert (case == "ticket_moved") == (provider.calls == [("GET", "/api/v2/tickets/4242")])
        assert provider.calls in ([], [("GET", "/api/v2/tickets/4242")])
        assert refusal in refusals

        # Recovery: once the provider is back in its approved state, the same sealed write
        # completes exactly once (the refused reservation was released, not stuck uncertain).
        restored = Provider()
        provider.connection = restored.connection
        provider.connection["tags"]["organization_id"] = ORG
        provider.ticket = restored.ticket
        provider.calls.clear()
        db.execute("UPDATE workflow_runs SET status='running' WHERE id=%s", (RUN,))
        db.execute("UPDATE workflow_steps SET status='running' WHERE id=%s", (step,))
        assert run_worker()
        assert provider.calls == [("GET", "/api/v2/tickets/4242"), ("PUT", "/api/v2/tickets/4242")]
        assert db.execute("""SELECT status, dispatch_committed_at IS NOT NULL
                             FROM write_invoke_idempotency""").fetchall() == [("completed", True)]
