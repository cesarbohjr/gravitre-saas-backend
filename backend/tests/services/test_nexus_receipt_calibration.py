"""The receipt-based read only suggests a different constrained shadow choice."""
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.config import Settings
from app.services.model_selector import ModelSelector
from app.services.nexus_receipt_calibration import ShadowReceiptCohort, read_receipt_calibrated_choice
from app.services.nexus_scoped_llm_reader import CapturedScopedLLMControl, LLMReadScope

ORG = "10000000-0000-4000-8000-000000000010"
ENV = "20000000-0000-4000-8000-000000000010"
SCOPE = LLMReadScope(ENV, "synthetic", "v2")
TASK = {"department": "sales", "intent": "objective_review", "risk_level": "low"}
SEGMENT = "sales:objective_review"
CUTOFF = datetime(2026, 12, 1, tzinfo=UTC)


def cohort(n=60):
    return ShadowReceiptCohort(CUTOFF, CUTOFF + timedelta(days=1),
                               tuple(str(uuid.UUID(int=i + 100)) for i in range(n)),
                               (str(uuid.UUID(int=800)),))


def evidence(standard=(5, 25), reasoning=(29, 1), fast=(0, 0)):
    args = {"llm:standard": standard, "llm:reasoning": reasoning, "llm:fast": fast}
    return {"org_id": ORG, "environment_id": ENV, "policy_version": "v2", "segment_key": SEGMENT,
            "receipt_observations_sha256": "a" * 64,
            "eligible_count": sum(sum(v) for v in args.values()),
            "counts": [{"strategy_key": k, "wins": w, "losses": l} for k, (w, l) in args.items()]}


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["credible", "noisy", "tied", "weak_baseline", "missing", "bool", "wrong_scope",
                                      "missing_receipt_proof", "malformed_receipt_proof"])
async def test_exact_cohort_read_never_looks_at_holdout_labels(scenario):
    options = {
        "credible": evidence(),
        "noisy": evidence(standard=(15, 15), reasoning=(18, 12)),
        "tied": evidence(standard=(5, 25), reasoning=(29, 1), fast=(29, 1)),
        "weak_baseline": evidence(standard=(0, 10), reasoning=(48, 2)),
        "missing": None,
        "bool": evidence(),
        "wrong_scope": {**evidence(), "environment_id": ORG},
    }
    rows = options.get(scenario, evidence())
    if scenario == "missing_receipt_proof":
        rows.pop("receipt_observations_sha256")
    if scenario == "malformed_receipt_proof":
        rows["receipt_observations_sha256"] = "A" * 64
    if scenario == "bool":
        rows["counts"][1]["losses"] = True
    frozen = cohort(90 if scenario == "tied" else 60)
    getter = Mock(return_value=SimpleNamespace(execute=lambda: SimpleNamespace(data=rows)))
    result = await read_receipt_calibrated_choice(
        SimpleNamespace(rpc=getter), SCOPE, frozen, org_id=ORG, segment_key=SEGMENT, default="llm:standard",
    )
    assert result.strategy_key == ("llm:reasoning" if scenario == "credible" else "llm:standard")
    if scenario in {"missing_receipt_proof", "malformed_receipt_proof"}:
        assert result.reason == "ineligible_cohort" and result.evidence_sha256 is None
    [name, args] = getter.call_args.args
    assert name == "read_nexus_shadow_receipt_cohort"
    assert set(args["p_train"]) == set(frozen.train) and set(args["p_holdout"]) == set(frozen.holdout)
    assert "labels" not in args


@pytest.mark.asyncio
async def test_overlapping_receipts_and_production_scope_never_open_rpc():
    getter = Mock(side_effect=AssertionError("read outside the shadow contract"))
    nominal = cohort()
    for frozen, scope in [
        (replace(nominal, holdout=nominal.train[:1]), SCOPE),
        (replace(nominal, decision_at=nominal.cutoff), SCOPE),
        (nominal, replace(SCOPE, environment="production")),
    ]:
        result = await read_receipt_calibrated_choice(
            SimpleNamespace(rpc=getter), scope, frozen, org_id=ORG, segment_key=SEGMENT, default="llm:standard",
        )
        assert result.reason == "ineligible_cohort"
    getter.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("same_model", [False, True])
