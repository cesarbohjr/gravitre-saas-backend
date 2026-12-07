"""Joined verification over Core records; the learning store is test-only."""
from dataclasses import replace
from datetime import datetime, timezone
import json
import subprocess
import sys

import psycopg
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.config import Settings
from app.services.core_governed_decision_repository import (
    read_settled_decision,
)
from app.services.intelligence_router import IntelligenceRouter
from app.services.model_selector import ModelSelector
from app.services.nexus_scoped_llm_reader import LLMReadScope
from app.services.planner_decision_handoff import PlannerDecision
from app.services.nexus_governed_decision_binding import (
    Actioned, Boundary, Decision, Eligibility, Receipt, Scope, SourceRecord, Step,
    VerifiedResult, resolve_attribution,
)
from app.services.nexus_outcome_provenance import verified_play_result
from app.services.strategy_performance_ledger import StrategyPerformanceLedger
from app.workflows.repository import get_run_with_steps
from tests.db.test_nexus_environment_scope_pg import FIXTURE, apply, read, rollback, sql_value
from tests.db.test_nexus_governed_receipt_planner_pg import ScopedPlannerRead, TASK
from tests.master_qa.canonical_pg_repository import PgRepositoryClient


async def plan_original_decision(pg, monkeypatch, org, *, existing_environment_id=None):
    """The fixture seeds scoped state; the real selector issues the decision."""
    from tests.db.pg_harness import MIGRATIONS
    from tests.db.test_nexus_exact_scope_state_reader_pg import PgTransport, SANDBOX

    env_id = existing_environment_id or SANDBOX
    if existing_environment_id is None:
        pg.psql("""
            CREATE TABLE public.environments (
                id uuid PRIMARY KEY, org_id uuid NOT NULL REFERENCES public.organizations(id),
                name text NOT NULL, is_active boolean NOT NULL DEFAULT true, UNIQUE(org_id,name)
            )
        """)
        pg.psql(f"INSERT INTO public.environments VALUES ('{env_id}', '{org}', 'synthetic', true)")
    pg.psql((MIGRATIONS / "20261203003900_nexus_exact_scope_state_reader.sql").read_text())
    pg.psql(f"""
        INSERT INTO public.nexus_scoped_llm_state VALUES
          ('{env_id}','model-selector','v2','sales:objective_review','llm:standard',5,0,1,now()+interval '1 hour'),
          ('{env_id}','model-selector','v2','sales:objective_review','llm:reasoning',5,0,1.05,now()+interval '1 hour');
    """)
    settings = Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
                        domain_adaptive_learning_enabled=False)
    selector = ModelSelector(settings)
    transport = PgTransport(pg)
    with monkeypatch.context() as patch:
        patch.setattr("app.services.model_selector.get_supabase_client", lambda _: transport)
        scope = LLMReadScope(env_id, "synthetic", "v2")
        _, absent = await selector.select_scoped_llm_with_decision(org, TASK, replace(scope, environment="other"))
        assert absent is None
        _, ineligible = await selector.select_scoped_llm_with_decision(org, {**TASK, "risk_level": "high"}, scope)
        assert ineligible is None
        result, decision = await selector.select_scoped_llm_with_decision(org, TASK, scope)
    assert result["llm_tier"] == "reasoning" and decision is not None
    assert result["llm_model"] == selector._router.resolve_scoped_llm_tier("reasoning")
    assert decision.scope.selected_key == f"llm:{result['llm_tier']}"
    assert len(transport.calls) == 2
    return decision


async def confirm_original_offline_recommendation(decision, org, monkeypatch, pg, *, attest=True,
                                                  recommendation_id="qualify"):
    """Use the real dark deliberation method with a controlled completion transport."""
    from uuid import uuid4
    from app.services.decision_intelligence_service import DecisionIntelligenceService, ScopedRecommendationOption
    from app.services.model_router import ModelResponse, ModelRouter, TaskType
    from app.services.providers.provider_tool_router import resolve_provider_for_model

    source = (
        ScopedRecommendationOption(org, recommendation_id, "hubspot.contacts.create",
                                   "Loopback CRM: contact is independently eligible for qualification."),
        ScopedRecommendationOption(org, "defer", "hubspot.contacts.get",
                                   "Defer and recheck account context before any write."),
    )
    response = ModelResponse(
        provider=resolve_provider_for_model(decision.requested_model), model=decision.requested_model,
        content=json.dumps({"recommendation_id": recommendation_id}), parsed={"recommendation_id": recommendation_id},
        input_tokens=20, output_tokens=8, latency_ms=10, cost_usd=0.0, model_call_id=str(uuid4()),
    )
    completion = AsyncMock()
    settings = Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="")
    service = DecisionIntelligenceService(settings)
    logger = ModelRouter(settings=settings)

    async def offline_completion(*_, **_kw):
        # Use Core's real persistence path; simulate only the model response
        # and the successful return from the moderation pipeline.
        persisted = response.model_copy(update={"model_call_id": None})
        persisted.model_call_id = await logger._log_model_call(
            org, TaskType.DECISION_REASONING, persisted, billable=False,
        )
        assert persisted.model_call_id
        if attest:
            await logger._attest_moderated_nexus_call(org, persisted)
        return persisted

    with monkeypatch.context() as patch:
        patch.setattr("app.services.model_router.get_supabase_client", lambda _: PgRepositoryClient(pg))
        patch.setattr("app.services.model_router.get_model_router", lambda: SimpleNamespace(complete=completion))
        assert await service.review_scoped_recommendation(org, decision, (source[0], replace(source[1], org_id="other"))) is None
        completion.assert_not_awaited()
        for changes in (
            {"model": "unmatched-model"}, {"provider": "unmatched-provider"}, {"cache_hit": True},
            {"model_call_id": None}, {"parsed": {"recommendation_id": "invented-option"}},
            {"parsed": {"recommendation_id": "qualify", "action_key": "different"}},
        ):
            completion.return_value = response.model_copy(update=changes)
            assert await service.review_scoped_recommendation(org, decision, source) is None
        completion.side_effect = offline_completion
        matched = await service.review_scoped_recommendation(org, decision, source)
    assert matched is not None and matched.decision_id == decision.decision_id
    assert completion.call_args.kwargs["model_override"] == decision.requested_model
    assert completion.call_args.kwargs["use_cache"] is False
    observed_call_id = matched._observation.model_call_id
    row, = PgRepositoryClient(pg).table("model_calls").select("*").eq("id", observed_call_id).execute().data
    assert (row["org_id"], row["provider"], row["model_name"]) == (org, response.provider, response.model)
    assert row["nexus_decision_id"] == (decision.decision_id if attest else None)
    assert row["nexus_environment_id"] == (decision.environment_id if attest else None)
    return matched


_OBSERVED_HANDOFF = "SELECT public.register_nexus_observed_handoff(" + ",".join(["%s"] * 15) + ")"


def _observed_handoff_args(decision, *, run_id, step_row_id, action_key):
    observed = decision._observation
    scope = decision.scope
    return (scope.org_id, decision.environment_id, scope.environment, run_id, step_row_id, action_key,
            decision.decision_id, scope.consumer, scope.policy_version, scope.segment_key, scope.selected_key,
            observed.model_call_id, observed.model, observed.provider, observed.recommendation_id)


