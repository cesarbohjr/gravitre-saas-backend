"""Offline evaluation adapters. No ingress, live data collection, or publisher."""
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any

from tests.master_qa.nexus_sales_benchmark import Case, Fact, Label, Usage, _time_is_known


@dataclass(frozen=True, slots=True)
class EvaluationScope:
    org_id: str
    environment_id: str
    environment: str


@dataclass(frozen=True, slots=True)
class ReviewedSnapshot:
    scope: EvaluationScope
    entity_key: str
    fact: Fact
    consented_from: datetime
    consent_expires_at: datetime
    revoked_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ObservedOutcome:
    scope: EvaluationScope
    measured_id: str
    entity_key: str
    metric: str
    observed_at: datetime
    available_at: datetime
    before: Decimal
    after: Decimal


@dataclass(frozen=True, slots=True)
class LabelReview:
    scope: EvaluationScope
    case_id: str
    measured_id: str
    metric: str
    verifier_id: str
    reviewed_at: datetime
    correct_options: tuple[str, ...]


def bind_case_to_snapshots(case: Case, scope: EvaluationScope,
                           snapshots: Mapping[str, ReviewedSnapshot], as_of: datetime) -> Case:
    """Resolve only refs from the trusted reviewed export, never submitted fact values."""
    if not _time_is_known(as_of) or not _time_is_known(case.decision_at) or as_of < case.decision_at:
        raise ValueError("invalid review or decision cutoff")
    trusted = []
    for hint in case.facts:
        row = snapshots.get(hint.source_ref)
        if (row is None or row.scope != scope or row.entity_key != case.entity_key
                or row.fact.source_ref != hint.source_ref):
            raise ValueError("snapshot does not match exact scope, entity, and version")
        times = (row.consented_from, row.consent_expires_at, row.fact.happened_at,
                 row.fact.made_available_at, row.fact.recorded_at)
        if (not all(map(_time_is_known, times)) or row.revoked_at is not None
                or not row.consented_from <= case.decision_at <= as_of < row.consent_expires_at
                or max(times[2:]) > case.decision_at):
            raise ValueError("snapshot is late or not consented")
        trusted.append(row.fact)
    if not trusted:
        raise ValueError("missing reviewed input")
    return replace(case, facts=tuple(trusted))


def read_verified_outcome(cx: Any, scope: EvaluationScope, *, receipt_id: str, measured_id: str,
                          decision_id: str, visible_at: datetime) -> ObservedOutcome | None:
    """Use the existing consent and receipt guard in a disposable transaction.

    The returned observation does not by itself name a correct recommendation.
    No SQL in this module is used for production reads or activation.
    """
    if not _time_is_known(visible_at):
        return None
    expiry, = cx.execute("SELECT public.lock_nexus_learning_eligibility(%s,%s,%s,%s)",
                         (scope.org_id, scope.environment_id, scope.environment, receipt_id)).fetchone()
    if expiry is None:
        return None
    row = cx.execute("""
        SELECT m.metadata#>>'{source_records,0,system}', m.entity_type, m.entity_id,
               m.metadata->>'metric_key', m.measured_at, greatest(e.admitted_at,m.measured_at,m.created_at),
               m.before_value, m.after_value
        FROM public.nexus_pending_verified_receipt_evidence e
        JOIN public.intelligence_outcome_events m ON m.id=e.measured_id AND m.org_id=e.org_id
        WHERE e.org_id=%s AND e.environment_id=%s AND e.receipt_id=%s AND e.measured_id=%s
          AND e.decision_id=%s AND greatest(e.admitted_at,m.measured_at,m.created_at)<=%s
          AND clock_timestamp()<%s
    """, (scope.org_id, scope.environment_id, receipt_id, measured_id, decision_id, visible_at, expiry)).fetchone()
    if row is None:
        return None
    system, kind, entity, metric, observed, available, before, after = row
    return ObservedOutcome(scope, measured_id, f"{system}:{kind}:{entity}", metric, observed, available, before, after)


def build_reviewed_label(case: Case, outcome: ObservedOutcome, review: LabelReview,
                         scope: EvaluationScope) -> Label:
    """Only a separate reviewed rubric can turn an observed metric into a label."""
    if (outcome.scope != scope or review.scope != scope or outcome.entity_key != case.entity_key
            or review.case_id != case.case_id or review.measured_id != outcome.measured_id
            or review.metric != outcome.metric or outcome.observed_at <= case.decision_at
            or not _time_is_known(review.reviewed_at) or review.reviewed_at < outcome.available_at
            or not review.correct_options or not set(review.correct_options) <= set(case.allowed_options)):
        raise ValueError("independent review does not match the admitted outcome")
    return Label(case.case_id, outcome.measured_id, review.verifier_id, outcome.observed_at, review.correct_options)


