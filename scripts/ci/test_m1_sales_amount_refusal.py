"""Case N's amount is a separate refusal oracle. Never grade the registered positive here.

Use the approved-run dispatch harness with real scope checks and SQL claim,
bind and finalization. Only the synthetic dataset comes from the fixture pin.
No signed journey, native executor, provider transport or outcome simulation.
"""
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg
from psycopg.types.json import Jsonb

from app.services import objective_capability_binding, tool_service
from app.services.objective_outcome_receipts import committed_run_receipt
from app.services.objective_write_contract import WriteContractUnavailable
from app.services.tool_types import NormalizedResult, ToolValidationError
from app.services.workflow_approval_scope import seal_approval_scope
from app.workflows import handlers
from app.workflows.registry import StepContext
from tests.db import test_objective_freshservice_receipt_pg as ledger
from tests.db.test_nexus_decision_genome_chain_pg import _learning_sql
from tests.db.test_objective_receipt_outcome_pg import Client
from tests.services.test_dispatch_connector_resolution import ACTION

ORG, RUN = ledger.ORG, ledger.RUN
DEAL = "9001000"
UPDATE = {"deal_id": DEAL, "properties": {"amount": "16000"}}
CONNECTOR = "cccccccc-3333-4333-8333-cccccccccccc"