def reject_wrong_stored_model_observation(pg, decision, **target):
    """Change durable facts instead of trusting the Python response object."""
    from uuid import uuid4

    observed = decision._observation
    args = _observed_handoff_args(decision, **target)
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.transaction(force_rollback=True):
            cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            for field, wrong in (("provider", "different-provider"), ("model_name", "different-model"),
                                 ("nexus_decision_id", str(uuid4())), ("nexus_environment_id", str(uuid4())),
                                 ("cache_hit", True), ("used_fallback", True), ("task_type", "other")):
                with cx.transaction(force_rollback=True):
                    cx.execute(f"UPDATE public.model_calls SET {field}=%s WHERE id=%s",
                               (wrong, observed.model_call_id))
                    assert cx.execute(_OBSERVED_HANDOFF, args).fetchone()[0] == "unobserved", field
                    assert cx.execute("SELECT count(*) FROM public.core_planner_step_handoffs").fetchone()[0] == 0
            assert cx.execute(_OBSERVED_HANDOFF, (str(uuid4()), *args[1:])).fetchone()[0] == "unobserved"
            assert not cx.execute("""
                SELECT has_function_privilege('authenticated',
                  'public.attest_nexus_moderated_model_call(uuid,uuid,uuid,uuid,text,text)', 'EXECUTE')
            """).fetchone()[0]


def prove_observed_handoff_claim_order(pg, decision, first_target, second_target, grant_id, *, rollback_first):
    """Two real DB sessions claim one logged call on otherwise eligible Core steps."""
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue

    options = dict(host=pg.host, port=pg.port, dbname="postgres", user="postgres")
    first_args = _observed_handoff_args(decision, **first_target)
    second_args = _observed_handoff_args(decision, **second_target)
    pid = Queue()

    def enter_service(cx):
        cx.execute("SET LOCAL ROLE service_role")
        cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
        cx.execute("SET LOCAL statement_timeout = '10s'")

    def claim_second():
        with psycopg.connect(**options) as cx:
            enter_service(cx)
            pid.put(cx.info.backend_pid)
            return cx.execute(_OBSERVED_HANDOFF, second_args).fetchone()[0]

    with psycopg.connect(**options) as first, ThreadPoolExecutor(max_workers=1) as pool:
        # Hold only the provider row before either worker has inserted a claim.
        # Waiting here cannot be explained by the handoff's unique constraints.
        assert first.execute("SELECT id FROM public.model_calls WHERE id=%s FOR UPDATE",
                             (decision._observation.model_call_id,)).fetchone()
        enter_service(first)
        competing = pool.submit(claim_second)
        try:
            waiting_pid = pid.get(timeout=3)
            _assert_db_waits_on(options, waiting_pid, first.info.backend_pid)
            assert first.execute(_OBSERVED_HANDOFF, first_args).fetchone()[0] == "pinned"
        finally:
            if rollback_first:
                first.rollback()
            else:
                first.commit()
        assert competing.result(timeout=12) == ("pinned" if rollback_first else "conflict")

    winner, loser = (second_args, first_args) if rollback_first else (first_args, second_args)
    with psycopg.connect(**options) as replay:
        # Check both step IDs, so a losing pin or orphan advisory row fails the test.
        rows = replay.execute("""
            SELECT h.run_id::text, h.step_row_id::text, h.observed_model_call_id::text, p.grant_id::text
            FROM public.core_planner_step_handoffs h
            LEFT JOIN public.nexus_step_consent_pins p USING (step_row_id)
            WHERE h.step_row_id IN (%s,%s)
        """, (first_target["step_row_id"], second_target["step_row_id"])).fetchall()
        assert rows == [(winner[3], winner[4], decision._observation.model_call_id, grant_id)]
        enter_service(replay)
        assert replay.execute(_OBSERVED_HANDOFF, winner).fetchone()[0] == "duplicate"
        assert replay.execute(_OBSERVED_HANDOFF, loser).fetchone()[0] == "conflict"


def _assert_db_waits_on(options, waiter_pid, holder_pid):
    from time import monotonic, sleep

    with psycopg.connect(**options, autocommit=True) as observer:
        deadline = monotonic() + 4
        while monotonic() < deadline:
            blockers, = observer.execute("SELECT pg_blocking_pids(%s)", (waiter_pid,)).fetchone()
            if holder_pid in blockers:
                return
            sleep(0.018)
    raise AssertionError("PostgreSQL did not observe the expected provider-row wait")


def prove_provider_retention_at_eligibility(pg, decision, run_id, grant_expiry):
    """A real retention transaction commits or rolls back while eligibility waits."""
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue

    options = dict(host=pg.host, port=pg.port, dbname="postgres", user="postgres")
    scope = decision.scope
    call = decision._observation.model_call_id
    query = "SELECT public.lock_nexus_learning_eligibility(%s,%s,%s,%s)"
    with psycopg.connect(**options) as cx:
        receipt, = cx.execute("""
            SELECT receipt_id FROM public.core_governed_decision_links
            WHERE run_id=%s AND decision_id=%s
        """, (run_id, decision.decision_id)).fetchone()
        args = (scope.org_id, decision.environment_id, scope.environment, receipt)
        cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
        assert cx.execute(query, args).fetchone()[0] == grant_expiry

    for commits in (False, True):
        pid = Queue()

        def eligibility():
            with psycopg.connect(**options) as cx:
                cx.execute("SET LOCAL statement_timeout = '10s'")
                cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
                pid.put(cx.info.backend_pid)
                return cx.execute(query, args).fetchone()[0]

        with psycopg.connect(**options) as retention, ThreadPoolExecutor(max_workers=1) as pool:
            retention.execute("SET LOCAL lock_timeout = '2s'")
            assert retention.execute("SELECT id FROM public.model_calls WHERE id=%s FOR UPDATE", (call,)).fetchone()
            checking = pool.submit(eligibility)
            try:
                _assert_db_waits_on(options, pid.get(timeout=3), retention.info.backend_pid)
                assert retention.execute("DELETE FROM public.model_calls WHERE id=%s", (call,)).rowcount == 1
                if commits:
                    retention.commit()
                else:
                    retention.rollback()
            finally:
                retention.rollback()
            assert checking.result(timeout=12) == (None if commits else grant_expiry)

    with psycopg.connect(**options) as cx:
        cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
        assert cx.execute(query, args).fetchone()[0] is None
        assert cx.execute("""
            SELECT h.observed_model_call_id, (p.grant_id IS NOT NULL)
            FROM public.core_planner_step_handoffs h
            JOIN public.nexus_step_consent_pins p USING (step_row_id)
            WHERE h.run_id=%s AND h.decision_id=%s
        """, (run_id, decision.decision_id)).fetchone() == (None, True)


def restart_workers_stage(pg, ctx, action, key):
    """Two fresh worker processes receive execution identity, never a decision."""
    program = """
import sys
from types import SimpleNamespace
from app.services.planner_decision_handoff import stage_persisted_step_decision
from tests.master_qa.canonical_pg_repository import PgRepositoryClient
host, port, org, env, run, step, action, key = sys.argv[1:]
client = PgRepositoryClient(SimpleNamespace(host=host, port=int(port)))
ctx = SimpleNamespace(client=client, org_id=org, environment_name=env, run_id=run, step_id=step)
print(stage_persisted_step_decision(ctx, action, key))
"""
    args = [sys.executable, "-c", program, pg.host, str(pg.port), ctx.org_id, ctx.environment_name,
            str(ctx.run_id), str(ctx.step_id), action, key]
    bad_environment = args.copy()
    bad_environment[6] = "other"
    for argv, expected in ((bad_environment, "rejected"), (args, "staged"), (args, "duplicate")):
        result = subprocess.run(argv, capture_output=True, text=True, check=True, timeout=12)
        assert result.stdout.strip() == expected, result.stdout
    assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency") == "0"