async def test_shadow_advances_concrete_canonical_selection_without_dispatch(monkeypatch, same_model):
    settings = Settings(openai_api_key="", anthropic_api_key="", gemini_api_key="", redis_url="",
                        domain_adaptive_learning_enabled=False)
    selector = ModelSelector(settings)
    selector._router = SimpleNamespace(
        route_for_sensitivity=lambda *_: "default-model",
        resolve_scoped_llm_tier=lambda _: "default-model" if same_model else "reasoning-model",
    )
    getter = Mock(return_value=SimpleNamespace(execute=lambda: SimpleNamespace(data=evidence())))
    monkeypatch.setattr("app.services.model_selector.get_supabase_client", lambda _: SimpleNamespace(rpc=getter))
    baseline_call = AsyncMock(return_value=({"llm_tier": "standard", "llm_model": "default-model"}, None))
    monkeypatch.setattr(selector, "select_scoped_llm_with_decision", baseline_call)

    frozen = replace(cohort(), control=CapturedScopedLLMControl(ORG, SCOPE, SEGMENT, CUTOFF, ()))
    got = await selector.review_scoped_llm_receipts(ORG, TASK, SCOPE, frozen)
    baseline_call.assert_not_awaited()
    assert got["baseline"]["llm_tier"] == "standard"
    assert got["baseline"]["llm_model"] == "default-model"
    assert got["model_only"]["llm_tier"] == "standard"
    assert got["candidate"]["llm_tier"] == ("standard" if same_model else "reasoning")
    assert got["reason"] == ("no_concrete_model_change" if same_model else "qualified_shadow_preference")
    assert got["observations"] == 60
    assert len(got["evidence_sha256"]) == 64
    assert set(got) == {"baseline", "candidate", "model_only", "reason", "observations", "evidence_sha256"}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["missing", "wrong_org", "late", "wrong_environment", "wrong_segment"])
async def test_shadow_requires_a_frozen_exact_control_before_any_read(monkeypatch, case):
    selector = ModelSelector(Settings(_env_file=None, domain_adaptive_learning_enabled=False))
    lookup = Mock(side_effect=AssertionError("shadow review must not read without a frozen control"))
    mutable = AsyncMock(side_effect=AssertionError("shadow review must not enter the planner decision lane"))
    monkeypatch.setattr("app.services.model_selector.get_supabase_client", lookup)
    monkeypatch.setattr(selector, "select_scoped_llm_with_decision", mutable)
    control = CapturedScopedLLMControl(ORG, SCOPE, SEGMENT, CUTOFF, ())
    variants = {
        "missing": None,
        "wrong_org": replace(control, org_id=ENV),
        "late": replace(control, captured_at=CUTOFF + timedelta(seconds=1)),
        "wrong_environment": replace(control, scope=replace(SCOPE, environment_id=ORG)),
        "wrong_segment": replace(control, segment_key="finance:objective_review"),
    }
    got = await selector.review_scoped_llm_receipts(ORG, TASK, SCOPE, replace(cohort(), control=variants[case]))
    assert got["reason"] == "ineligible_control_snapshot"
    assert got["observations"] == 0 and got["evidence_sha256"] is None
    assert got["model_only"] == got["baseline"] == got["candidate"]
    lookup.assert_not_called()
    mutable.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("concrete", ["standard-policy-model", None])
