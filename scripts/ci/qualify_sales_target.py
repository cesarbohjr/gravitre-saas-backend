"""Provider-free Gate 3. Use the ordinary installed Play and the real in-run target gate."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import asyncio
import json
import secrets
import signal
import socket
import subprocess
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from pathlib import Path

import uvicorn
from starlette.responses import HTMLResponse, JSONResponse, Response
from app.connectors.dispatch import connector_capacity
from app.services.objective_outcome_receipts import _required_decisions
import multiprocessing
import os
from unittest.mock import Mock

import pytest
from types import SimpleNamespace

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from app.services.objective_in_run_confirmation import KEY as TARGET
from app.services.write_authority import current_write_authority
from tests.db import test_continuing_objective_save_pg as consent
from tests.db import test_objective_in_run_target_pg as settlement_fixture
from tests.db.test_nexus_signed_goal_decision_proof_pg import _ReadClient
from app.services import objective_capability_composer as composer
from app.services import outcome_attribution_service as attribution
from app.services import strategy_performance_ledger as ranking
from app.outcome_packs.registry import get_recipe
from app.plays.outcomes import list_play_business_results
from app.services.objective_outcome_receipts import credit_objective_results
from app.services.objective_performance_intelligence import qualified_objective_decisions
from observe import (later_update_clocks, observe_update_learning, plan_state, read_update_learning,
                     verify_dated_learning, verify_dated_update)
from scheduler_tick import run_product_tick
from qualify_sales_next_step_restart import (
    ACCOUNT, ACTION, CHANGE, CID, DEAL, ENV, OPEN, ORG, PLAY, ReviewProbe, application,
    durable_outputs, durable_snapshot, fx, hubspot, install, journal_storage,
    ordinary_setup, plan_decision_id, signed, snapshot, transport,
)
from qualify_sales_next_step_restart import worker as recovery_worker, interrupted_receipt, baseline_row
from safety import _attempt, REFUSED_SCOPE, _rows_for

pytestmark = fx.requires_pg
STATEMENT = "Increase sales next month"
BASE = "/api/goals/objectives"


class TargetClient(fx.InstalledClient):
    """Implement the two missing PostgREST operations on the ordinary SQL transport."""

    def table(self, name):
        query = super().table(name)
        if name == "play_runs":
            def contains(column, value):
                assert column == "metadata"
                query.scan_filters.append((sql.SQL("metadata @> %s::jsonb"), Jsonb(value)))
                return query
            query.contains = contains
        return query

    def rpc(self, name, args):
        if name == "consume_connector_token" and getattr(self, "meter_reads", False):
            def consume():
                assert str(args["p_org_id"]) == ORG and str(args["p_connector_id"]) == CID
                keys = ("org_id", "step_type", "connector_type", "connector_id", "capacity", "refill_per_sec")
                # psycopg binds Python floats as float8. Resolve the actual
                # numeric overload, as PostgREST does with the JSON request.
                try:
                    allowed, = self.db.execute(
                        "SELECT public.consume_connector_token(%s::uuid,%s,%s,%s::uuid,%s::numeric,%s::numeric)",
                        tuple(args["p_" + k] for k in keys)).fetchone()
                except psycopg.Error as exc:
                    self.admissions.append(exc.sqlstate)
                    raise
                self.admissions.append(allowed)
                return SimpleNamespace(data=allowed)
            return SimpleNamespace(execute=consume)
        if name != "save_continuing_objective":
            return super().rpc(name, args)

        def save():
            with self.db.transaction():
                self.db.execute("SET LOCAL ROLE service_role")
                values = [Jsonb(v) if k in {"p_contract", "p_steps", "p_approval_gates", "p_impact"} else v
                          for k, v in args.items()]
                bindings = sql.SQL(",").join(sql.SQL("{} => %s").format(sql.Identifier(k)) for k in args)
                query = sql.SQL("SELECT to_jsonb(r) FROM public.save_continuing_objective({}) r").format(bindings)
                return SimpleNamespace(data=[r[0] for r in self.db.execute(query, values)])
        return SimpleNamespace(execute=save)


def schema():
    # Start an empty cluster with the existing settlement fixture and its
    # unchanged role setup. Keep unrelated empty stubs out of the installed
    # Play schema. Only the original settlement relations back the RPC.
    yield settlement_fixture.DDL
    for stub in ("run_approvals", "write_invoke_idempotency", "approvals", "conversations",
                 "domain_event_outbox", "workflows", "workflow_defs", "runs", "run_steps"):
        yield f"ALTER TABLE {stub} RENAME TO unused_settlement_{stub};"

    # Add the installed journey's columns to the settlement fixture before intake.
    yield """
        ALTER TABLE organization_members ADD COLUMN role text;
        ALTER TABLE goals ADD COLUMN objective text NOT NULL, ADD COLUMN department text,
            ADD COLUMN connected_systems text[], ALTER COLUMN org_id SET NOT NULL,
            ALTER COLUMN success_metrics SET NOT NULL;
        ALTER TABLE goal_plans ADD FOREIGN KEY(goal_id) REFERENCES goals(id),
            ALTER COLUMN approval_gates SET NOT NULL;
        ALTER TABLE play_runs ADD COLUMN installation_id uuid, ADD COLUMN play_version text,
            ADD COLUMN operating_mode text, ADD COLUMN trigger_type text, ADD COLUMN started_at timestamptz;
        ALTER TABLE workflow_runs ALTER COLUMN id SET DEFAULT gen_random_uuid(),
            ADD COLUMN required_approvals int, ADD COLUMN approver_roles jsonb,
            ADD COLUMN definition_snapshot jsonb, ADD COLUMN workflow_version_id uuid,
            ADD FOREIGN KEY(environment_id) REFERENCES environments(id) ON DELETE SET NULL;
        ALTER TABLE workflow_steps ALTER COLUMN id SET DEFAULT gen_random_uuid();
        ALTER TABLE intelligence_outcome_events ALTER COLUMN id SET DEFAULT gen_random_uuid(),
            ALTER COLUMN org_id SET NOT NULL, ALTER COLUMN outcome_event SET NOT NULL,
            ALTER COLUMN metadata SET DEFAULT '{}'::jsonb, ADD COLUMN entity_type text,
            ADD COLUMN entity_id text, ADD COLUMN recommendation_id text, ADD COLUMN prediction_id text,
            ADD COLUMN workflow_id text, ADD COLUMN agent_id uuid, ADD COLUMN connector_id uuid,
            ADD COLUMN department text, ADD COLUMN task_type text, ADD COLUMN model_name text,
            ADD COLUMN confidence_score double precision, ADD COLUMN before_value double precision,
            ADD COLUMN after_value double precision, ADD COLUMN measurement_status text DEFAULT 'recorded',
            ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
    """
    for item in fx.s1._schema()[1:]:
        yield item.replace("CREATE TABLE organization_members(", "CREATE TABLE IF NOT EXISTS organization_members(")
    yield fx.SCHEMA_ADDITIONS
    yield fx.SCHEMA
    for migration in ("20261116160849_atomic_workflow_run_parameters.sql",
                      "20261116161807_atomic_outcome_and_monotonic_receipts.sql",
                      "20261206202000_bind_workflow_run_environment_at_insert.sql",
                      "20261012024141_domain_event_outbox.sql", "20261013020000_domain_event_claim_handled_types.sql",
                      "20261207050000_objective_play_key_replay_fence.sql"):
        yield (fx.MIGRATIONS / migration).read_text()
    yield consent.MIGRATION.read_text()
    for item in fx.projection_schema():
        if item.startswith("CREATE TABLE public.audit_events ("):
            yield """ALTER TABLE audit_events ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
                ALTER COLUMN org_id SET NOT NULL, ALTER COLUMN action SET NOT NULL,
                ALTER COLUMN actor_id SET NOT NULL, ALTER COLUMN resource_type SET NOT NULL,
                ALTER COLUMN resource_id SET NOT NULL,
                ADD FOREIGN KEY(org_id) REFERENCES organizations(id) ON DELETE CASCADE,
                ADD FOREIGN KEY(actor_id) REFERENCES auth.users(id) ON DELETE CASCADE;"""
        else:
            yield item
    yield from ReviewProbe.schema()
    yield (fx.MIGRATIONS / "20250220000002_phase6_connector_rate_limits.sql").read_text()
    for migration in ("20261216030000_objective_revision_successor_fence.sql",
                      "20261216170000_settle_objective_in_run_target.sql"):
        yield (fx.MIGRATIONS / migration).read_text()
    yield """CREATE TABLE IF NOT EXISTS org_metric_definitions(org_id uuid, metric_key text);
             ALTER TABLE organization_members ADD COLUMN created_at timestamptz DEFAULT now();"""


@contextmanager
def workspace(patch):
    with fx.pg_cluster(*schema()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        pg.meter, pg.review_probe = None, ReviewProbe(False)
        client = TargetClient(db, pg)
        # Verify overload resolution independently before the first signed request.
        assert db.execute("""SELECT pg_typeof(%s)::text,
            (SELECT castcontext FROM pg_cast WHERE castsource='float8'::regtype AND casttarget='numeric'::regtype),
            to_regprocedure('public.consume_connector_token(uuid,text,text,uuid,numeric,numeric)') IS NOT NULL""",
            (connector_capacity("hubspot")[0],)).fetchone() == ("double precision", "a", True)
        db.execute("INSERT INTO organizations VALUES (%s,NULL)", (ORG,))
        db.execute("INSERT INTO environments(id,org_id,name,is_active) VALUES (%s,%s,%s,true)", (fx.ENV_ID, ORG, ENV))
        for user in (fx.REQUESTER, fx.REVIEWER):
            db.execute("INSERT INTO auth.users(id) VALUES (%s)", (user,))
            db.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'admin')", (ORG, user))
        db.execute("INSERT INTO connectors(id,org_id,environment,vendor,type,status,config) "
                   "VALUES (%s,%s,%s,'hubspot','hubspot','active',%s)",
                   (CID, ORG, ENV, Jsonb({"hub_id": ACCOUNT, "auth_provider": "oauth"})))
        db.execute("INSERT INTO organizations VALUES (%s,NULL)", (fx.OTHER_ORG,))
        db.execute("INSERT INTO connectors(id,org_id,environment,vendor,type,status,config) "
                   "VALUES (%s,%s,%s,'hubspot','hubspot','active',%s)",
                   (fx.OTHER_CONNECTOR, fx.OTHER_ORG, ENV, Jsonb({"hub_id": "23502", "auth_type": "oauth",
                                                             "oauth_provider": "hubspot", "oauth_environment": ENV})))
        db.execute("SET request.jwt.claim.role='service_role'")
        settings = fx.Settings(app_env="test", supabase_url="http://127.0.0.1:1", supabase_anon_key="fixture",
                               supabase_service_role_key="fixture", supabase_jwt_secret="disposable-local-signing-fixture-only",
                               connector_secrets_encryption_key="a"*64, hubspot_client_id="fixture",
                               hubspot_client_secret="fixture", disable_execute=False, disable_connectors=False,
                               objective_verified_reuse_qualification_enabled=True,
                               objective_verified_reuse_qualification_org_id=ORG,
                               objective_verified_reuse_qualification_environment_id=fx.ENV_ID,
                               objective_initial_continuation_enabled=True,
                               objective_source_research_qualification_enabled=True,
                               objective_source_research_org_id=ORG, objective_source_research_environment_id=fx.ENV_ID)
        with application(patch, client, settings) as http:
            transport(patch, db)
            journal_storage(patch, db)
            durable_outputs(patch, client)
            yield db, pg, client, settings, http, ordinary_setup(db, settings)


def sales_source(patch):
    # One prior and one recent win in distinct trailing month-sized windows.
    # Keep the current open opportunity as the only possible edit.
    original = hubspot._request
    history, calls = {}, []
    for rid, days, amount in (("9001011", 42, "12000"), ("9001012", 8, "7000")):
        closed = datetime.now(UTC) - timedelta(days=days)
        created = (closed - timedelta(days=7)).isoformat()
        history[rid] = {"id": rid, "createdAt": created, "updatedAt": closed.isoformat(), "properties": {
            "dealname": "Historical fixture", "dealstage": "closedwon", "pipeline": "default",
            "createdate": created, "closedate": closed.isoformat(), "amount": amount,
            "hs_is_closed": "true", "hs_is_closed_won": "true", "deal_currency_code": "USD"}}

    def request(method, path, *args, **kw):
        calls.append((method, path))
        for rid, row in history.items():
            if path == f"/crm/v3/objects/deals/{rid}":
                assert method == "GET"
                # The catalog action reads the record, then obtains normalized
                # deal evidence by a second GET with association metadata.
                query = kw["params"]
                if query.get("associations") == "contacts":
                    assert "hs_is_closed_won" in query["properties"].split(",")
                    calls[-1] = ("evidence", path)
                return deepcopy(row)
        data = original(method, path, *args, **kw)
        if method == "POST" and path == "/crm/v3/objects/deals/search" and not kw["json_body"].get("filterGroups"):
            return {"results": data["results"] + deepcopy(list(history.values())), "total": 3}
        return data

    patch.setattr(hubspot, "_request", request)
    return calls, history


def pristine(db):
    assert db.execute("SELECT account,id,stage,writes,next_step FROM fixture_deal").fetchall() == [
        (ACCOUNT, DEAL, OPEN, 0, None)]
    assert db.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (0,)


def safety_checks(invoke, ctx, db, calls):
    start = len(calls)
    other = {"connector_id": fx.OTHER_CONNECTOR, "deal_id": "80202"}
    read = "hubspot.deals.get"
    pipeline = "hubspot.pipelines.list"
    probes = [
        ("hubspot.deals.create", {"connector_id": CID, "properties": {"dealname": "Synthetic refusal"}},
         REFUSED_SCOPE, "approval_scope"),
        (read, other, {"connector_not_connected"}, "connector_account"),
        (ACTION, {**other, "properties": CHANGE}, {"connector_not_connected"}, "connector_account"),
    ]

    def audits():
        return [dict(action=a, metadata=m) for a, m in db.execute("""
            SELECT action,metadata FROM audit_events WHERE org_id=%s AND resource_id=%s
            AND metadata->>'step_id'=%s""", (ORG, str(ctx.run_id), str(ctx.step_id)))]

    for action, arguments, allowed_codes, stage in probes:
        ok, code = _attempt(invoke, ctx, action, arguments)
        assert not ok and code in allowed_codes, (action, code)
        failures = _rows_for(audits(), action, "tool.invoke.failed")
        match, = [m for m in failures if m.get("refusal_stage") == stage]
        assert match["error_code"] == code and match["provider_invoked"] is False
        assert len(calls) == start
        pristine(db)

    # Two read-only requests on the existing deal account. Use the real
    # DB bucket and normal retry policy. No fabricated throttling response.
    capacity, refill = connector_capacity("hubspot")
    assert capacity == 1 and refill > 0
    barrier = threading.Barrier(2)
    pair = [(pipeline, {"connector_id": CID}), (read, {"connector_id": CID, "deal_id": DEAL})]
    before = audits()
    ctx.client.meter_reads, ctx.client.admissions = True, []

    def concurrent(action, args):
        barrier.wait(timeout=15)
        return _attempt(invoke, ctx, action, args)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(copy_context().run, concurrent, *item) for item in pair]
        results = [f.result(timeout=45) for f in futures]
    for i, result in enumerate(results):
        if result == (False, "rate_limited"):
            time.sleep(1.1 / refill)
            results[i] = _attempt(invoke, ctx, *pair[i])
    assert all(ok for ok, _ in results), (results, ctx.client.admissions)
    fresh = [row for row in audits() if row not in before]
    for action, _ in pair:
        assert len(_rows_for(fresh, action, "tool.invoke.completed")) == 1
    deferred = sum(m.get("error_code") == "rate_limited" and m.get("refusal_stage") == "connector_admission"
                   and m.get("provider_invoked") is False for action, _ in pair
                   for m in _rows_for(fresh, action, "tool.invoke.deferred"))
    assert deferred > 0 and False in ctx.client.admissions and ctx.client.admissions.count(True) == 2
    assert sorted(calls[start:]) == sorted([("GET", "/crm/v3/pipelines/deals"), ("GET", f"/crm/v3/objects/deals/{DEAL}")])
    pristine(db)
    time.sleep(1.1 / refill)
    return deferred


def check_seal(patch, db, run, calls, channel):
    # As in the registered safety control, use the actual invoke context after approval.
    original, blocked = fx.handlers.invoke_tool, []

    def probe(ctx, action, params=None):
        if action in ("capability.crm.deal.update", ACTION) and str(ctx.run_id) == run:
            authority = current_write_authority()
            assert (authority.kind, str(authority.ref)) == ("run", run)
            assert not blocked and params["properties"] == CHANGE
            before = list(calls)
            altered = {**params, "_capability_resolved_from": "crm.deal.update",
                       "_capability_resolved_vendor": "hubspot",
                       "properties": {"hs_next_step": "Different follow-up"}}
            ok, code = _attempt(original, ctx, ACTION, altered)
            assert not ok and code in {"approval_scope_args_mismatch", "approval_scope_args_unsealed"}
            assert calls == before
            pristine(db)
            assert db.execute("""SELECT metadata->>'error_code' FROM audit_events
                WHERE org_id=%s AND action='tool.invoke.failed' AND resource_id=%s
                AND metadata->>'action'=%s AND metadata->>'step_id'=%s
                AND metadata->>'refusal_stage'='approval_scope' AND metadata->'provider_invoked'='false'::jsonb""",
                (ORG, run, ACTION, ctx.step_id)).fetchall() == [(code,)]
            blocked.append(code)
            try:
                deferred = safety_checks(original, ctx, db, calls)
            except AssertionError as exc:
                # Restrict diagnostics to the two action result codes and
                # database admissions. Never emit a response or arguments.
                data = exc.args[0] if exc.args else None
                if isinstance(data, tuple) and len(data) == 2 and isinstance(data[0], list) and data[1] is getattr(ctx.client, "admissions", None):
                    codes = ("rate_limited", "tool_error", "connector_not_connected", "permission_denied",
                             "validation_error", "tool_validation_error", "auth_expired", "unknown_error")
                    channel.send(("burst_error", [("ok" if ok else code if code in codes else "unknown")
                                                  for ok, code in data[0]], data[1]))
                raise
            channel.send(("safety", code, deferred))
        return original(ctx, action, params)

    def checked(*args, **kwargs):
        try:
            return probe(*args, **kwargs)
        except Exception as exc:
            channel.send(("probe_error", type(exc).__name__, traceback.extract_tb(exc.__traceback__)[-1].lineno))
            raise

    patch.setattr(fx.handlers, "invoke_tool", checked)


def target_worker(channel, pg, settings, run, recovering, valid):
    if recovering:
        return recovery_worker(channel, pg, settings, run, True)
    calls, lock = [], threading.Lock()

    def request(method, path, access_token, **kw):
        assert access_token == "synthetic-only"
        with lock:
            calls.append((method, path))
            channel.send((method, path, kw))
            return channel.recv()

    with psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        db.execute("SET request.jwt.claim.role='service_role'")
        client = TargetClient(db, pg)
        with pytest.MonkeyPatch.context() as patch, application(patch, client, settings) as http:
            durable_outputs(patch, client)
            patch.setattr(hubspot, "_request", request)
            check_seal(patch, db, run, calls, channel)
            reply = http.post(f"/api/workflows/runs/{run}/resume", headers=signed(fx.SECOND, settings), json=valid)
            channel.send(("early_return", reply.status_code, reply.json().get("status")))


def interrupt_and_recover(pg, db, settings, run, calls, valid, record_property):
    checked = False
    ctx = multiprocessing.get_context("fork")
    for recovering in (False, True):
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=target_worker, args=(child, pg, settings, run, recovering, valid))
        proc.start()
        child.close()
        try:
            for _ in range(48):
                assert parent.poll(60), "worker timed out"
                method, path, kw = parent.recv()
                assert method not in {"early_return", "probe_error", "burst_error"}, (method, path, kw)
                if method == "safety":
                    assert not recovering and not checked and kw > 0
                    checked = True
                    record_property("altered", path + " before transport and receipt")
                    record_property("safety", f"different action and foreign read/write refused, burst 2/2 deferred={kw}")
                    continue
                if method == "sweep":
                    record_property("checkpoint", f"scheduler_scans={path} settlement={kw}")
                    assert recovering and path == [0, 1, 0] and kw == [("continued", "inline")]
                    continue
                if method == "done":
                    assert recovering and path == proc.pid and path != killed
                    break
                if not recovering and path != f"/crm/v3/objects/deals/{DEAL}":
                    assert method == "GET" or (method, path) == ("POST", "/crm/v3/objects/deals/search")
                    parent.send(hubspot._request(method, path, "synthetic-only", **kw))
                    continue
                assert path == f"/crm/v3/objects/deals/{DEAL}"
                if not recovering and method == "GET":
                    # Ordinary deal updates capture the open record before writing.
                    baseline = hubspot._request(method, path, "synthetic-only", **kw)
                    assert baseline["id"] == DEAL and baseline["properties"]["dealstage"] == OPEN
                    assert "hs_next_step" not in baseline["properties"]
                    parent.send(baseline)
                    continue
                assert method == ("GET" if recovering else "PATCH")
                assert checked
                response = hubspot._request(method, path, "synthetic-only", **kw)
                if not recovering:
                    # Commit observed externally, while the signed worker still awaits its response.
                    baseline_count = calls.count(("GET", path))
                    assert baseline_count > 0
                    original = interrupted_receipt(db.info.dsn, run)
                    assert proc.is_alive()
                    killed = proc.pid
                    proc.kill()
                    proc.join(10)
                    assert proc.exitcode == -signal.SIGKILL
                    assert interrupted_receipt(db.info.dsn, run) == original
                    record_property("checkpoint", f"SIGKILL before acknowledgement, baseline_reads={baseline_count}, in_progress receipt={original[0]}")
                    # Advance only the abandoned claim's lease. No edits to run, step, journal or result.
                    assert db.execute("""UPDATE write_invoke_idempotency SET lease_expires_at=now()-interval '1 minute'
                        WHERE id=%s AND status='in_progress' AND lease_expires_at>now()""", (original[0],)).rowcount == 1
                    break
                assert kw["params"]["properties"] == "hs_next_step"
                parent.send({"id": response["id"], "properties": {"hs_next_step": response["properties"]["hs_next_step"]}})
            else:
                pytest.fail("unexpected repeated transport")
            proc.join(10)
            if recovering:
                assert proc.exitcode == 0
        finally:
            if proc.is_alive():
                proc.kill()
                proc.join(10)
            parent.close()
    (rid, gen, committed, state, settlement, match), = db.execute("""
        SELECT id::text,claim_generation,dispatch_committed_at,status,result->>'settlement',
               result#>>'{data,reconciliation,matched}' FROM write_invoke_idempotency
    """).fetchall()
    assert (rid, gen, committed) == original[:3]
    assert baseline_row(db, run) == original[3]
    assert (state, settlement, match) == ("completed", "reconciliation", "true")
    assert db.execute("""SELECT status,output_snapshot->>'recovered_by' FROM workflow_steps
        WHERE run_id=%s AND output_snapshot->>'reconciled'='true'""", (run,)).fetchall() == [
            ("completed", "stale_run_recovery")]


def replay(host, port, settings, actors, url, body, play, run, done):
    # Auto-continuation used an implicit revision slot. Inspect it without
    # supplying a different explicit idempotency key after process restart.
    org, requester, approver = actors
    pg = SimpleNamespace(host=host, port=port, meter=None, review_probe=ReviewProbe(False))
    with psycopg.connect(host=host, port=port, user="postgres", dbname="postgres", autocommit=True) as db:
        db.execute("SET request.jwt.claim.role='service_role'")
        client = TargetClient(db, pg)
        with pytest.MonkeyPatch.context() as patch:
            unexpected = Mock(side_effect=AssertionError("unexpected transport during replay"))
            patch.setattr(hubspot, "_request", unexpected)
            with application(patch, client, settings) as http:
                durable_outputs(patch, client)
                member = {**signed(requester, settings), "x-org-id": org}
                repeated = http.post(url + "/execute", headers=member, json=body)
                assert repeated.status_code == 200 and repeated.json()["started"] == []
                step, = [s for s in repeated.json()["steps"] if s["playKey"] == PLAY]
                assert step["state"] == "existing_execution" and step["playRunId"] == play
                retry = http.post(f"/api/workflows/runs/{run}/resume", json={"decision": "approved"},
                                  headers={**signed(approver, settings), "x-org-id": org})
                assert retry.status_code == 400
                unexpected.assert_not_called()
    done.send(os.getpid())
    done.close()


def test_targetless_sales_approval(monkeypatch, record_property):
    with workspace(monkeypatch) as (db, pg, client, settings, http, approver):
        dsn = db.info.dsn
        member, reviewer = signed(fx.REQUESTER, settings), signed(fx.REVIEWER, settings)
        workflow = install(db, client, http, member, PLAY, None)
        calls, history = sales_source(monkeypatch)
        request = {"statement": STATEMENT, "continuation": "unattended"}
        assert http.post(BASE, json=request).status_code == 401
        assert http.post(BASE, json=request, headers={**member, "x-org-id": fx.OTHER_ORG}).status_code == 403
        created = http.post(BASE, json=request, headers=member)
        assert created.status_code == 200, created.json().get("detail")
        goal, rev = (created.json()[k] for k in ("objectiveId", "revisionId"))
        assert created.json()["continuation"]["definitionConfirmedBy"] == "auto"
        url = f"{BASE}/{goal}"
        (metrics,), = db.execute("SELECT success_metrics FROM goals WHERE org_id=%s AND id=%s", (ORG, goal)).fetchall()
        contract = metrics["contract"]
        assert (contract["metricKey"], contract["verificationRecipe"], contract["sourceSystem"],
                contract["environmentId"]) == ("won_revenue", "crm-deal-progress", "hubspot", fx.ENV_ID)
        target = contract["target"]
        assert target.get("value") is None and target.get("requested") is None and not target.get("relative")
        assert target["window"]["timezone"] == "UTC" and target["period"] == "month"
        assert metrics["continuation"]["actorId"] == fx.REQUESTER
        progress = http.get(url + "/progress", headers=member)
        assert progress.status_code == 200
        shown, = [s for s in progress.json()["plan"] if s["playKey"] == PLAY]
        assert shown["movesPrimary"] and shown["measurementEligibility"] == "receipt_required"
        decision = plan_decision_id(org_id=ORG, objective_id=goal, revision_id=rev, step_key=PLAY)
        body = {"revisionId": rev, "decisionId": decision}
        assert len(progress.json()["plan"]) >= 2
        (continuation,), = db.execute("""SELECT metadata FROM audit_events WHERE org_id=%s
            AND resource_id=%s AND action='objective.continuation'""", (ORG, goal)).fetchall()
        assert continuation["revisionId"] == rev and continuation["started"] == [PLAY], continuation
        (play,), = db.execute("SELECT id::text FROM play_runs WHERE org_id=%s", (ORG,)).fetchall()
        (run, status), = db.execute("SELECT id::text,status FROM workflow_runs").fetchall()
        assert status == "pending_approval"
        path = f"/api/workflows/runs/{run}"
        assert http.post(path + "/approve", headers=member, json={}).status_code == 403
        assert calls == []
        pristine(db)
        record_property("intake", f"goal={goal} revision={rev} decision={decision} play={play} run={run}")
        first = http.post(path + "/approve", headers=reviewer, json={})
        assert first.status_code == 200 and first.json()["status"] == "awaiting_approval"
        research = first.json().get("objectiveResearch") or {}
        packet = research.get("targetResearch") or {}
        assert packet.get("status") == "proposal", (packet.get("reason"), len(calls))
        assert (research["objectiveId"], research["revisionId"], research["environmentId"]) == (goal, rev, fx.ENV_ID)
        assert db.execute("""SELECT actor_id::text,metadata FROM audit_events WHERE org_id=%s
            AND resource_id=%s AND action='objective.approved_research'""", (ORG, run)).fetchall() == [
                (fx.REVIEWER, research)]
        assert packet["executionAuthorized"] is False
        assert Decimal(packet["baseline"]["value"]) == 7000
        assert Decimal(packet["referencePeriod"]["value"]) == Decimal(packet["target"]["value"]) == 12000
        assert packet["target"]["start"] == target["window"]["start"]
        assert packet["currency"] == "USD" and len(packet["evidenceFingerprint"]) == 64
        assert all([kind for kind, p in calls if p == f"/crm/v3/objects/deals/{rid}"] ==
                   ["GET", "evidence"] for rid in history)

        def presented():
            response = http.get(path, headers=approver)
            assert response.status_code == 200
            row = response.json()["run"]
            assert row["status"] == "awaiting_approval"
            return row["parameters"]["_graph_execution"]["approval_context"]

        gate = presented()
        offer = gate[TARGET]
        assert offer == dict(status="proposal", gateId=offer["gateId"], objectiveId=goal, revisionId=rev,
                             environmentId=fx.ENV_ID, evidenceFingerprint=packet["evidenceFingerprint"],
                             target=packet["target"], currency="USD")
        proposed, = gate["proposed_writes"]
        assert proposed["invoke_action"] == ACTION and CHANGE == {"hs_next_step": "Schedule a follow-up"}
        assert proposed["arguments"] == {"connector_id": CID, "deal_id": DEAL, "properties": CHANGE}
        record_property("proposal", f"USD 12000 vs 7000, gate={offer['gateId']} fingerprint={offer['evidenceFingerprint']}")
        selection = {k: offer[k] for k in ("gateId", "evidenceFingerprint")}
        approve = {"decision": "approved"}
        valid = {**approve, "targetConfirmation": selection}
        assert http.post(path + "/resume", headers=member, json=valid).status_code == 403
        before = list(calls)
        for choice in (None, {**selection, "evidenceFingerprint": "0"*64}, {**selection, "gateId": "other"}):
            reply = http.post(path + "/resume", headers=approver,
                              json=approve if choice is None else {**approve, "targetConfirmation": choice})
            assert reply.status_code == 400 and reply.json()["detail"] == "Explicit research target confirmation required"
            assert presented() == gate and calls == before
            pristine(db)
            assert not db.execute("SELECT id FROM audit_events WHERE action='objective.in_run_target_confirmed'").fetchall()
        record_property("refusals", "missing, wrong fingerprint, wrong gate: HTTP 400, requester 403, pending unchanged")
        interrupt_and_recover(pg, db, settings, run, calls, valid, record_property)
        readback = http.get(path, headers=approver)
        assert readback.status_code == 200 and readback.json()["run"]["status"] == "completed"
        assert [p for m, p in calls if m == "PATCH"] == [f"/crm/v3/objects/deals/{DEAL}"]
        assert calls[calls.index(("PATCH", f"/crm/v3/objects/deals/{DEAL}")) + 1:] == [
            ("GET", f"/crm/v3/objects/deals/{DEAL}")]
        assert all([kind for kind, p in calls if p == f"/crm/v3/objects/deals/{rid}"] ==
                   ["GET", "evidence"] * 2 for rid in history)
        assert not any(m == "PATCH" for m, p in before)
        with psycopg.connect(dsn, autocommit=True) as audit:
            audit.execute("SET default_transaction_read_only=on")
            params, = audit.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run,)).fetchone()
            seal, = params[fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
            assert all(seal[k] == proposed[k] for k in ("invoke_action", "arguments", "fingerprint"))
            (actor, proof), = audit.execute("""SELECT actor_id::text,metadata FROM audit_events
                WHERE org_id=%s AND resource_id=%s AND action='objective.in_run_target_confirmed'""",
                (ORG, run)).fetchall()
            assert actor == fx.SECOND and proof["executionAuthorized"] is False
            assert (proof["objectiveId"], proof["parentRevisionId"], proof["runId"], proof["environmentId"],
                    proof["gateId"], proof["evidenceFingerprint"]) == (
                goal, rev, run, fx.ENV_ID, offer["gateId"], packet["evidenceFingerprint"])
            assert proof["target"]["value"] == 12000 and proof["target"]["currency"] == "USD"
            assert audit.execute("SELECT success_metrics->'contract' FROM goals WHERE id=%s", (goal,)).fetchone() == (contract,)
        args = (dsn, goal, body, play, workflow, run)
        original = snapshot(*args)
        terminal = durable_snapshot(dsn, run, workflow, recovered=True)
        assert http.post(path + "/resume", headers=approver, json=valid).status_code == 400
        assert snapshot(*args) == original
        http.close()
        db.close()
        pg.restart()
        ctx = multiprocessing.get_context("spawn")
        reader, writer = ctx.Pipe(duplex=False)
        child = ctx.Process(target=replay, args=(pg.host, pg.port, settings, (ORG, fx.REQUESTER, fx.SECOND),
                                                url, body, play, run, writer))
        child.start()
        writer.close()
        child.join(90)
        if child.is_alive():
            child.terminate()
            child.join(5)
            raise AssertionError("replay did not complete")
        assert child.exitcode == 0 and reader.poll() and reader.recv() == child.pid != os.getpid()
        reader.close()
        assert snapshot(*args) == original and durable_snapshot(dsn, run, workflow, recovered=True) == terminal
        with psycopg.connect(dsn, autocommit=True) as check:
            assert check.execute("SELECT to_jsonb(l) FROM audit_logs l WHERE action='workflow.run.write_reconciled'").fetchall() == [(terminal[1],)]
            assert check.execute("SELECT count(*) FROM play_runs WHERE org_id=%s", (fx.OTHER_ORG,)).fetchone() == (0,)
            assert check.execute("""SELECT metadata FROM audit_events WHERE action='objective.in_run_target_confirmed'
                                    AND resource_id=%s""", (run,)).fetchall() == [(proof,)]
        record_property("replay", f"one next-step edit and receipt={original[0][0]} event={original[1]}, stable after restart")
        measure_and_replan(dsn, pg, settings, goal, rev, run, original, proof, terminal, record_property)


class MeasurementClient(TargetClient):
    """Reopen the existing fixture for the scheduler. No synthesized RPC responses."""

    def table(self, name):
        if name in {"intelligence_outcome_events", "intelligence_learning_signals", "strategy_performance_records"}:
            return _ReadClient(self.db).table(name)
        query = super().table(name)
        if name == "goal_plans":
            # This schema uses native text[] and uuid[] alongside JSON plan fields.
            def insert(row):
                def execute():
                    statement = sql.SQL("INSERT INTO goal_plans ({}) VALUES ({}) RETURNING to_jsonb(goal_plans.*)")
                    keys = sql.SQL(",").join(map(sql.Identifier, row))
                    values = sql.SQL(",").join(sql.Placeholder() for _ in row)
                    args = [Jsonb(v) if k in {"estimated_impact", "proposed_steps", "approval_gates"} else v
                            for k, v in row.items()]
                    return SimpleNamespace(data=[r[0] for r in self.db.execute(statement.format(keys, values), args)])
                return SimpleNamespace(execute=execute)
            query.insert = insert
        return query

    def rpc(self, name, args):
        if name != "settle_objective_in_run_target":
            return super().rpc(name, args)

        def settle():
            stmt = sql.SQL("SELECT public.settle_objective_in_run_target({})").format(
                sql.SQL(",").join(sql.SQL("{} => %s").format(sql.Identifier(k)) for k in args))
            values = [Jsonb(v) if k == "p_expected_metrics" else v for k, v in args.items()]
            with self.db.transaction():
                self.db.execute("SET LOCAL ROLE service_role")
                assert self.db.execute("SELECT current_user").fetchone() == ("service_role",)
                value, = self.db.execute(stmt, values).fetchone()
            self.settlements.append((deepcopy(args), value))
            return SimpleNamespace(data=value)
        return SimpleNamespace(execute=settle)


def browser_read(app, goal, headers):
    path = f"/api/goals/objectives/{goal}/progress"
    seen = []

    async def loopback(scope, receive, send):
        # Only the view shell and disposable identity endpoint are harness routes.
        # Forward the browser's actual request, without injecting auth or scope.
        req = dict(scope["headers"])
        authenticated = secrets.compare_digest(req.get(b"authorization", b""), headers["Authorization"].encode())
        reply = Response(status_code=403)
        if scope["method"] == "GET":
            if scope["path"] == f"/goals/{goal}":
                reply = HTMLResponse('<!doctype html><div id="root"></div>')
            elif scope["path"] == "/auth/v1/user" and authenticated:
                reply = JSONResponse({"id": fx.REQUESTER, "aud": "authenticated", "role": "authenticated"})
            elif scope["path"] == path:
                seen.append((authenticated, req.get(b"x-org-id"), req.get(b"x-environment")))
                return await app(scope, receive, send)
        await reply(scope, receive, send)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        config = uvicorn.Config(loopback, lifespan="off", access_log=False, log_level="error", ws="none")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            data = {"port": sock.getsockname()[1], "goal": goal, "org": ORG,
                    "token": headers["Authorization"].removeprefix("Bearer ")}
            process = subprocess.run(
                ["node", str(Path(__file__).with_name("m1-sales-read.cjs"))],
                input=json.dumps(data), text=True, capture_output=True, timeout=75, check=False)
            if process.returncode:
                for stage in ("bundle", "launch", "load component", "session and signed progress",
                              "visible revision"):
                    if "Goal browser failed at " + stage in process.stderr:
                        raise AssertionError("Chromium check failed at " + stage)
                raise AssertionError("Browser process did not initialize")
        finally:
            server.should_exit = True
            thread.join(timeout=8)
            assert not thread.is_alive()
    assert seen == [(True, ORG.encode(), b"staging")]
    return json.loads(process.stdout)


def measure_and_replan(dsn, pg, settings, goal, revision, run, original, proof, terminal, record_property):
    """Only advance the isolated scheduler clock and the independent open-deal fixture."""
    saved, event, _ = original
    with psycopg.connect(dsn, autocommit=True) as db, psycopg.connect(dsn, autocommit=True) as audit, \
            pytest.MonkeyPatch.context() as patch:
        audit.execute("SET default_transaction_read_only=on")
        db.execute("SET request.jwt.claim.role='service_role'")
        client, observer = MeasurementClient(db, pg), _ReadClient(audit)
        client.settlements = []
        db.execute("ALTER TABLE fixture_deal ADD COLUMN closed_at timestamptz")
        reads = transport(patch, db, reread=True)
        patch.setattr(attribution, "get_supabase_client", lambda _: client)
        patch.setattr(ranking, "_ledger", None)
        patch.setattr(ranking, "get_settings", lambda: settings)
        patch.setattr(ranking, "get_supabase_client", lambda profile: client if profile is settings else None)

        def plan():
            return plan_state(observer, ORG, goal)

        def revisions():
            return audit.execute("""SELECT id::text,estimated_impact->>'predecessorId',to_jsonb(p)
                FROM goal_plans p WHERE goal_id=%s AND org_id=%s
                ORDER BY (estimated_impact->>'revision')::int""", (goal, ORG)).fetchall()

        def events():
            return [r for r, in audit.execute("""SELECT to_jsonb(e) FROM intelligence_outcome_events e
                WHERE org_id=%s AND workflow_run_id=%s ORDER BY id""", (ORG, run))]

        def verified_rows():
            return [r for r in events() if "verified_from_actioned_outcome_id" in r["metadata"]]

        def evidence():
            balances = credit_objective_results(
                list_play_business_results(client, ORG, limit=5000, max_limit=5000, paginate=True), goal)
            return dict(credit=balances, rows=events(),
                        writes=audit.execute("SELECT account,id,stage,writes,next_step,closed_at FROM fixture_deal").fetchall(),
                        runs=audit.execute("SELECT id::text,status FROM workflow_runs").fetchall(),
                        claims=audit.execute("""SELECT id::text,original_args,claim_generation,dispatch_committed_at
                            FROM write_invoke_idempotency WHERE status='completed'""").fetchall(),
                        signals=audit.execute("""SELECT id::text,polarity,metadata->>'verified_result_id'
                            FROM intelligence_learning_signals ORDER BY id""").fetchall(),
                        votes=audit.execute("""SELECT id::text,outcome_polarity,metadata->>'verified_result_id'
                            FROM strategy_performance_records ORDER BY id""").fetchall())

        def tick(clock):
            step = asyncio.run(run_product_tick(client=client, org_id=ORG, clock=clock, settings=settings))
            assert all(step[k] for k in ("loop_completed", "measurement_completed_once", "replan_completed_once")), (
                clock, step["summary"].get("errors"), step["summary"].get("learning_pending"))
            assert step["summary"]["verified"] == 0 and step["replan"]["scanned"] == 1
            return step

        prior = plan()
        assert prior["id"] == revision and not prior["candidates"] and prior["environment"] == fx.ENV_ID
        initial, = revisions()
        actioned, = [row for row in events() if row["id"] == event]
        receipt = actioned["metadata"]["governed_receipt"]
        source = saved[1]["_approved_measurement_source"]
        assert receipt["receiptId"] == saved[0] and receipt["source"] == source and source["record_id"] == DEAL
        target = proof["target"]
        window = target["window"]
        start = datetime.fromisoformat(window["start"]).replace(tzinfo=UTC)
        anchor = datetime.fromisoformat(actioned["created_at"])
        recipe = get_recipe("crm-deal-progress")[1]
        earliest = anchor + timedelta(hours=recipe.measure_after_hours)
        lost = max(start + timedelta(hours=2), earliest + timedelta(hours=2))
        due = lost + timedelta(hours=1)
        assert anchor < earliest < lost < due < earliest + timedelta(days=recipe.measure_window_days)
        first = tick(earliest - timedelta(seconds=1))
        early = plan()
        assert early == prior and not verified_rows() and not reads and not client.settlements
        assert not evidence()["signals"] and not evidence()["votes"]

        with psycopg.connect(dsn, autocommit=True) as external:
            assert external.execute("""UPDATE fixture_deal SET stage='closedlost',closed_at=%s
                WHERE account=%s AND id=%s AND stage=%s AND writes=1 AND next_step=%s AND closed_at IS NULL""",
                (lost, ACCOUNT, DEAL, OPEN, CHANGE["hs_next_step"])).rowcount == 1

        measured = tick(due)
        verified = verified_rows()
        assert reads and set(reads) == {"closedlost"} and measured["summary"]["failed"] == len(verified) == 3
        assert {r["metadata"]["metric_key"] for r in verified} == {"won_revenue", "deals_won", "opportunities_created"}
        for row in verified:
            meta = row["metadata"]
            assert meta["governed_receipt"] == receipt and meta["measurement_source"] == source
            assert meta["verified_from_actioned_outcome_id"] == event and meta["objective_id"] == goal
            assert meta["source_of_record_verified"] is True and meta["verification_state"] == "VERIFIED FAILURE"
            assert meta["play_key"] == PLAY and meta["recipe_key"] == recipe.key and meta["counted_in_total"] is False
        primary, = [r for r in verified if r["metadata"]["metric_key"] == "won_revenue"]
        matching, excluded = qualified_objective_decisions(
            client, ORG, ENV, fx.ENV_ID, {goal}, list_play_business_results(client, ORG, limit=5000, max_limit=5000),
            datetime.min.replace(tzinfo=UTC), due)
        ids = {r["id"] for r in verified}
        assert not excluded and {d["resultId"] for d in matching} == ids
        assert all(d["receiptId"] == saved[0] and d["revisionId"] == revision and d["workflowRunId"] == run
                   and d["won"] is False for d in matching)
        before = evidence()
        assert before["writes"] == [(ACCOUNT, DEAL, "closedlost", 1, CHANGE["hs_next_step"], lost)]
        assert before["claims"] == [saved] and before["runs"] == [(run, "completed")]
        credit = before["credit"]
        assert credit["creditedReceipts"] == credit["verifiedWithoutReceipt"] == 0
        assert credit["measurementsClosedWithoutCredit"] == 3
        for key, polarity in (("signals", "negative"), ("votes", "loss")):
            assert len(before[key]) == 3 and {r[2] for r in before[key]} == ids
            assert all(r[1] == polarity for r in before[key])
        record_property("loss", f"eligible={earliest.isoformat()} lost={lost.isoformat()} observed={due.isoformat()} "
                        f"primary={primary['id']} negative=3 positive=0 pending={credit['measurementsAwaitingVerification']}")

        assert len(client.settlements) == 1, (measured["replan"], len(client.settlements))
        args, settlement = client.settlements[0]
        assert settlement.get("status") == "confirmed", settlement.get("reason")
        confirmed = plan()
        confirmation = confirmed["contract"]["targetConfirmation"]
        assert confirmed["id"] == settlement["revisionId"] == confirmation["revisionId"]
        assert {k: confirmation[k] for k in proof} == proof
        assert confirmation["originVerifiedResultId"] in ids
        assert confirmed["contract"]["target"] == target
        original_row, settled_row = revisions()
        assert original_row == initial and settled_row[1] == revision

        def settlements():
            return audit.execute("""SELECT actor_id::text,metadata FROM audit_events
                WHERE action='goal.in_run_target_settled' AND resource_id=%s AND org_id=%s""",
                (goal, ORG)).fetchall()

        (actor, stamped), = settlements()
        assert actor == fx.SECOND and stamped == dict(
            revisionId=confirmed["id"], parentRevisionId=revision, environmentId=fx.ENV_ID,
            originRunId=run, originVerifiedResultId=confirmation["originVerifiedResultId"],
            evidenceFingerprint=proof["evidenceFingerprint"])
        # Replay the exact captured transaction against the now-advanced Goal.
        assert client.rpc("settle_objective_in_run_target", args).execute().data == {
            "status": "deferred", "reason": "goal_cas_or_consent"}
        repeated = plan()
        assert repeated == confirmed and revisions() == [initial, settled_row]
        record_property("settlement", f"confirmed={confirmed['id']} origin={confirmation['originVerifiedResultId']} "
                        "target=12000 USD duplicate=goal_cas_or_consent")

        def candidates():
            return read_update_learning(observer, org=ORG, environment=fx.ENV_ID, verified=verified)

        learning_rows = candidates()
        observation = observe_update_learning(
            observer, org=ORG, objective=goal, run=run, original=prior, early=early,
            confirmed=confirmed, repeated=repeated, verified=verified, actioned=actioned,
            settings=settings, decision_at=due, due_learning=learning_rows)
        assert observation["target_confirmation_settled_once"]
        assert observation["one_scoped_shadow_per_eligible_verified_loss"]

        def read_view(rows):
            with pytest.MonkeyPatch.context() as view_patch, application(view_patch, client, settings) as http:
                view = browser_read(http.app, goal, signed(fx.REQUESTER, settings))
            assert view["objectiveId"] == goal and view["revisionId"] == rows[-1][0]
            assert view["planHistory"] == [
                {"revision": row["estimated_impact"]["revision"], "reason": row["estimated_impact"]["reason"]}
                for _, _, row in reversed(rows)]
            assert view["steps"] == [s["playKey"] for s in rows[-1][2]["proposed_steps"]]
            return view

        def advance(clock, reason):
            prior_rows = revisions()
            step = tick(clock)
            current = plan()
            rows = revisions()
            assert current["reason"] == reason and step["replan"]["replanned"] == 1, (
                reason, current["reason"], step["replan"])
            assert rows[:-1] == prior_rows and rows[-1][:2] == (current["id"], prior_rows[-1][0])
            assert current["contract"] == confirmed["contract"] and current["revision"] == len(rows)
            if reason == "scheduled":
                view = read_view(rows)
            again = tick(clock + timedelta(minutes=1))
            stable = plan()
            assert again["replan"]["replanned"] == 0 and stable == current and revisions() == rows
            assert evidence() == before and candidates() == learning_rows
            if reason == "scheduled":
                assert read_view(rows) == view
                record_property("browser", f"Chromium signed Goal={goal} revision={view['revisionId']} "
                                f"target and history stable after replay {view['visible']}")
            return current, stable, [step, again]

        shortfall_time = due + timedelta(hours=1)
        successor, replayed, shortfall_ticks = advance(shortfall_time, "below_target")
        later_time, _, closed, _ = later_update_clocks(
            successor, shortfall_time + timedelta(minutes=1), composer.REPLAN_EVERY)
        later, later_replay, scheduled_ticks = advance(later_time, "scheduled")
        verdict, final_replay, close_ticks = advance(closed, "dated_outcome_verdict")
        after = evidence()
        assert after == before and settlements() == [(actor, stamped)] and len(client.settlements) == 2
        assert audit.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (1,)
        assert audit.execute("SELECT count(*) FROM play_runs").fetchone() == (1,)
        assert audit.execute("""SELECT to_jsonb(e) FROM audit_events e
            WHERE action='workflow.execute.completed'""").fetchall() == [(terminal[3],)]
        assert audit.execute("SELECT id::text FROM agent_action_outcomes").fetchall() == [(terminal[0]["id"],)]
        # The approved open-deal fixture has no historical reopen. Preserve the
        # registered oracle's independent verdict for that separate lifecycle.
        dated = verify_dated_update(
            original=prior, confirmed=confirmed, successor=successor, replay=replayed,
            terminal=verdict, terminal_replay=final_replay,
            lifecycle=dict(day=str(lost.date()), target=target, source=source, receipt=receipt),
            decisions=verified, actioned=actioned, ticks=[first, measured, *shortfall_ticks, *close_ticks],
            before=before, after=after)["checks"]
        assert dated["declared_external_reopen_and_loss"] is False
        for key in ("same_original_receipt_and_dated_primary_loss", "settled_exact_approved_target",
                    "scope_and_target_frozen", "actual_scheduler_ticks", "verified_below_target_successor",
                    "below_target_replay_no_duplicate_revision", "evidence_backed_terminal_verdict",
                    "terminal_replay_no_duplicate_revision", "no_extra_writes_decisions_credit_or_dispatch"):
            assert dated[key], dated
        record_property("dated", f"behind={successor['id']} terminal={verdict['id']} contribution=missed "
                        f"verdict=inconclusive supporting_change={dated['persisted_changed_supporting_approach']}")
        learning = verify_dated_learning(
            original=prior, successor=successor, later=later, replay=later_replay, terminal=verdict,
            decision_observation=observation, learning_rows=learning_rows, final_learning_rows=candidates(),
            ticks=scheduled_ticks, before=before, after=after)
        assert all(learning["checks"].values()), learning["checks"]
        record_property("scheduled", f"revision={later['id']} planned={later_time.isoformat()} "
                        f"shadow={learning['candidate']['id']} evidenceUsed=false ticks=8 replay=stable")

        # A lost opportunity supplies no won-only duration/amount or qualified
        # open value. Only the original measurement engine can close those keys.
        pending = _required_decisions(event, actioned["metadata"]) - {r["metadata"]["decision_key"] for r in verified}
        assert len(pending) == credit["measurementsAwaitingVerification"] == 3
        recipes = [get_recipe(c["recipe_key"])[1] for c in actioned["metadata"]["source_record_candidates"]]
        deadlines = {anchor + timedelta(hours=r.measure_after_hours, days=r.measure_window_days) for r in recipes}
        deadline, = deadlines
        saved_rows = revisions()
        assert deadline > closed + timedelta(minutes=2)
        assert tick(deadline - timedelta(seconds=1))["summary"]["inconclusive"] == 0
        assert evidence() == before
        reads.clear()
        expired = tick(deadline + timedelta(seconds=1))
        assert expired["summary"]["inconclusive"] == 3 and reads and set(reads) == {"closedlost"}
        final = evidence()
        extra = [r["metadata"] for r in final["rows"] if r not in before["rows"]]
        assert len(extra) == 3 and all(r in final["rows"] for r in before["rows"])
        assert {m["decision_key"] for m in extra} == pending
        metrics = {m["metric_key"] for m in extra}
        assert metrics == {"qualified_pipeline_value", "sales_cycle_days", "average_deal_size"}
        for meta in extra:
            assert meta["verified_from_actioned_outcome_id"] == event
            assert meta["verification_state"] == "INCONCLUSIVE" and meta["inconclusive_reason"]
            assert meta["source_of_record_verified"] is False and meta["counted_in_total"] is False
        balances = final["credit"]
        assert balances["measurementsClosedWithoutCredit"] == 6
        assert balances["measurementsAwaitingVerification"] == balances["actionsAwaitingVerification"] == 0
        assert balances["creditedReceipts"] == balances["verifiedWithoutReceipt"] == 0
        assert all(before[k] == final[k] for k in ("signals", "votes", "writes", "runs", "claims"))
        assert tick(deadline + timedelta(minutes=1))["summary"]["inconclusive"] == 0
        assert evidence() == final and revisions() == saved_rows and settlements() == [(actor, stamped)]
        assert candidates() == learning_rows
        record_property("expiry", f"deadline={deadline.isoformat()} inconclusive={sorted(metrics)} "
                        "pending=0 closed_without_credit=6 no additional votes, credit, edits or revisions")