def verify_recreated_environment_cannot_commit_dispatch(pg, original, params):
    """Exercise the real dispatch RPC after name reuse, before provider I/O."""
    from uuid import uuid4
    import pytest

    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.cursor() as c:
            c.execute("DELETE FROM public.environments WHERE id=%s", (original.environment_id,))
            c.execute("INSERT INTO public.environments (id,org_id,name) VALUES (%s,%s,%s)",
                      (str(uuid4()), original.scope.org_id, original.scope.environment))
            c.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            with pytest.raises(psycopg.errors.CheckViolation, match="durable planner environment"):
                c.execute("SELECT public.commit_run_write_dispatch(%s,%s,%s,%s,%s,%s)", tuple(
                    params[k] for k in ("p_org_id", "p_run_id", "p_key", "p_claim_token",
                                        "p_claim_generation", "p_invoke_action")
                ))
        cx.rollback()
    assert pg.value("SELECT count(*) FROM public.write_invoke_idempotency "
                    "WHERE dispatch_committed_at IS NOT NULL") == "0"


async def prove_core_receipt_to_scoped_planner(
    pg, monkeypatch, *, org, run_id, captured, observed_contact, original: PlannerDecision,
    grant_id, grant_expiry, source_origin, source_capability,
):
    """Reuse real persisted run, step and settled write ledger; keep learn test-only."""
    assert len(captured) == 1
    step_id, key = captured.pop()
    client = PgRepositoryClient(pg)
    run = get_run_with_steps(client, org, run_id, "synthetic")
    assert run["status"] == "completed"
    assert get_run_with_steps(client, org, run_id, "other") is None
    step, = [s for s in run["steps"] if s["step_id"] == step_id]
    observation = step["output_snapshot"]
    assert step["status"] == "completed" and observation["outcome_verified"] is True
    rows = json.loads(pg.value(
        "SELECT coalesce(json_agg(row_to_json(w)), '[]') FROM public.write_invoke_idempotency w "
        "WHERE org_id=" + sql_value(org) + " AND authority_run_id=" + sql_value(run_id) +
        " AND idempotency_key=" + sql_value(key)
    ))
    stored, = rows
    assert stored["status"] == "completed" and stored["dispatch_committed_at"]
    assert stored["dispatch_claim_generation"] == stored["claim_generation"]
    assert stored["connector_id"] == "local-conn" and stored["invoke_action"] == "hubspot.contacts.create"
    record_id = stored["result"]["data"]["id"]
    assert record_id == observation["verification"]["resource_id"] == observed_contact["id"]
    from tests.master_qa.nexus_recorder_owner_proof import (
        prove_recorder_ownership, prove_step_route_identity, run_guarded_fixture_writer,
    )
    owner_args = prove_recorder_ownership(pg, stored, original, run_id)
    def unexpected_legacy_write(_client):
        raise AssertionError("fixture legacy recorder was invoked for a receipt-owned write")
    assert run_guarded_fixture_writer(pg, owner_args, "legacy", unexpected_legacy_write) == ("excluded", None)


    # The shared master-QA fixture stores the compact execution event only.
    # Extend that disposable fixture with the real Play outcome fields and
    # run the canonical projection once from durable verified output.
    pg.psql("ALTER TABLE public.intelligence_outcome_events "
            "ADD COLUMN agent_id uuid, ADD COLUMN connector_id uuid, ADD COLUMN confidence_score numeric, "
            "ADD COLUMN before_value numeric, ADD COLUMN after_value numeric;")
    prove_step_route_identity(pg, owner_args)
    import asyncio
    from app.services.nexus_trusted_outcome_recorder import record_trusted_play_action
    recorder_args = dict(org_id=org, environment_id=original.environment_id,
                         environment=original.scope.environment, receipt_id=stored["id"])
    assert record_trusted_play_action(client, **(recorder_args | {"environment": "other"})) is None
    assert record_trusted_play_action(client, **(recorder_args | {
        "environment_id": "77777777-7777-4777-8777-777777777777",
    })) is None
    # Roll back a real insert, then use Core’s original pending terminal event.
    # Competing retries must return the now-durable exact write identity.
    program = """
import sys
from types import SimpleNamespace
from app.services.nexus_trusted_outcome_recorder import record_trusted_play_action
from tests.master_qa.nexus_recorder_owner_proof import run_guarded_fixture_writer
host, port, org, env_id, env, run, step, receipt, mode = sys.argv[1:]
pg = SimpleNamespace(host=host, port=int(port))
def write(connection_bound_client):
    return record_trusted_play_action(connection_bound_client, org_id=org, environment_id=env_id,
                                      environment=env, receipt_id=receipt)
verdict, value = run_guarded_fixture_writer(
    pg, (org, env_id, env, run, step, receipt), "receipt", write, rollback=(mode == "rollback"),
)
assert verdict == "owned" and value
if mode in {"race", "replay"}:
    print(value)
"""
    args = [sys.executable, "-c", program, pg.host, str(pg.port), org, original.environment_id,
            original.scope.environment, run_id, str(owner_args[4]), stored["id"]]

    def run_child(mode):
        return subprocess.run([*args, mode], capture_output=True, text=True, check=True, timeout=18).stdout.strip()

    assert await asyncio.to_thread(run_child, "rollback") == ""
    assert pg.value("SELECT count(*) FROM public.nexus_trusted_play_outcome_links") == "0"
    assert pg.value(
        "SELECT count(*) FROM public.intelligence_outcome_events WHERE outcome_event='play_business_result'"
    ) == "0"
    from tests.master_qa.nexus_relay_recorder_proof import prove_recorder_before_terminal_ack
    action_id = await prove_recorder_before_terminal_ack(pg, org=org, run_id=run_id, receipt_id=stored["id"])
    ids = await asyncio.gather(*(asyncio.to_thread(run_child, "race") for _ in range(2)))
    assert ids == [action_id, action_id]
    assert await asyncio.to_thread(run_child, "replay") == action_id
    assert pg.value("SELECT count(*) FROM public.nexus_trusted_play_outcome_links") == "1"
    assert run_guarded_fixture_writer(pg, owner_args, "legacy", unexpected_legacy_write) == ("excluded", None)

    actioned, = client.table("intelligence_outcome_events").select("*").eq(
        "org_id", org).eq("workflow_run_id", run_id).eq("outcome_event", "play_business_result").execute().data
    assert actioned["id"] == action_id
    assert actioned["metadata"]["verification_state"] == "ACTIONED"
    assert actioned["metadata"]["verified"] is False
    assert actioned["metadata"]["nexus_core_receipt_id"] == stored["id"]
    assert actioned["metadata"]["nexus_environment_id"] == original.environment_id
    from psycopg.types.json import Jsonb

    candidates = actioned["metadata"]["source_record_candidates"]
    recorder_call = "SELECT public.record_nexus_trusted_play_action(%s,%s,%s,%s,%s,%s)"
    recorder_base = (org, original.environment_id, original.scope.environment, stored["id"], stored["invoke_action"])
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.transaction(force_rollback=True):
            cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            assert str(cx.execute(recorder_call, (*recorder_base, Jsonb(candidates[::-1]))).fetchone()[0]) == action_id
            changed = [{**candidates[0], "recipe_key": "different-recipe"}, *candidates[1:]]
            assert cx.execute(recorder_call, (*recorder_base, Jsonb(changed))).fetchone()[0] is None
            assert cx.execute(
                "SELECT metadata->'source_record_candidates' FROM public.intelligence_outcome_events WHERE id=%s",
                (action_id,),
            ).fetchone()[0] == candidates
            assert cx.execute(
                "SELECT count(*) FROM public.nexus_trusted_play_outcome_links WHERE receipt_id=%s",
                (stored["id"],),
            ).fetchone()[0] == 1

    measured = await prove_canonical_recipe_restart(
        pg, org, run_id, record_id, source_origin, source_capability, actioned,
    )
    assert measured["metadata"]["verified_from_actioned_outcome_id"] == actioned["id"]
    verified = verified_play_result(measured, org, "business_metric_improved")
    assert verified and not verified_play_result(actioned, org, "business_metric_improved")
    await prove_verified_evidence_admission(pg, client, original, stored, actioned, measured)
    prove_retention_does_not_reopen_receipt(pg, original, stored, actioned, measured)
    prove_exact_consent_gate(pg, original, stored, grant_id, grant_expiry)
    from tests.master_qa.test_nexus_receipt_observed_runner import prove_native_receipt_observed_holdout
    await prove_native_receipt_observed_holdout(pg, monkeypatch, original, stored["id"], grant_id)
    from tests.master_qa.nexus_sales_evidence import prove_joined_benchmark_evidence
    prove_joined_benchmark_evidence(pg, original, stored, actioned, measured)
    from tests.master_qa.nexus_sales_holdout_proof import prove_sales_routing_holdout
    await prove_sales_routing_holdout(pg, monkeypatch, original, stored, measured)


    # Resolve the persisted immutable decision through the application
    # repository and the exact-scope RPC, not from the outcome payload.
    stored_scope = original.scope
    def read_exact(at_scope=stored_scope, environment_id=original.environment_id, receipt_id=stored["id"]):
        return read_settled_decision(client, at_scope, receipt_id=receipt_id, environment_id=environment_id)

    matched = read_exact()
    assert read_settled_decision(client, stored_scope, receipt_id=stored["id"]) is None
    assert pg.value("SELECT environment_id FROM public.core_governed_decision_links") == original.environment_id
    assert read_exact(environment_id="77777777-7777-4777-8777-777777777777") is None
    assert matched == {
        "decision_id": original.decision_id, "run_id": run_id, "step_key": step_id,
        "workflow_id": run["workflow_id"], "workflow_version_id": run["workflow_version_id"],
        "selected_key": stored_scope.selected_key,
    }
    for changes in (
        {"environment": "other"}, {"environment": "Synthetic"}, {"environment": "synthetic "},
        {"org_id": "77777777-7777-4777-8777-777777777777"}, {"consumer": "play-selector"},
        {"policy_version": "v1"}, {"segment_key": "sales:other"}, {"selected_key": "llm:standard"},
    ):
        assert read_exact(replace(stored_scope, **changes)) is None
    assert read_exact(receipt_id="77777777-7777-4777-8777-777777777777") is None
    assert pg.value(
        "SELECT has_function_privilege('authenticated',"
        "'public.read_core_governed_decision(uuid,text,text,text,text,text,uuid)','EXECUTE')::text"
    ) == "false"
    assert pg.value(
        "SELECT has_function_privilege('anon',"
        "'public.stage_core_governed_decision(uuid,text,uuid,uuid,text,text,uuid,text,text,text,text)',"
        "'EXECUTE')::text"
    ) == "false"
    assert pg.value(
        "SELECT has_table_privilege('service_role','public.core_governed_decision_links','UPDATE')::text"
    ) == "false"
    # No inference from a late receipt or a changed run. Test inside a transaction
    # that rolls back to leave the actual joined evidence unchanged.
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.cursor() as c:
            c.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            c.execute("UPDATE public.write_invoke_idempotency SET claim_generation=claim_generation+1 WHERE id=%s",
                      (stored["id"],))
            c.execute("SELECT public.read_core_governed_decision_exact(%s,%s,%s,%s,%s,%s,%s,%s)", (
                org, original.environment_id, *tuple(stored_scope.rpc_args().values())[1:], stored["id"],
            ))
            assert c.fetchone()[0] is None
        cx.rollback()
    boundary = Boundary(org, run["environment"])
    scope = Scope(boundary, stored_scope.consumer, stored_scope.policy_version, stored_scope.segment_key)
    authority = Step(run_id, run["workflow_id"], 1, step_id)
    source = SourceRecord(stored["connector_id"], measured["metadata"]["source_records"][0]["record_type"], record_id)
    linked = Actioned(boundary, actioned["id"], stored["id"], authority, key, stored["invoke_action"], source)
    receipt = Receipt(boundary, stored["id"], authority, key, stored["invoke_action"], source,
                      matched["decision_id"], stored["dispatch_claim_generation"], stored["claim_generation"], "finalized", True)
    keys = frozenset({"llm:reasoning", "llm:standard"})
    decision = Decision(scope, matched["decision_id"], authority, matched["selected_key"], keys)
    result = VerifiedResult(boundary, measured["id"], actioned["id"], run_id, source, verified, "success")
    eligibility = Eligibility(scope, keys, True, True)
    def resolve(receipt_row=receipt, eligible=eligibility):
        return resolve_attribution(result, actioned=[linked], receipts=[receipt_row],
                                   decisions=[decision], eligibility=eligible)
    assert resolve(replace(receipt, verified_write=False)) is None
    assert resolve(replace(receipt, receipt_id="missing")) is None
    assert resolve(eligible=replace(eligibility, scope=replace(scope, boundary=Boundary(org, "other")))) is None
    attributed = resolve()
    assert attributed and attributed.receipt_id == stored["id"]

    pg.psql(FIXTURE.read_text())
    pg.psql("INSERT INTO scope_proof.environment VALUES (" + sql_value(org) + ",'synthetic'),(" +
            sql_value(org) + ",'other')")
    settings = Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
                        domain_adaptive_learning_enabled=False)
    monkeypatch.setattr("app.services.meta_learning_service.get_meta_learning_service",
                        lambda _: SimpleNamespace(is_enabled=lambda: False))
    monkeypatch.setattr("app.services.intelligence_overview_policy.load_overview_policy", lambda *_: {})
    monkeypatch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service",
                        lambda _: SimpleNamespace(load_profile=AsyncMock(return_value={})))

    async def later(s):
        completed = []
        def ledger_factory(_):
            ledger = StrategyPerformanceLedger(settings)
            monkeypatch.setattr(ledger, "_client", lambda: ScopedPlannerRead(pg, s, completed, tuple(sorted(keys))))
            async def rank(org_id, candidates, *, segment_key):
                assert (org_id, segment_key) == (s.boundary.tenant_id, s.segment_key)
                return [dict(strategy_key=k, decided_samples=5, win_rate=1., ucb_score=1.8) for k in candidates]
            monkeypatch.setattr(ledger, "rank_strategies", rank)
            return ledger
        monkeypatch.setattr("app.services.model_selector.get_strategy_performance_ledger", ledger_factory)
        router = IntelligenceRouter.__new__(IntelligenceRouter)
        router.settings, router._model_selector = settings, ModelSelector(settings)
        selected, _ = await router._select_model_and_overview(s.boundary.tenant_id, TASK)
        assert len(completed) == 2
        return selected["llm_tier"]

    assert await later(scope) == "standard"
    kwargs = dict(org=org, evidence=attributed.evidence_id, segment=scope.segment_key,
                  strategy=attributed.selected_key, consumer=scope.consumer, policy=scope.policy_version)
    update = apply(pg, "synthetic", **kwargs)
    assert update["status"] == "applied"
    assert apply(pg, "synthetic", **kwargs)["status"] == "duplicate"
    assert await later(scope) == "reasoning"
    assert await later(replace(scope, boundary=Boundary(org, "other"))) == "standard"
    assert read(pg, "synthetic", org=org, segment=scope.segment_key, strategy="llm:standard") is None
    kwargs.pop("evidence")
    assert rollback(pg, "other", update["history_id"], **kwargs) == "not_found"
    assert rollback(pg, "synthetic", update["history_id"], **kwargs) == "rolled_back"
    assert await later(scope) == "standard"
    characterize_recorders_without_an_ownership_guard(pg, client, org, run_id, stored, actioned)
    await asyncio.to_thread(prove_exact_objective_and_cleanup_order, pg, original, stored, actioned, measured)



