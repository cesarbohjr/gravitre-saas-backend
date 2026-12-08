"""Join receipt selection, actual model request, independent meter and frozen evaluation."""
import json
from contextlib import ExitStack
from datetime import timedelta
from dataclasses import asdict, replace
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
import psycopg
from openai import AsyncOpenAI

from app.config import Settings
from app.services import model_router
from app.services.decision_intelligence_service import _ScopedRecommendationAnswer
from app.services.model_selector import ModelSelector
from app.services.nexus_receipt_calibration import ShadowReceiptCohort
from app.services.nexus_scoped_llm_reader import LLMReadScope, capture_scoped_llm_control

from app.services.providers import openai_adapter
from tests.master_qa.nexus_receipt_holdout import ReceiptPolicyPin, assemble_receipt_holdout
from tests.master_qa.nexus_receipt_holdout_report import adjudicate_receipt_routes
from tests.master_qa.nexus_receipt_observed_runner import approved_wire_digest, collect_observed_receipt_answers
from tests.master_qa.nexus_sales_benchmark import Usage
from tests.master_qa.nexus_sales_reconciliation import MeterEntry, canonical_digest, cases_digest, labels_digest
from tests.master_qa.nexus_sales_transport import OfflineTransportObserver, wire_body_digest
from tests.master_qa.test_nexus_receipt_holdout import _signed, frozen_control
from tests.master_qa.test_nexus_sales_benchmark import LABELS
from tests.master_qa.test_nexus_sales_reconciliation import CASES, PLAN
from tests.services.test_nexus_receipt_calibration import ENV, ORG, SCOPE, TASK, cohort, evidence


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["matched", "model_substituted", "unmatched_inputs", "meter_missing", "wrong_manifest", "selection_evidence_changed",
                                        "answer_substituted", "malformed_provider_answer", "response_model_substituted",
                                        "nonterminal_answer", "common_prompt_drift", "common_token_drift", "unapproved_wire_commitment", "evidence_changed_after_dispatch"])
async def test_receipt_choices_reach_real_http_adapter_and_independent_meter(monkeypatch, scenario):
    await _rehearse(monkeypatch, scenario)