def read_logged_usage(cx: Any, scope: EvaluationScope, *, model_call_id: str,
                      decision_id: str) -> Usage | None:
    """Capture exactly one already-bound meter record, not a claim from an arm."""
    row = cx.execute("""
        SELECT c.input_tokens, c.output_tokens, c.cost_usd
        FROM public.model_calls c JOIN public.core_planner_step_handoffs h
          ON h.observed_model_call_id=c.id AND h.org_id=c.org_id
          AND h.environment_id=c.nexus_environment_id AND h.decision_id=c.nexus_decision_id
        WHERE c.id=%s AND h.org_id=%s AND h.environment_id=%s AND h.environment COLLATE "C"=%s
          AND h.decision_id=%s AND c.task_type='decision_reasoning'
          AND c.cache_hit IS FALSE AND c.used_fallback IS FALSE
          AND c.model_name COLLATE "C"=c.nexus_requested_model COLLATE "C"
    """, (model_call_id, scope.org_id, scope.environment_id, scope.environment, decision_id)).fetchone()
    if row is None:
        return None
    input_tokens, output_tokens, usd = row
    if (type(input_tokens) is not int or type(output_tokens) is not int or min(input_tokens, output_tokens) < 0
            or usd is None or not usd.is_finite() or usd < 0):
        return None
    # The canonical NUMERIC(10,6) column stores whole USD micros.
    return Usage(1, input_tokens + output_tokens, int(usd * 1_000_000))


def prove_joined_benchmark_evidence(pg, original, receipt, actioned, measured):
    """Run against Core's actual joined fixture, not invented consent/CRM result rows."""
    from datetime import timedelta
    from uuid import uuid4

    import psycopg

    scope = EvaluationScope(original.scope.org_id, original.environment_id, original.scope.environment)
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as cx:
        with cx.transaction(force_rollback=True):
            cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            now, = cx.execute("SELECT clock_timestamp()").fetchone()
            args = dict(receipt_id=receipt["id"], measured_id=measured["id"],
                        decision_id=original.decision_id, visible_at=now)
            outcome = read_verified_outcome(cx, scope, **args)
            assert outcome is not None and outcome.metric == "qualified_leads"
            assert outcome.entity_key == "hubspot:contact:" + receipt["result"]["data"]["id"]
            # Execute the factual value adapter's action/dispatch join against
            # the same separately measured Core receipt. These are not labels
            # for any alternative/unexecuted action.
            from tests.master_qa.nexus_sales_outcome_value import (
                LoggedAllocation, OutcomeValueProtocol, _verified_reward,
            )
            import pytest

            dispatch_at, = cx.execute(
                "SELECT dispatch_committed_at FROM public.write_invoke_idempotency WHERE id=%s",
                (receipt["id"],),
            ).fetchone()
            cutoff = dispatch_at - timedelta(microseconds=1)
            action_key = receipt["invoke_action"]
            case = Case("joined-factual-reward", outcome.entity_key, cutoff, "joined sales objective", (action_key,), ())
            allocation = LoggedAllocation(
                scope, case.case_id, case.entity_key, original.decision_id, action_key, cutoff, cutoff,
                ((action_key, 10000),), receipt["id"], measured["id"],
            )
            protocol = OutcomeValueProtocol("0" * 64, "qualified_leads", 1_000_000, 1000, 2)
            assert _verified_reward(cx, scope, case, allocation, protocol, now) == 1
            with pytest.raises(ValueError, match="logged action"):
                _verified_reward(cx, scope, case, replace(allocation, action_key="another.action"), protocol, now)
            print("NEXUS_FACTUAL_REWARD=verified_core_action_bound")
            meters = dict(model_call_id=original._observation.model_call_id, decision_id=original.decision_id)
            assert read_logged_usage(cx, scope, **meters) == Usage(1, 28, 0)
            for wrong in (replace(scope, org_id=str(uuid4())), replace(scope, environment_id=str(uuid4())),
                          replace(scope, environment="other")):
                assert read_verified_outcome(cx, wrong, **args) is None
                assert read_logged_usage(cx, wrong, **meters) is None
            assert read_verified_outcome(cx, scope, **(args | {"measured_id": actioned["id"]})) is None
            assert read_verified_outcome(cx, scope, **(args | {"visible_at": outcome.available_at -
                                                                timedelta(microseconds=1)})) is None
            assert read_verified_outcome(cx, scope, **(args | {"decision_id": str(uuid4())})) is None
            assert read_logged_usage(cx, scope, **(meters | {"decision_id": str(uuid4())})) is None
            assert read_logged_usage(cx, scope, **(meters | {"model_call_id": str(uuid4())})) is None

        with cx.transaction(force_rollback=True):
            cx.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
            cx.execute("""
                UPDATE public.nexus_exact_learning_consent SET revoked_at=clock_timestamp()
                WHERE org_id=%s AND environment_id=%s
            """, (scope.org_id, scope.environment_id))
            assert read_verified_outcome(cx, scope, **args) is None
    print("NEXUS_BENCHMARK_EVIDENCE=exact_scope_outcome_and_meter_verified")