def prove_exact_objective_and_cleanup_order(pg, original, receipt, actioned, measured):
    """Exercise the guarded publication decision with real consent and retention transactions."""
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from time import monotonic, sleep

    from psycopg.errors import LockNotAvailable
    from psycopg.types.json import Jsonb

    conn = dict(host=pg.host, port=pg.port, dbname="postgres", user="postgres")
    query = "SELECT public.lock_nexus_learning_eligibility(%s,%s,%s,%s)"
    args = (original.scope.org_id, original.environment_id, original.scope.environment, receipt["id"])
    jwt = "SET LOCAL request.jwt.claim.role = 'service_role'"
    outcome_drift = []
    with psycopg.connect(**conn) as cx:
        for ids in ((measured["id"],), (measured["id"], actioned["id"])):
            with cx.transaction(force_rollback=True):
                cx.execute(jwt)
                assert cx.execute(query, args).fetchone()[0] is not None
                for row_id in ids:
                    cx.execute(
                        "UPDATE public.intelligence_outcome_events "
                        "SET metadata=jsonb_set(metadata,'{objective_id}',%s) WHERE id=%s",
                        (Jsonb("other-objective"), row_id),
                    )
                if cx.execute(query, args).fetchone()[0] is not None:
                    outcome_drift.append(len(ids))

    # Retention holds the observation row first, then cascades to its pending
    # child. The publication reader must not hold that child while waiting.
    validator_pid = Queue(maxsize=1)

    def decide():
        with psycopg.connect(**conn) as reader:
            reader.execute(jwt)
            reader.execute("SET LOCAL statement_timeout='6s'")
            validator_pid.put(reader.info.backend_pid)
            return reader.execute(query, args).fetchone()[0]

    with ThreadPoolExecutor(max_workers=1) as pool, psycopg.connect(**conn) as eraser:
        (measurement_fixture,) = eraser.execute(
            "SELECT to_jsonb(m)::text FROM public.intelligence_outcome_events m WHERE id=%s FOR UPDATE",
            (measured["id"],),
        ).fetchone()
        (pending_fixture,) = eraser.execute(
            "SELECT to_jsonb(e)::text FROM public.nexus_pending_verified_receipt_evidence e WHERE receipt_id=%s",
            (receipt["id"],),
        ).fetchone()
        check = pool.submit(decide)
        pid = validator_pid.get(timeout=3)
        deadline = monotonic() + 3
        while not eraser.execute(
            "SELECT %s=ANY(pg_blocking_pids(%s))", (eraser.info.backend_pid, pid),
        ).fetchone()[0]:
            assert monotonic() < deadline, "eligibility did not wait on the measured row"
            sleep(0.01)
        eraser.execute("SET LOCAL lock_timeout='400ms'")
        try:
            removed = eraser.execute(
                "DELETE FROM public.intelligence_outcome_events WHERE id=%s", (measured["id"],),
            ).rowcount
        except LockNotAvailable:
            eraser.rollback()
            removed = 0
        else:
            eraser.commit()
        effective_expiry = check.result(timeout=6)
        if removed:
            # The committed race has finished. Restore the exact disposable
            # fixtures as owner for the independent model-log retention probe.
            with eraser.transaction():
                eraser.execute(
                    "INSERT INTO public.intelligence_outcome_events "
                    "SELECT (jsonb_populate_record(NULL::public.intelligence_outcome_events,%s::jsonb)).*",
                    (measurement_fixture,),
                )
                eraser.execute(
                    "INSERT INTO public.nexus_pending_verified_receipt_evidence "
                    "SELECT (jsonb_populate_record(NULL::public.nexus_pending_verified_receipt_evidence,%s::jsonb)).*",
                    (pending_fixture,),
                )

    assert (outcome_drift, removed, effective_expiry is None) == ([], 1, True), (
        outcome_drift, removed, effective_expiry is None,
    )



