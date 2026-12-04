"""Chronological sales routing replay against one real joined fixture receipt.

The snapshot mutation and rewards are offline experiment inputs, not a live
publisher or a test of model-generated customer recommendations.
"""
from dataclasses import replace
from datetime import timedelta
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psycopg

from app.config import Settings
from app.services.intelligence_router import IntelligenceRouter
from app.services.model_selector import ModelSelector, apply_model_selection_policy
from app.services.nexus_scoped_llm_reader import LLMReadScope

_DATA = Path(__file__).parent / "fixtures/nexus_sales_holdout_v1.json"
_DATA_SHA = "e06b71599fc2a779b1fc7e4bfef7d1c38a5af21b6a5605c4c5023b5c55a77a4f"
_TASK = {"department": "sales", "intent": "objective_review", "risk_level": "low"}
_OTHER = "77777777-7777-4777-8777-777777777777"


def _apply(cx, *, org, env, label, receipt, cutoff):
    # Private production consent guard and admission timestamps; the mutation
    # below is fixture-only and rolled back. A dated CRM event is insufficient.
    return cx.execute("""
        WITH eligible AS MATERIALIZED (
            SELECT e.*, m.measured_at, m.created_at
            FROM public.nexus_pending_verified_receipt_evidence e
            JOIN public.intelligence_outcome_events m ON m.id=e.measured_id AND m.org_id=e.org_id
            WHERE e.org_id=%s AND e.environment_id=%s AND e.receipt_id=%s
              AND greatest(e.admitted_at,m.measured_at,m.created_at) <= %s
              AND public.lock_nexus_learning_eligibility(e.org_id,e.environment_id,%s,e.receipt_id) IS NOT NULL
        ), once AS (
            INSERT INTO qa_holdout_applied (receipt_id)
            SELECT receipt_id FROM eligible ON CONFLICT DO NOTHING RETURNING receipt_id
        )
        UPDATE public.nexus_scoped_llm_state s SET weight=least(2,s.weight*1.05)
          FROM eligible e JOIN once o USING (receipt_id)
         WHERE s.environment_id=e.environment_id AND s.consumer=e.consumer
           AND s.policy_version=e.policy_version AND s.segment_key=e.segment_key
           AND s.strategy_key=e.selected_key
         RETURNING s.strategy_key
    """, (org, env, receipt, cutoff, label)).fetchall()