async def _rehearse(monkeypatch, scenario, *, native=None):
    org, env, scope = (ORG, ENV, SCOPE) if native is None else native.scope
    heldout, labels = (CASES, LABELS) if native is None else native.heldout
    settings = Settings(app_env="test", _env_file=None, openai_api_key="", anthropic_api_key="",
                        gemini_api_key="", redis_url="", ai_failover_enabled=False,
                        domain_adaptive_learning_enabled=False)
    router = model_router.ModelRouter(settings)
    router._adapters = {"openai": router._adapters["openai"]}
    selector = ModelSelector(settings)
    selector._router = router

    receipt_rows = evidence()

    class SyntheticReceiptClient:
        def rpc(self, name, args):
            assert args["p_org_id"] == org and args["p_environment_id"] == env
            assert args["p_environment"] == "synthetic"
            assert name == "read_nexus_shadow_receipt_cohort"
            rows = receipt_rows
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=rows))

    monkeypatch.setattr("app.services.model_selector.get_supabase_client", lambda _: SyntheticReceiptClient() if native is None else native.reader)
    for name in ("moderate_input", "moderate_output"):
        monkeypatch.setattr(model_router, name, AsyncMock())
    monkeypatch.setattr(openai_adapter, "asyncio", SimpleNamespace(sleep=AsyncMock()))
    monkeypatch.setattr(router, "_enforce_rate_and_budget", lambda *_: None)
    monkeypatch.setattr(router, "_log_model_call", AsyncMock(side_effect=lambda **_: str(uuid4())))
    monkeypatch.setattr(router, "_log_guardrail_event", AsyncMock())
    monkeypatch.setattr(router, "_attest_moderated_nexus_call", AsyncMock())
    frozen = (replace(cohort(), cutoff=PLAN.training_closed_at, decision_at=heldout[0].decision_at,
                      control=frozen_control()) if native is None else native.frozen)
    preview = await selector.review_scoped_llm_receipts(org, TASK, scope, frozen)
    choices = tuple((arm, preview[key]["llm_model"]) for arm, key in (
        ("model-only", "model_only"), ("current-nexus", "baseline"), ("decision-genome", "candidate"),
    ))
    if native is None:
        assert preview["reason"] == "qualified_shadow_preference"
        assert preview["baseline"]["llm_model"] != preview["candidate"]["llm_model"]
    else:
        assert preview["observations"] == 1 and preview["reason"] == "insufficient_baseline_support"
        assert preview["baseline"] == preview["candidate"]
    allowed = set(dict(choices).values())
    policy_checks = []

    def policy(request_org, model):
        assert request_org == org and model in allowed
        policy_checks.append(model)

    monkeypatch.setattr(router, "_assert_model_policy", policy)
    common = {"system": "Choose one authorized option using the provided facts.", "max_tokens": 96,
              "cache": False, "failover": False}
    def case_prompt(case):
        return json.dumps({"objective": case.objective, "allowed_options": case.allowed_options,
                           "facts": [fact.text for fact in case.facts]})

    registered = canonical_digest(common)
    approved_requests = {case.case_id: wire_body_digest({
        "messages": [*model_router._openai_system_messages(common["system"]),
                     {"role": "user", "content": model_router.fence_untrusted(model_router.redact_pii(case_prompt(case)))}],
        "max_completion_tokens": common["max_tokens"],
    }) for case in heldout}
    pin = ReceiptPolicyPin(scope.policy_version, "sales", frozen.train, frozen.holdout, preview["evidence_sha256"],
                           preview["observations"], approved_wire_digest(registered, approved_requests), 5_000_000_000, choices, frozen.control,
                           retain_baseline=() if native is None else ("insufficient_baseline_support",))
    plan = replace(PLAN, scope=replace(PLAN.scope, org_id=org, environment_id=env, environment="synthetic"),
                   training_closed_at=frozen.cutoff, inputs_sha256=cases_digest(heldout), labels_sha256=labels_digest(labels),
                   arm_pins=tuple(sorted(pin.arm_pins().items())), budget=Usage(2, 60, 40),
                   training_entities=PLAN.training_entities if native is None else native.training_entities,
                   training_source_refs=(*PLAN.training_source_refs, *pin.train_receipts))
    identity = dict(approved_manifest_digest=canonical_digest(asdict(plan)), observed_source_sha=plan.source_sha,
                    observed_runner_sha256=plan.runner_sha256)
    collection_args = dict(registered_runtime_sha256=registered, approved_requests=approved_requests)
    if scenario == "unapproved_wire_commitment":
        collection_args["approved_requests"] = {**approved_requests, heldout[0].case_id: "e" * 64}
    meter, attempts, prompts = [], {}, {}
    cases = {case.case_id: case for case in heldout}

    native_mutation = ExitStack()

    async def stub(req, attempt):
        key = attempt.invocation
        wire = json.loads(req.content)
        prompts.setdefault(key.case_id, set()).add(json.dumps(wire["messages"], sort_keys=True))
        if scenario == "evidence_changed_after_dispatch":
            if native is not None:
                if not attempts:
                    native_mutation.enter_context(native.revoke())
            else:
                receipt_rows["receipt_observations_sha256"] = "b" * 64
        assert cases[key.case_id].facts[0].text in json.dumps(wire)
        assert "crm:outcome" not in json.dumps(wire)
        count = attempts[key] = attempts.get(key, 0) + 1
        if key.arm == "model-only" and key.case_id == heldout[0].case_id and count == 1:
            if scenario != "meter_missing":
                meter.append(MeterEntry(key, attempt.attempt_id, "zero-" + attempt.attempt_id, 0, 0))
            return httpx.Response(429, json={"error": {"message": "synthetic retry"}}, headers={"retry-after": "0"})
        meter.append(MeterEntry(key, attempt.attempt_id, "meter-" + attempt.attempt_id, 28, 14))
        content = ('{"recommendation_id":"defer","recommendation_id":"defer"}'
                   if scenario == "malformed_provider_answer" else '{"recommendation_id":"defer"}')
        return httpx.Response(200, json={
            "id": attempt.attempt_id, "object": "chat.completion", "created": 0, "model": "other-fixture-model" if scenario == "response_model_substituted" else wire["model"],
            "choices": [{"index": 0, "message": {"role": "assistant",
                                                "content": content}, "finish_reason": "length" if scenario == "nonterminal_answer" else "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28},
        })

    observer = OfflineTransportObserver(stub)

    async def produce(case, choice, budget):
        assert budget == plan.budget
        selected = choice.model
        if scenario == "model_substituted" and choice.reason == "qualified_shadow_preference":
            selected = preview["baseline"]["llm_model"]
        prompt = case_prompt(case)
        if (scenario == "common_prompt_drift"
                or (scenario == "unmatched_inputs" and choice.reason == "qualified_shadow_preference")):
            prompt += " Extra synthetic evidence."
        result = await router.complete(model_router.TaskType.DECISION_REASONING, prompt, system_prompt=common["system"],
                                       response_format=_ScopedRecommendationAnswer, org_id=org,
                                       model_override=selected, use_cache=common["cache"], max_tokens=common["max_tokens"] + (1 if scenario == "common_token_drift" else 0))
        answer = result.parsed["recommendation_id"]
        if scenario == "answer_substituted" and choice.reason == "qualified_shadow_preference":
            answer = "qualify"
        return answer, 0.75

    async with httpx.AsyncClient(transport=observer.client_transport(), trust_env=False) as http:
        async with AsyncOpenAI(api_key="offline-fixture", base_url="https://benchmark.invalid/v1",
                               http_client=http, max_retries=0) as sdk:
            router._openai = sdk
            if scenario == "unapproved_wire_commitment":
                with pytest.raises(ValueError, match="wire commitments do not match"):
                    await collect_observed_receipt_answers(
                        plan, heldout, pin, **identity, selector=selector, **collection_args, observer=observer, produce=produce,
                    )
                assert not attempts and not policy_checks
                return
            if scenario == "wrong_manifest":
                with pytest.raises(ValueError, match="approved|frozen reviewed"):
                    await collect_observed_receipt_answers(
                        plan, heldout, pin, **(identity | {"approved_manifest_digest": "0" * 64}),
                        selector=selector, **collection_args, observer=observer, produce=produce,
                    )
                assert not attempts and not policy_checks
                return
            if scenario == "selection_evidence_changed":
                receipt_rows["receipt_observations_sha256"] = "b" * 64
                with pytest.raises(ValueError, match="observed receipt evidence differs"):
                    await collect_observed_receipt_answers(
                        plan, heldout, pin, **identity, selector=selector, **collection_args, observer=observer, produce=produce,
                    )
                assert not attempts and not policy_checks
                return
            if scenario == "evidence_changed_after_dispatch":
                with native_mutation, pytest.raises(ValueError, match="observed receipt evidence differs"):
                    await collect_observed_receipt_answers(
                        plan, heldout, pin, **identity, selector=selector, **collection_args, observer=observer, produce=produce,
                    )
                # Once the receipt changes (or actual consent is revoked), no
                # further arm may start. The completed arm is not released.
                assert len(attempts) == len(meter) == len(policy_checks) == 1
                assert {key.arm for key in attempts} == {"current-nexus"}
                return
            if scenario == "model_substituted":
                with pytest.raises(ValueError, match="observed HTTP model"):
                    await collect_observed_receipt_answers(
                        plan, heldout, pin, **identity, selector=selector, **collection_args, observer=observer, produce=produce,
                    )
                assert attempts and set(policy_checks) == {preview["baseline"]["llm_model"]}
                return
            if scenario in {"unmatched_inputs", "common_prompt_drift", "common_token_drift"}:
                with pytest.raises(ValueError, match="wire inputs"):
                    await collect_observed_receipt_answers(
                        plan, heldout, pin, **identity, selector=selector, **collection_args, observer=observer, produce=produce,
                    )
                if scenario == "unmatched_inputs":
                    assert len(meter) == 1 and {key.arm for key in attempts} == {"current-nexus"}
                else:
                    assert not attempts and not meter
                return
            if scenario in {"answer_substituted", "malformed_provider_answer",
                            "response_model_substituted", "nonterminal_answer"}:
                with pytest.raises(ValueError, match="terminal recommendation does not match"):
                    await collect_observed_receipt_answers(
                        plan, heldout, pin, **identity, selector=selector, **collection_args, observer=observer, produce=produce,
                    )
                assert attempts
                return
            observed = await collect_observed_receipt_answers(
                plan, heldout, pin, **identity, selector=selector, **collection_args, observer=observer, produce=produce,
            )
            if native is not None:
                attempts_before = dict(attempts)
                with native.revoke():
                    with pytest.raises(ValueError, match="observed receipt evidence differs"):
                        await collect_observed_receipt_answers(
                            plan, heldout, pin, **identity, selector=selector, **collection_args, observer=OfflineTransportObserver(stub),
                            produce=produce,
                        )
                assert attempts == attempts_before
    assert set(policy_checks) == allowed and all(len(messages) == 1 for messages in prompts.values())
    envelope = dict(selections=observed.selections, traces=observed.traces, answers=observed.answers,
                    attempt_models=observed.attempt_models, attempt_outcomes=observed.attempt_outcomes,
                    meter_entries=tuple(meter), blind_key=b"offline-independent-blinding",
                    request_fingerprints=observed.request_fingerprints)
    if scenario == "meter_missing":
        with pytest.raises(ValueError, match="no meter receipt"):
            assemble_receipt_holdout(plan, heldout, pin, **identity, **envelope)
        return
    run, _, _ = assemble_receipt_holdout(plan, heldout, pin, **identity, **envelope)
    rewritten = {key: "b" * 64 for key in observed.request_fingerprints}
    with pytest.raises(ValueError, match="custody receipt"):
        adjudicate_receipt_routes(plan, heldout, pin, labels, **identity,
                                  **(envelope | {"request_fingerprints": rewritten}), **_signed(plan, run, identity, labels=labels))
    custody = _signed(plan, run, identity, labels=labels)
    historical = adjudicate_receipt_routes(plan, heldout, pin, labels, **identity, **envelope, **custody)
    assert not historical.preregistered_wire_match_verified
    opening = dict(registered_runtime_sha256=registered, approved_requests=approved_requests)
    report = adjudicate_receipt_routes(plan, heldout, pin, labels, **identity, **envelope, **opening, **custody)
    assert report.preregistered_wire_match_verified
    # Equal fingerprints across arms and a valid signature do not prove the
    # observed requests were the ones approved before the holdout ran.
    if native is None:
        altered = envelope | {"request_fingerprints": rewritten}
        altered_run, _, _ = assemble_receipt_holdout(plan, heldout, pin, **identity, **altered)
        altered_custody = _signed(plan, altered_run, identity, labels=labels)
        with pytest.raises(ValueError, match="observed wire inputs differ"):
            adjudicate_receipt_routes(plan, heldout, pin, labels, **identity, **altered, **opening, **altered_custody)
        with pytest.raises(ValueError, match="approved manifest"):
            adjudicate_receipt_routes(plan, heldout, pin, labels, **identity, **envelope,
                                      **(opening | {"registered_runtime_sha256": "d" * 64}), **custody)
        with pytest.raises(ValueError, match="incomplete preregistered wire evidence"):
            adjudicate_receipt_routes(plan, heldout, pin, labels, **identity, **envelope,
                                      approved_requests=approved_requests, **custody)
    assert {disposition for disposition in observed.attempt_outcomes.values()} == {"retryable_failure", "completed"}
    assert sum(row.retries for row in report.arms) == 1
    assert len(report.arms) == 3 and all(row.correct == 1 for row in report.arms)
    assert all(row.tied == len(heldout) and row.improved == row.regressed == 0 for row in report.comparisons)
    if native is not None:
        assert all(next(group for group in row.breakdown if group.disposition == "policy_fallback").tied
                   == len(heldout) for row in report.comparisons)


async def prove_native_receipt_observed_holdout(pg, monkeypatch, original, receipt_id, grant_id):
    """Bridge the already-admitted original synthetic receipt to HTTP scoring."""
    from contextlib import contextmanager
    from tests.db.pg_harness import MIGRATIONS

    pg.psql((MIGRATIONS / "20261206203800_capture_nexus_scoped_control.sql").read_text())
    org, env = original.scope.org_id, original.environment_id
    scope = LLMReadScope(env, original.scope.environment, original.scope.policy_version)
    assert scope.environment == "synthetic"
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        # Separate positional parameter contracts for the two real SQL functions.
        endpoints = {
            "read_nexus_shadow_receipt_cohort": (
                ("p_org_id", "p_environment_id", "p_environment", "p_policy_version", "p_segment_key",
                 "p_cutoff", "p_train", "p_holdout"),
                "SELECT public.read_nexus_shadow_receipt_cohort(%s,%s,%s,%s,%s,%s,%s::uuid[],%s::uuid[])",
            ),
            "capture_nexus_scoped_llm_control": (
                ("p_org_id", "p_environment_id", "p_policy_version", "p_segment_key"),
                "SELECT public.capture_nexus_scoped_llm_control(%s,%s,%s,%s)",
            ),
        }
        cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")

        class ReceiptTransport:
            def rpc(self, name, params):
                columns, query = endpoints[name]
                assert set(params) == set(columns)

                def execute():
                    with cx.transaction(force_rollback=True):
                        cx.execute("SET LOCAL ROLE service_role")
                        return SimpleNamespace(data=cx.execute(query, tuple(params[k] for k in columns)).fetchone()[0])

                return SimpleNamespace(execute=execute)

        reader = ReceiptTransport()
        control = await capture_scoped_llm_control(reader, scope, org_id=org, segment_key=original.scope.segment_key)
        assert control is not None
        cutoff = cx.execute("SELECT clock_timestamp()").fetchone()[0]
        assert control.captured_at <= cutoff
        training_entity, = cx.execute(
            "SELECT m.entity_id FROM public.nexus_pending_verified_receipt_evidence e "
            "JOIN public.intelligence_outcome_events m ON m.id=e.measured_id AND m.org_id=e.org_id "
            "WHERE e.receipt_id=%s AND e.org_id=%s AND e.environment_id=%s", (receipt_id, org, env),
        ).fetchone()
        assert training_entity and training_entity not in {case.entity_key for case in CASES}
        offset = cutoff - PLAN.training_closed_at
        heldout = tuple(replace(case, decision_at=case.decision_at + offset, facts=tuple(
            replace(fact, happened_at=fact.happened_at + offset, made_available_at=fact.made_available_at + offset,
                    recorded_at=fact.recorded_at + offset)
            for fact in case.facts)) for case in CASES)
        labels = tuple(replace(label, observed_at=label.observed_at + offset) for label in LABELS)
        frozen = ShadowReceiptCohort(cutoff, heldout[0].decision_at, (receipt_id,),
                                     ("ffc5aa3b-02d7-458f-b60b-02eb0344b409",), control)

        @contextmanager
        def revoke():
            with cx.transaction(force_rollback=True):
                updated = cx.execute("UPDATE public.nexus_exact_learning_consent SET revoked_at=clock_timestamp() "
                                     "WHERE grant_id=%s", (grant_id,)).rowcount
                assert updated == 1
                yield

        native = SimpleNamespace(
            scope=(org, env, scope), heldout=(heldout, labels), frozen=frozen, reader=reader, revoke=revoke,
            training_entities=(training_entity,),
        )
        for scenario in ("matched", "evidence_changed_after_dispatch"):
            with monkeypatch.context() as patch:
                await _rehearse(patch, scenario, native=native)