def characterize_recorders_without_an_ownership_guard(pg, client, org, run_id, receipt, trusted):
    """Offline negative control: deliberately run both without route selection."""
    from app.services.execution_outcome import ExecutionOutcomeEvent, _record_play_actioned_result

    event = ExecutionOutcomeEvent(
        org_id=org, status="completed", source="workflow", run_id=run_id,
        workflow_id=trusted["workflow_id"],
        metadata={"invoke_action": receipt["invoke_action"],
                  "result_data": receipt["result"]["data"], "verification": {"verified": True}},
    )
    assert _record_play_actioned_result(client, event, "completed", datetime.now(timezone.utc).isoformat())
    rows = client.table("intelligence_outcome_events").select("*").eq("org_id", org).eq(
        "workflow_run_id", run_id,
    ).eq("outcome_event", "play_business_result").eq("metadata->>verification_state", "ACTIONED").execute().data
    legacy, = [row for row in rows if row["id"] != trusted["id"]]
    assert len(rows) == 2
    assert legacy["metadata"]["source_record_keys"] == trusted["metadata"]["source_record_keys"]
    assert legacy["metadata"].get("nexus_core_receipt_id") is None
    assert pg.value("SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence") == "1"


async def prove_canonical_recipe_restart(pg, org, run_id, record_id, origin, capability, actioned):
    """Measure an independently read fixture record, once per metric after restart."""
    import asyncio
    from tests.db.pg_harness import MIGRATIONS

    pg.psql("""
        CREATE TABLE public.org_metric_definitions (org_id uuid, metric_key text);
        CREATE TABLE public.organization_members (org_id uuid, user_id uuid);
    """)
    pg.psql((MIGRATIONS / "20261007090000_outcome_pack_ledger_claims.sql").read_text())
    program = """
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from app.services.play_outcome_measurement import measure_actioned_row
from tests.master_qa.canonical_pg_repository import PgRepositoryClient

host, port, org, run_id, record_id, origin, capability, mode = sys.argv[1:]
client = PgRepositoryClient(SimpleNamespace(host=host, port=int(port)))
actioned, = client.table("intelligence_outcome_events").select("*").eq("org_id", org).eq(
    "workflow_run_id", run_id,
).eq("outcome_event", "play_business_result").eq("metadata->>verification_state", "ACTIONED").execute().data
reads = []
def reader(recipe, candidate_id, _windows):
    assert recipe.read_action == "hubspot.contacts.get" and candidate_id == record_id
    if mode == "unavailable":
        raise OSError("synthetic independent source unavailable")
    url = f"{origin}/records/{candidate_id}"
    request = urllib.request.Request(url, headers={"X-QA-Capability": capability})
    with urllib.request.urlopen(request, timeout=5) as response:
        source = json.load(response)
    assert source["id"] == record_id
    reads.append(candidate_id)
    # The loopback record has no CRM stage field. Set the qualifying stage
    # in the fixture adapter only, after a successful independent read.
    return {"current": {"evidence": {"lifecyclestage": "salesqualifiedlead"}}}

now = datetime.now(timezone.utc)
if mode == "before":
    early = measure_actioned_row(client, org, actioned, reader=reader, now=now)
    assert early.pending == 2 and not reads, early.as_dict()
    os._exit(81)
# Advance only the disposable recipe's relative age; the observation
# itself is made now. No stored receipt, consent or outcome clock changes.
aged = {**actioned, "created_at": (now - timedelta(hours=25)).isoformat()}
summary = measure_actioned_row(client, org, aged, reader=reader, now=now)
if mode == "unavailable":
    assert summary.errors == 1 and summary.verified == 0, summary.as_dict()
    os._exit(83)
assert summary.errors == 0, summary.as_dict()
if mode == "after":
    assert reads == [record_id] and summary.verified == 2, summary.as_dict()
    os._exit(82)
assert not reads and summary.verified == summary.assisted == 0, summary.as_dict()
"""
    args = [sys.executable, "-c", program, pg.host, str(pg.port), org, run_id, record_id, origin, capability]

    def run_child(mode, expected):
        result = subprocess.run([*args, mode], capture_output=True, text=True, timeout=18)
        assert result.returncode == expected, result.stderr

    query = ("SELECT count(*) FROM public.intelligence_outcome_events "
             "WHERE outcome_event='play_business_result' AND metadata->>'counted_in_total'='true'")
    await asyncio.to_thread(run_child, "before", 81)
    await asyncio.to_thread(run_child, "unavailable", 83)
    assert pg.value(query) == "0"
    await asyncio.to_thread(run_child, "after", 82)
    await asyncio.gather(*(asyncio.to_thread(run_child, "retry", 0) for _ in range(2)))
    assert pg.value(query) == "2"  # one distinct count per metric, not per attempt
    rows = PgRepositoryClient(pg).table("intelligence_outcome_events").select("*").eq("org_id", org).eq(
        "metadata->>verified_from_actioned_outcome_id", actioned["id"],
    ).execute().data
    assert sorted(r["metadata"]["metric_key"] for r in rows) == ["mql", "qualified_leads"]
    assert {r["metadata"]["verification_state"] for r in rows} == {"VERIFIED SUCCESS"}
    return next(r for r in rows if r["metadata"]["metric_key"] == "qualified_leads")