async def prove_sales_routing_holdout(pg, monkeypatch, original, receipt, measured):
    data = _DATA.read_bytes()
    assert hashlib.sha256(data).hexdigest() == _DATA_SHA
    fixture = json.loads(data)
    cases = fixture["cases"]
    scope = original.scope
    org, env, label = scope.org_id, original.environment_id, scope.environment
    assert fixture["scope"] == scope.segment_key and scope.selected_key == "llm:reasoning"
    assert [x["minutes_after_admission"] for x in cases] == [1, 2, 3, 4]
    assert len({x["case_id"] for x in cases}) == len(cases)
    settings = Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
                        domain_adaptive_learning_enabled=False)

    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.transaction(force_rollback=True), monkeypatch.context() as patch:
            cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            cx.execute("CREATE TEMP TABLE qa_holdout_applied (receipt_id uuid PRIMARY KEY)")
            admitted, measured_at, recorded_at = cx.execute("""
                SELECT e.admitted_at, m.measured_at, m.created_at
                FROM public.nexus_pending_verified_receipt_evidence e
                JOIN public.intelligence_outcome_events m ON m.id=e.measured_id AND m.org_id=e.org_id
                WHERE e.receipt_id=%s AND m.id=%s
            """, (receipt["id"], measured["id"])).fetchone()
            visible = max(admitted, measured_at, recorded_at)
            past = admitted - timedelta(microseconds=1)
            assert measured_at <= past and recorded_at <= past < admitted

            # Snapshot of the pre-learning policy used on the held-out cohort.
            # The exploratory governed fast action was selected earlier, with a
            # separate initial prior, by the real scoped selector.
            cx.execute("UPDATE public.nexus_scoped_llm_state SET weight=1 WHERE environment_id=%s", (env,))

            class ExactReader:
                def rpc(self, name, params):
                    assert name == "read_nexus_scoped_llm_state"
                    cols = ("p_org_id", "p_environment_id", "p_environment", "p_consumer",
                            "p_policy_version", "p_segment_key")

                    def execute():
                        rows, = cx.execute("SELECT public.read_nexus_scoped_llm_state(%s,%s,%s,%s,%s,%s)",
                                           tuple(params[k] for k in cols)).fetchone()
                        return SimpleNamespace(data=rows)

                    return SimpleNamespace(execute=execute)

            class FrozenLedger:
                async def choose_preferred_strategy(self, _org_id, default_key, _candidates, **kwargs):
                    # No outcome from this replay can change the control arm.
                    return {"selected_key": default_key, "reason": "frozen_fixture_control"}

            patch.setattr("app.services.model_selector.get_supabase_client", lambda _: ExactReader())
            patch.setattr("app.services.model_selector.get_strategy_performance_ledger", lambda _: FrozenLedger())
            patch.setattr("app.services.meta_learning_service.get_meta_learning_service",
                          lambda _: SimpleNamespace(is_enabled=lambda: False))
            patch.setattr("app.services.intelligence_overview_policy.load_overview_policy", lambda *_: {})
            patch.setattr("app.services.org_learning_profile_service.get_org_learning_profile_service",
                          lambda _: SimpleNamespace(load_profile=AsyncMock(return_value={})))
            selector = ModelSelector(settings)
            router = IntelligenceRouter.__new__(IntelligenceRouter)
            router.settings, router._model_selector = settings, selector
            scoped = LLMReadScope(env, label, scope.policy_version)

            async def decide(use_scope=scoped, at_org=org):
                answer, _ = await router._select_model_and_overview(at_org, dict(_TASK), scoped_llm=use_scope)
                return answer["llm_tier"]

            kwargs = dict(org=org, env=env, label=label, receipt=receipt["id"])
            before = await decide()
            assert before == "standard"
            assert _apply(cx, **kwargs, cutoff=past) == [] and await decide() == before
            assert _apply(cx, **(kwargs | {"org": _OTHER}), cutoff=visible) == []
            assert await decide(at_org=_OTHER) == "standard"
            assert await decide(replace(scoped, environment="other")) == "standard"
            # Independent rows from the true governed write exist, but these
            # changed conditions must never cause a planner-state mutation.
            with cx.transaction(force_rollback=True):
                cx.execute("""
                    UPDATE public.nexus_exact_learning_consent SET revoked_at=clock_timestamp()
                    WHERE grant_id=(SELECT grant_id FROM public.nexus_step_consent_pins WHERE step_row_id=(
                        SELECT step_row_id FROM public.core_governed_decision_links WHERE receipt_id=%s))
                """, (receipt["id"],))
                assert _apply(cx, **kwargs, cutoff=visible) == [] and await decide() == before
            with cx.transaction(force_rollback=True):
                cx.execute("UPDATE public.workflow_runs SET status='partial_success' WHERE id=%s AND org_id=%s",
                           (receipt["authority_run_id"], org))
                assert _apply(cx, **kwargs, cutoff=visible) == [] and await decide() == before

            selected_model, _ = await router._select_model_and_overview(org, dict(_TASK), scoped_llm=scoped)
            baseline_concrete = selected_model["llm_model"]
            model_control, current_control, genome = [], [], []
            for case in cases:
                cutoff = visible + timedelta(minutes=case["minutes_after_admission"])
                applied = _apply(cx, **kwargs, cutoff=cutoff)
                assert applied == ([("llm:reasoning",)] if not genome else [])
                # No evaluation reward, case ID, or business-outcome label is
                # given to any planner arm. This tests one unchanged task cohort.
                model_control.append(apply_model_selection_policy(
                    selector._llm_selection(_TASK["intent"], dict(_TASK)), _TASK)["llm_tier"])
                current_control.append(await decide(use_scope=None))
                proposed, _ = await router._select_model_and_overview(org, dict(_TASK), scoped_llm=scoped)
                assert proposed["llm_model"] != baseline_concrete
                assert proposed["llm_model"] == selector._router.resolve_scoped_llm_tier(proposed["llm_tier"])
                genome.append(proposed["llm_tier"])
            assert genome == ["reasoning"] * len(cases)
            assert model_control == current_control == ["standard"] * len(cases)
            assert cx.execute("SELECT count(*) FROM qa_holdout_applied").fetchone()[0] == 1
            def score(choices):
                return sum(case["reward"][tier] for case, tier in zip(cases, choices, strict=True))
            scores = dict(model_default=score(model_control), current_nexus_control=score(current_control),
                          scoped_genome=score(genome), cases=len(cases))
            assert scores == dict(model_default=2, current_nexus_control=2, scoped_genome=2, cases=4)
            print("NEXUS_SALES_ROUTING_SYNTHETIC=" + json.dumps(scores, sort_keys=True))