async def test_receipt_comparison_resolves_shared_policy_before_ablation(monkeypatch, concrete):
    selector = ModelSelector(Settings(_env_file=None, domain_adaptive_learning_enabled=False))
    selector._router = SimpleNamespace(
        route_for_sensitivity=lambda *_: "raw-fast-model",
        resolve_scoped_llm_tier={"standard": concrete, "reasoning": "receipt-model"}.get,
    )
    monkeypatch.setattr("app.services.domain_routing_policy.get_domain_profile",
                        lambda _: {"risk_tolerance": "low", "profile_id": "conservative"})
    from app.services.learning_strategy_keys import parse_segment_key

    classification = {**TASK, "latency_target": "tier_1", "domain": {
        "routing_active": True, "execution_type": "advisory",
    }}
    segment = parse_segment_key(classification)
    rpc = Mock(return_value=SimpleNamespace(execute=lambda: SimpleNamespace(data={**evidence(), "segment_key": segment})))
    client = Mock(return_value=SimpleNamespace(rpc=rpc))
    monkeypatch.setattr("app.services.model_selector.get_supabase_client", client)
    frozen = replace(cohort(), control=CapturedScopedLLMControl(ORG, SCOPE, segment, CUTOFF, ()))
    result = await selector.review_scoped_llm_receipts(ORG, classification, SCOPE, frozen)
    if concrete is None:
        assert result["reason"] == "control_model_unavailable"
        assert result["evidence_sha256"] is None and result["observations"] == 0
        assert result["model_only"] == result["baseline"] == result["candidate"]
        assert result["model_only"]["llm_tier"] == "fast"
        client.assert_not_called()
    else:
        assert result["model_only"]["llm_model"] == result["baseline"]["llm_model"] == concrete
        assert result["model_only"]["llm_tier"] == result["baseline"]["llm_tier"] == "standard"
        assert result["candidate"]["llm_model"] == "receipt-model"
        assert result["reason"] == "qualified_shadow_preference"
        rpc.assert_called_once()


@pytest.mark.asyncio
async def test_calibration_pin_binds_compared_tiers_across_matched_cases():
    frozen = cohort()
    rows = evidence()
    getter = Mock(return_value=SimpleNamespace(execute=lambda: SimpleNamespace(data=rows)))
    client = SimpleNamespace(rpc=getter)

    async def read(window, baseline="llm:standard"):
        return await read_receipt_calibrated_choice(
            client, SCOPE, window, org_id=ORG, segment_key=SEGMENT, default=baseline,
        )

    original = await read(frozen)
    later = await read(replace(frozen, decision_at=frozen.decision_at + timedelta(seconds=1)))
    other_baseline = await read(frozen, "llm:reasoning")
    equivalent = await read(replace(
        frozen,
        train=tuple(reversed(frozen.train)),
        decision_at=frozen.decision_at.astimezone(timezone(timedelta(hours=-8))),
    ))
    assert original.evidence_sha256
    assert later.evidence_sha256 == original.evidence_sha256
    assert other_baseline.evidence_sha256 and other_baseline.evidence_sha256 != original.evidence_sha256
    assert equivalent.evidence_sha256 == original.evidence_sha256


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_arm", ["current-nexus", "decision-genome"])
async def test_unavailable_concrete_choice_is_not_a_same_model_control(monkeypatch, missing_arm):
    selector = ModelSelector(Settings(_env_file=None, domain_adaptive_learning_enabled=False))
    selector._router = SimpleNamespace(
        route_for_sensitivity=lambda *_: "default-model",
        resolve_scoped_llm_tier=Mock(return_value=None),
    )
    current_rows = (
        (("llm:reasoning", 50, 0, 1.0), ("llm:standard", 1, 49, 1.0))
        if missing_arm == "current-nexus" else ()
    )
    frozen = replace(cohort(), control=CapturedScopedLLMControl(ORG, SCOPE, SEGMENT, CUTOFF, current_rows))
    rpc = Mock(return_value=SimpleNamespace(execute=lambda: SimpleNamespace(data=evidence())))
    lookup = Mock(return_value=SimpleNamespace(rpc=rpc))
    monkeypatch.setattr("app.services.model_selector.get_supabase_client", lookup)

    observed = await selector.review_scoped_llm_receipts(ORG, TASK, SCOPE, frozen)

    assert observed["baseline"] == observed["candidate"]
    assert observed["model_only"]["llm_model"] == observed["candidate"]["llm_model"] == "default-model"
    if missing_arm == "current-nexus":
        assert observed["reason"] == "control_model_unavailable"
        assert observed["evidence_sha256"] is None and observed["observations"] == 0
        lookup.assert_not_called()
    else:
        assert observed["reason"] == "candidate_model_unavailable"
        assert observed["observations"] == 60 and observed["evidence_sha256"]
        rpc.assert_called_once()
    selector._router.resolve_scoped_llm_tier.assert_called_once_with("reasoning")