async def prove_verified_evidence_admission(pg, client, original, receipt, actioned, measured):
    import asyncio
    from datetime import timedelta
    from app.services.nexus_verified_receipt_evidence import admit_verified_receipt_evidence
    scope = original.scope
    env = original.environment_id
    args = dict(environment_id=env, receipt_id=receipt["id"], measured_id=measured["id"])
    state = "SELECT jsonb_agg(to_jsonb(s) ORDER BY strategy_key)::text FROM public.nexus_scoped_llm_state s"
    before = pg.value(state)
    admit = admit_verified_receipt_evidence
    assert admit(client, scope, **(args | {"measured_id": actioned["id"]})) == "rejected"
    assert admit(client, replace(scope, policy_version="untrusted"), **args) == "rejected"
    assert admit(client, replace(scope, environment="other"), **args) == "rejected"
    assert admit(client, scope, **(args | {"environment_id":"77777777-7777-4777-8777-777777777777"})) == "rejected"
    assert admit(client, replace(scope, selected_key="llm:standard"), **args) == "rejected"
    assert pg.value("SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence") == "0"

    # Hold mutation and admission in one disposable transaction, then discard.
    # This verifies that the evidence must originate from the explicitly
    # persisted receipt and same independently observed record, not a guessed join.
    queries = (
        # A future observation must not even reserve the receipt's one admission slot.
        ("measured_at=clock_timestamp()+interval '1 day'", measured["id"]),
        ("metadata=metadata-'nexus_core_receipt_id'", actioned["id"]),
        ("metadata=jsonb_set(metadata,'{source_records,0,record_id}',to_jsonb('different'::text))", measured["id"]),
        ("metadata=jsonb_set(metadata,'{source_of_record_verified}','false'::jsonb)", measured["id"]),
        ("metadata=jsonb_set(metadata,'{counted_in_total}','false'::jsonb)", measured["id"]),
        ("metadata=metadata-'counted_in_total'", measured["id"]),
        ("metadata=jsonb_set(metadata,'{verification_state}',to_jsonb('VERIFIED FAILURE'::text))", measured["id"]),
        ("metadata=jsonb_set(metadata,'{recipe_key}',to_jsonb('other-recipe'::text))", measured["id"]),
        ("metadata=metadata-'recipe_key'", measured["id"]),
        ("metadata=jsonb_set(metadata,'{pack_id}',to_jsonb('other-pack'::text))", measured["id"]),
        ("metadata=metadata-'pack_id'", measured["id"]),
        ("metadata=metadata-'claim_key'", measured["id"]),
        ("metadata=jsonb_set(metadata,'{claim_key}',to_jsonb('different-claim'::text))", measured["id"]),
        ("metadata=metadata-'decision_key'", measured["id"]),
        ("metadata=jsonb_set(metadata,'{decision_key}',to_jsonb('different-decision'::text))", measured["id"]),
        # Dispatch authorization precedes the trusted ACTIONED record and is
        # not evidence that the source measurement already followed the write.
        ("measured_at=(SELECT created_at-interval '1 microsecond' FROM public.intelligence_outcome_events AS recorded "
         "WHERE recorded.id=(intelligence_outcome_events.metadata->>'verified_from_actioned_outcome_id')::uuid)",
         measured["id"]),
    )
    actioned_at = datetime.fromisoformat(actioned["created_at"])
    dispatched_at = datetime.fromisoformat(receipt["dispatch_committed_at"])
    assert actioned_at - dispatched_at > timedelta(microseconds=1)
    invalid_admissions = []
    for change, row_id in queries:
        with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
            with cx.cursor() as c:
                c.execute("UPDATE public.intelligence_outcome_events SET " + change + " WHERE id=%s", (row_id,))
                c.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
                c.execute("SELECT public.admit_nexus_verified_receipt_evidence(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                          (scope.org_id, env, scope.environment, scope.consumer, scope.policy_version,
                           scope.segment_key, scope.selected_key, receipt["id"], measured["id"]))
                observed = c.fetchone()[0]
                c.execute("SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence WHERE receipt_id=%s",
                          (receipt["id"],))
                queued = c.fetchone()[0]
                if observed != "rejected" or queued:
                    invalid_admissions.append((change, observed, queued))
            cx.rollback()
    assert not invalid_admissions, invalid_admissions
    # A removed recorder ownership row is not replaceable by ledger metadata.
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.transaction(force_rollback=True):
            removed = cx.execute(
                "DELETE FROM public.nexus_trusted_play_outcome_links WHERE receipt_id=%s AND actioned_id=%s",
                (receipt["id"], actioned["id"]),
            )
            assert removed.rowcount == 1
            cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            observed = cx.execute(
                "SELECT public.admit_nexus_verified_receipt_evidence(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (scope.org_id, env, scope.environment, scope.consumer, scope.policy_version,
                 scope.segment_key, scope.selected_key, receipt["id"], measured["id"]),
            ).fetchone()[0]
            assert observed == "rejected", observed
            assert cx.execute(
                "SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence WHERE receipt_id=%s",
                (receipt["id"],),
            ).fetchone()[0] == 0

    # Independently measured data is still not eligible if its enclosing run
    # is partial under the current learning contract. Exercise real SQL in a
    # rollback-only transaction so the original terminal outbox remains intact.
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.transaction(force_rollback=True):
            cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            cx.execute("UPDATE public.workflow_runs SET status='partial_success' WHERE id=%s AND org_id=%s",
                       (receipt["authority_run_id"], scope.org_id))
            ordered = (scope.org_id, env, scope.environment, scope.consumer, scope.policy_version,
                       scope.segment_key, scope.selected_key, receipt["id"])
            assert cx.execute("SELECT public.read_core_governed_decision_exact(%s,%s,%s,%s,%s,%s,%s,%s)",
                              ordered).fetchone()[0] is None
            assert cx.execute("SELECT public.admit_nexus_verified_receipt_evidence(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                              (*ordered, measured["id"])).fetchone()[0] == "rejected"
            assert cx.execute("SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence").fetchone()[0] == 0

    from tests.master_qa.nexus_relay_admission_proof import prove_admission_before_relay_ack
    await prove_admission_before_relay_ack(
        pg, org=scope.org_id, run_id=receipt["authority_run_id"],
        receipt_id=receipt["id"], measured_id=measured["id"],
    )
    results = await asyncio.gather(*(asyncio.to_thread(admit, client, scope, **args) for _ in range(2)))
    assert results == ["duplicate", "duplicate"], results
    assert pg.value("SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence") == "1"
    assert pg.value("SELECT decision_id::text FROM public.nexus_pending_verified_receipt_evidence") == original.decision_id
    assert pg.value(state) == before, "admission must not mutate planner weights or counts"




def prove_retention_does_not_reopen_receipt(pg, original, receipt, actioned, measured):
    """Remove only the child projection, then replay the exact retained Core receipt."""
    from psycopg.types.json import Jsonb

    scope = original.scope
    env = original.environment_id
    rid = receipt["id"]
    candidates = actioned["metadata"]["source_record_candidates"]
    recorded = "SELECT count(*) FROM public.nexus_trusted_play_outcome_links WHERE receipt_id=%s"
    pending = "SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence WHERE receipt_id=%s"
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.transaction(force_rollback=True):
            cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            assert cx.execute("DELETE FROM public.intelligence_outcome_events WHERE id=%s", (actioned["id"],)).rowcount == 1
            assert cx.execute(recorded, (rid,)).fetchone()[0] == 0
            new_actioned_id = cx.execute(
                "SELECT public.record_nexus_trusted_play_action(%s,%s,%s,%s,%s,%s)",
                (scope.org_id, env, scope.environment, rid, receipt["invoke_action"], Jsonb(candidates)),
            ).fetchone()[0]
            observed_action = (new_actioned_id is None, cx.execute(recorded, (rid,)).fetchone()[0])

        with cx.transaction(force_rollback=True):
            cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            assert cx.execute(pending, (rid,)).fetchone()[0] == 1
            (alternate_id,) = cx.execute(
                "SELECT id FROM public.intelligence_outcome_events "
                "WHERE org_id=%s AND metadata->>'verified_from_actioned_outcome_id'=%s "
                "AND metadata->>'metric_key'='mql' AND metadata->>'verification_state'='VERIFIED SUCCESS'",
                (scope.org_id, actioned["id"]),
            ).fetchone()
            assert str(alternate_id) != measured["id"]
            assert cx.execute("DELETE FROM public.intelligence_outcome_events WHERE id=%s", (measured["id"],)).rowcount == 1
            assert cx.execute(pending, (rid,)).fetchone()[0] == 0
            disposition = cx.execute(
                "SELECT public.admit_nexus_verified_receipt_evidence(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (scope.org_id, env, scope.environment, scope.consumer, scope.policy_version,
                 scope.segment_key, scope.selected_key, rid, alternate_id),
            ).fetchone()[0]
            observed_evidence = (disposition, cx.execute(pending, (rid,)).fetchone()[0])

        assert (observed_action, observed_evidence) == ((True, 0), ("conflict", 0)), (
            observed_action, observed_evidence,
        )
        with cx.transaction(force_rollback=True):
            for table in ("nexus_trusted_action_receipt_claims", "nexus_measured_evidence_receipt_claims"):
                assert cx.execute("SELECT count(*) FROM public." + table + " WHERE receipt_id=%s", (rid,)).fetchone()[0] == 1
            assert cx.execute("DELETE FROM public.write_invoke_idempotency WHERE id=%s", (rid,)).rowcount == 1
            for table in ("nexus_trusted_action_receipt_claims", "nexus_measured_evidence_receipt_claims"):
                assert cx.execute("SELECT count(*) FROM public." + table + " WHERE receipt_id=%s", (rid,)).fetchone()[0] == 0
            assert cx.execute(recorded, (rid,)).fetchone()[0] == 0
            assert cx.execute(pending, (rid,)).fetchone()[0] == 0