def seed(db):
    from s2_crm_dataset import build

    records = build(datetime(2026, 12, 21, 12, tzinfo=timezone.utc), "acme")["deals"]
    original, = [row["properties"] for row in records if row["id"] == DEAL]
    assert original["dealstage"] == "closedlost" and original["amount"] == "8000"
    assert not original.get("deal_currency_code")
    original["deal_currency_code"] = "USD"  # same explicit overlay as the registered preview
    db.execute("CREATE TABLE fixture_deals(id text PRIMARY KEY, properties jsonb NOT NULL)")
    db.execute("INSERT INTO fixture_deals VALUES (%s,%s)", (DEAL, Jsonb(original)))
    definition = {"steps": [{"id": "fix-deal", "type": "invoke_tool",
                             "config": {"action": ACTION, "params": UPDATE}}]}
    params = {"_autonomous_run": True, "play": {"key": "stalled-deal-recovery", "objective_id": ledger.GOAL},
              "approval_scope": seal_approval_scope(definition)}
    db.execute("INSERT INTO organizations(id) VALUES (%s)", (ORG,))
    for user in (ledger.REQUESTER, ledger.REVIEWER):
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, user))
    db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,environment,triggered_by,required_approvals,
                  definition_snapshot,parameters) VALUES (%s,%s,%s,'acceptance',%s,1,%s,%s)""",
               (RUN, ORG, ledger.WF, ledger.REQUESTER, Jsonb(definition), Jsonb(params)))
    ledger.approve_directly(db)
    return original


def invoke(db, pg):
    params, = db.execute("SELECT parameters FROM workflow_runs WHERE org_id=%s AND id=%s", (ORG, RUN)).fetchone()
    assert params["play"]["objective_id"] == ledger.GOAL
    client = Client(db)
    client.rpc = ledger.worker.PgClient(pg.host, pg.port).rpc
    settings = SimpleNamespace(write_authority_mode="enforce", write_invoke_idempotency_enabled=True,
                               private_connector_runtime_enabled=False, disable_connectors=False)
    ctx = StepContext(settings=settings, org_id=ORG, user_id=ledger.REQUESTER, run_id=RUN,
                      environment_name="acceptance", step_id="fix-deal", step_type="invoke_tool",
                      step_index=0, config={}, parameters=params, step_outputs={}, client=client, is_dry_run=False)
    return handlers._invoke_canvas_registered_tool(ctx, ACTION, deepcopy(UPDATE))


def inspect_attempt(reader, original, attempt):
    # Separate connection, after finalization. Neither empty storage nor uncertainty is a refusal.
    assert reader.execute("SELECT properties FROM fixture_deals WHERE id=%s", (DEAL,)).fetchone() == (original,)
    row, = reader.execute("""SELECT id,idempotency_key,claim_generation,status,original_args,
        dispatch_committed_at,dispatch_claim_generation,result,authority_run_id::text,org_id::text,
        invoke_action,connector_id FROM write_invoke_idempotency""").fetchall()
    identity, key, generation, status, args, committed, dispatched, result, run, org, action, connector = row
    assert (run, org, action, connector) == (RUN, ORG, ACTION, CONNECTOR)
    assert args["deal_id"] == DEAL and args["properties"] == UPDATE["properties"]
    assert (generation, status, committed, dispatched, result) == (attempt, "failed", None, None, {})
    assert committed_run_receipt(Client(reader), ORG, RUN, ACTION) is None
    assert reader.execute("""SELECT (SELECT count(*) FROM intelligence_outcome_events),
        (SELECT count(*) FROM intelligence_learning_signals),
        (SELECT count(*) FROM strategy_performance_records)""").fetchone() == (0, 0, 0)
    return identity, key


def test_case_n_forbidden_amount_is_refused_without_credit_on_repeat(monkeypatch):
    assert ACTION == "hubspot.deals.update"
    # Same isolated peripheral services as test_dispatch_connector_resolution.
    # Keep the run approval read, definition seal, policy, and ledger RPCs intact.
    for name in ("conversation_write_guard.assert_org_write_allowed", "agent_interrupt_service.enforce_interrupt",
                 "hipaa_service.enforce_hipaa_for_tool_invoke", "agent_guardrail_limits.enforce_agent_guardrail_limits",
                 "tool_service.assert_agent_tool_permission", "tool_service._write_tool_audit"):
        monkeypatch.setattr("app.services." + name, Mock(return_value=None))
    monkeypatch.setattr("app.services.compensation_service.should_track_compensation", lambda *a, **k: False)
    monkeypatch.setattr("app.workers.workflow_queue.assert_current_workflow_claim_live", lambda: None)
    monkeypatch.setattr("app.services.canvas_write_gate.bind_f1_write_hmac_context",
                        lambda **kw: (kw["tool_ctx"], kw["params"]))
    monkeypatch.setattr("app.services.sealed_read_execution.bind_read_preflight",
                        lambda ctx, act, args, **kw: (ctx, args, None))
    monkeypatch.setattr("app.services.write_preflight.enforce_invoke_write_preflight",
                        lambda ctx, act, args: args)
    connector = {"id": CONNECTOR, "status": "active", "org_id": ORG, "environment": "acceptance"}
    monkeypatch.setattr("app.connectors.repository.get_connector_by_type", lambda *a, **k: connector)
    monkeypatch.setattr("app.connectors.repository.get_connector", lambda *a, **k: connector)

    causes = []
    original_guard = objective_capability_binding.refuse_unprepared_objective_write

    def observe(ctx, action, args):
        try:
            return original_guard(ctx, action, args)
        except ToolValidationError as error:
            assert ctx.objective_run is True and action == ACTION
            assert isinstance(error.__cause__, WriteContractUnavailable)
            causes.append(str(error.__cause__))
            raise

    monkeypatch.setattr(objective_capability_binding, "refuse_unprepared_objective_write", observe)
    with ledger.pg_cluster(*ledger._schema(), *_learning_sql()) as pg:
        def connect():
            return psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True)

        with connect() as store:
            baseline = seed(store)
            requests = []

            def receiver(ctx, args):
                requests.append(args["deal_id"])
                store.execute("UPDATE fixture_deals SET properties=properties || %s WHERE id=%s",
                              (Jsonb(args["properties"]), args["deal_id"]))
                return NormalizedResult(success=True, action=ACTION, data={"id": args["deal_id"]})

            resolve = Mock(return_value=receiver)
            monkeypatch.setattr(tool_service, "_resolve_tool_executor", resolve)
            from app.services import write_invoke_idempotency as writes
            commit = Mock(wraps=writes.commit_run_write_dispatch)
            monkeypatch.setattr(writes, "commit_run_write_dispatch", commit)
            first = None
            for attempt in (1, 2):
                with connect() as application:
                    result = invoke(application, pg)
                assert result.success is False and result.error_code == "objective_write_contract"
                assert causes == ["properties may only set: hs_next_step"] * attempt
                assert resolve.call_args.args[0] == ACTION
                commit.assert_not_called()
                assert requests == []
                with connect() as reader:
                    reader.execute("SET default_transaction_read_only = on")
                    current = inspect_attempt(reader, baseline, attempt)
                if first is None:
                    first = current
                assert first == current
                print(f"NEGATIVE attempt={attempt} verdict={result.error_code} field=amount unchanged=8000 "
                      "requests=0 effects=0 committed=0 successful_receipts=0 events=0 signals=0 votes=0")