def seed_exact_consent(pg, original, handoff):
    """Fixture owner provisions a grant; the service cannot author one."""
    from datetime import timedelta
    from uuid import uuid4

    scope = original.scope
    grant_id = str(uuid4())
    current = datetime.now(timezone.utc)
    expiry = current + timedelta(minutes=10)
    grant = (grant_id, scope.org_id, original.environment_id, scope.consumer, scope.policy_version,
             scope.segment_key, current - timedelta(seconds=3), expiry, None)
    query = "SELECT public.register_nexus_consented_handoff(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    bind = (scope.org_id, original.environment_id, scope.environment, handoff["run_id"], handoff["step_row_id"],
            handoff["action_key"], original.decision_id, scope.consumer, scope.policy_version, scope.segment_key,
            scope.selected_key)
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.cursor() as c:
            c.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            c.execute(query, bind)
            assert c.fetchone()[0] == "unconsented"
            c.execute("INSERT INTO public.nexus_exact_learning_consent VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", grant)
            c.execute(query, bind)
            assert c.fetchone()[0] == "unconsented", "a grant after registration may not retrofit a pin"
            c.execute("SELECT count(*) FROM public.nexus_step_consent_pins")
            assert c.fetchone()[0] == 0
        cx.rollback()
        with cx.cursor() as c:
            c.execute("INSERT INTO public.nexus_exact_learning_consent VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", grant)
    return grant_id, expiry


def prove_exact_consent_gate(pg, original, receipt, grant_id, grant_expiry):
    from datetime import timedelta
    from uuid import uuid4

    from tests.db.pg_harness import MIGRATIONS

    scope = original.scope
    receipt_at = datetime.fromisoformat(receipt["dispatch_committed_at"])
    now = datetime.now(timezone.utc)
    query = "SELECT public.lock_nexus_learning_eligibility(%s,%s,%s,%s)"
    args = (scope.org_id, original.environment_id, scope.environment, receipt["id"])
    state = "SELECT jsonb_agg(to_jsonb(s) ORDER BY strategy_key)::text FROM public.nexus_scoped_llm_state s"
    before = pg.value(state)
    pg.psql((MIGRATIONS / "20261206203400_nexus_shadow_receipt_cohort.sql").read_text())
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.cursor() as c:
            c.execute("SET LOCAL request.jwt.claim.role = 'service_role'")

            def read(at_args=args):
                c.execute(query, at_args)
                return c.fetchone()[0]

            assert read() == grant_expiry

            cohort_query = "SELECT public.read_nexus_shadow_receipt_cohort(%s,%s,%s,%s,%s,%s,%s::uuid[],%s::uuid[])"
            def shadow(training=None, holdout=None, cutoff=None, policy=None, env_id=None):
                c.execute(cohort_query, (
                    scope.org_id, env_id or original.environment_id, scope.environment,
                    policy or scope.policy_version, scope.segment_key, cutoff or now,
                    training if training is not None else [receipt["id"]],
                    holdout if holdout is not None else [str(uuid4())],
                ))
                return c.fetchone()[0]
            single = shadow()
            assert single["eligible_count"] == 1
            assert set(single) == {"org_id", "environment_id", "policy_version", "segment_key",
                                   "eligible_count", "counts", "receipt_observations_sha256"}
            assert len(single["receipt_observations_sha256"]) == 64
            c.execute("SET LOCAL TIME ZONE 'Pacific/Honolulu'")
            assert shadow() == single, "identical observation proof must be independent of database time zone"
            c.execute("SAVEPOINT shadow_corrected_measurement")
            c.execute(
                "UPDATE public.intelligence_outcome_events m SET after_value=m.after_value+0.01 "
                "FROM public.nexus_pending_verified_receipt_evidence e "
                "WHERE e.receipt_id=%s AND m.id=e.measured_id", (receipt["id"],),
            )
            assert c.rowcount == 1
            corrected = shadow()
            assert corrected["counts"] == single["counts"]
            assert corrected["receipt_observations_sha256"] != single["receipt_observations_sha256"]
            c.execute("ROLLBACK TO SAVEPOINT shadow_corrected_measurement")
            c.execute("RELEASE SAVEPOINT shadow_corrected_measurement")
            assert shadow() == single
            score = next(x for x in single["counts"] if x["strategy_key"] == scope.selected_key)
            assert score["wins"] + score["losses"] == 1
            assert shadow(training=[receipt["id"], receipt["id"]]) is None
            assert shadow(holdout=[receipt["id"]]) is None
            assert shadow(training=[receipt["id"], str(uuid4())]) is None
            assert shadow(cutoff=receipt_at) is None
            assert shadow(policy="v-other") is None
            assert shadow(env_id=str(uuid4())) is None
            c.execute("SAVEPOINT shadow_revoked")
            c.execute("UPDATE public.nexus_exact_learning_consent SET revoked_at=%s WHERE grant_id=%s", (now, grant_id))
            assert shadow() is None
            c.execute("ROLLBACK TO SAVEPOINT shadow_revoked")
            c.execute("RELEASE SAVEPOINT shadow_revoked")
            c.execute("SET LOCAL request.jwt.claim.role = 'authenticated'")
            assert shadow() is None
            c.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            c.execute("SAVEPOINT model_log_deleted")
            c.execute("DELETE FROM public.model_calls WHERE id=%s", (original._observation.model_call_id,))
            assert read() is None, "a deleted provider log revokes the learning eligibility"
            c.execute("ROLLBACK TO SAVEPOINT model_log_deleted")
            c.execute("RELEASE SAVEPOINT model_log_deleted")
            assert read() == grant_expiry
            assert read((scope.org_id, str(uuid4()), *args[2:])) is None
            assert read((*args[:2], "other", *args[3:])) is None
            assert read((*args[:3], str(uuid4()))) is None
            for update, value in (
                ("org_id", str(uuid4())),
                ("policy_version", "other"),
                ("segment_key", "sales:other"),
                ("granted_at", receipt_at + timedelta(microseconds=1)),
                ("expires_at", now - timedelta(microseconds=1)),
                ("expires_at", grant_expiry + timedelta(hours=1)),
                ("granted_at", receipt_at - timedelta(days=1)),
                ("revoked_at", now),
            ):
                c.execute("SAVEPOINT negative_case")
                c.execute(f"UPDATE public.nexus_exact_learning_consent SET {update}=%s WHERE grant_id=%s",
                          (value, grant_id))
                assert read() is None, update
                c.execute("ROLLBACK TO SAVEPOINT negative_case")
                c.execute("RELEASE SAVEPOINT negative_case")
            c.execute("SAVEPOINT renewed_grant")
            c.execute("UPDATE public.nexus_exact_learning_consent SET revoked_at=%s WHERE grant_id=%s",
                      (now, grant_id))
            c.execute("INSERT INTO public.nexus_exact_learning_consent VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                      (str(uuid4()), scope.org_id, original.environment_id, scope.consumer, scope.policy_version,
                       scope.segment_key, now, now + timedelta(minutes=5), None))
            assert read() is None, "revocation cannot be bypassed by a new version"
            c.execute("ROLLBACK TO SAVEPOINT renewed_grant")
            c.execute("RELEASE SAVEPOINT renewed_grant")
            c.execute("SAVEPOINT old_pin")
            c.execute("UPDATE public.nexus_step_consent_pins SET grant_start_at=NULL, grant_end_at=NULL WHERE grant_id=%s",
                      (grant_id,))
            assert read() is None, "legacy pins cannot infer consent terms from a current grant"
            c.execute("ROLLBACK TO SAVEPOINT old_pin")
            c.execute("RELEASE SAVEPOINT old_pin")
            c.execute("SAVEPOINT no_pin")
            c.execute("DELETE FROM public.nexus_step_consent_pins WHERE grant_id=%s", (grant_id,))
            assert read() is None
            c.execute("ROLLBACK TO SAVEPOINT no_pin")
            c.execute("RELEASE SAVEPOINT no_pin")
            c.execute("DELETE FROM public.nexus_trusted_play_outcome_links WHERE receipt_id=%s", (receipt["id"],))
            assert read() is None
        cx.rollback()
    prove_consent_recheck_at_mutation(pg, args, grant_id)
    assert pg.value(state) == before
    for function in ("lock_nexus_learning_eligibility(uuid,uuid,text,uuid)",
                     "lock_nexus_learning_eligibility_against_grant(uuid,uuid,text,uuid,uuid)"):
        assert pg.value(
            f"SELECT has_function_privilege('service_role','public.{function}','EXECUTE')::text"
        ) == "false"
    assert pg.value(
        "SELECT has_function_privilege('authenticated',"
        "'public.record_nexus_trusted_play_action(uuid,uuid,text,uuid,text,jsonb)','EXECUTE')::text"
    ) == "false"
    assert pg.value(
        "SELECT has_table_privilege('service_role','public.nexus_exact_learning_consent','INSERT')::text"
    ) == "false"



def prove_consent_recheck_at_mutation(pg, args, grant_id):
    """Test the existing private guard at the point of a dummy local mutation."""
    from psycopg.errors import LockNotAvailable

    connect = dict(host=pg.host, port=pg.port, dbname="postgres", user="postgres")
    guard = "public.lock_nexus_learning_eligibility(%s,%s,%s,%s)"
    mutate = "INSERT INTO pg_temp.qa_learning_mutation SELECT %s WHERE " + guard + " IS NOT NULL RETURNING marker"
    with psycopg.connect(**connect) as cx:
        with cx.cursor() as c:
            c.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            c.execute("CREATE TEMP TABLE qa_learning_mutation(marker text PRIMARY KEY) ON COMMIT DROP")
            c.execute(mutate, ("allowed-in-control", *args))
            assert c.fetchall() == [("allowed-in-control",)]

            # A revocation transaction must not race past the guard's row lock.
            with psycopg.connect(**connect) as revoker:
                revoker.execute("SET LOCAL lock_timeout='100ms'")
                try:
                    revoker.execute(
                        "UPDATE public.nexus_exact_learning_consent SET revoked_at=clock_timestamp() WHERE grant_id=%s",
                        (grant_id,),
                    )
                except LockNotAvailable:
                    revoker.rollback()
                else:
                    raise AssertionError("pinned consent was not locked through the mutation")

            # A row lock cannot stop time. A cached positive precheck must not
            # authorize a write after expiry. Shorten the fixture grant only
            # inside this rolled-back transaction, after the real control.
            c.execute(
                "UPDATE public.nexus_exact_learning_consent "
                "SET expires_at=clock_timestamp()+interval '1 second' WHERE grant_id=%s RETURNING expires_at",
                (grant_id,),
            )
            expiry = c.fetchone()[0]
            # Simulate a genuinely short original grant, not an in-place
            # renewal. Only this rollback-only fixture can set both records.
            c.execute(
                "UPDATE public.nexus_step_consent_pins SET grant_end_at=%s WHERE grant_id=%s",
                (expiry, grant_id),
            )
            c.execute("SELECT " + guard, args)
            assert c.fetchone()[0] == expiry, "precheck must actually have passed"
            c.execute("SELECT pg_sleep(GREATEST(0, extract(epoch FROM (%s - clock_timestamp()))) + 0.02)", (expiry,))
            c.execute("SELECT clock_timestamp() > %s", (expiry,))
            assert c.fetchone()[0] is True
            c.execute(mutate, ("expired-after-precheck", *args))
            assert c.fetchall() == []
            c.execute("SELECT marker FROM pg_temp.qa_learning_mutation")
            assert c.fetchall() == [("allowed-in-control",)]
        cx.rollback()
