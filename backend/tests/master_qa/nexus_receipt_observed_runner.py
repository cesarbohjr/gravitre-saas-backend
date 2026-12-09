"""Synthetic-only receipt rehearsal adapter for the existing HTTP observer."""
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
import re

from app.services.model_selector import ModelSelector
from tests.master_qa.nexus_receipt_holdout import ReceiptPolicyPin, RouteChoice, select_frozen_receipt_routes
from tests.master_qa.nexus_sales_benchmark import Case, Usage
from tests.master_qa.nexus_sales_reconciliation import FrozenCohort, Invocation, Trace, canonical_digest
from tests.master_qa.nexus_sales_transport import OfflineTransportObserver


@dataclass(frozen=True, slots=True)
class ObservedReceiptAnswers:
    selections: dict[Invocation, RouteChoice]
    traces: tuple[Trace, ...]
    answers: dict[Invocation, tuple[str | None, float]]
    attempt_models: dict[str, str]
    attempt_outcomes: dict[str, str]
    request_fingerprints: dict[str, str]


def approved_wire_digest(runtime_sha256: str, requests_by_case: Mapping[str, str]) -> str:
    """Commit an independently prepared model-free wire body for each held-out case."""
    if (type(runtime_sha256) is not str or not re.fullmatch(r"[0-9a-f]{64}", runtime_sha256)
            or not requests_by_case
            or any(type(key) is not str or not key or type(value) is not str
                   or not re.fullmatch(r"[0-9a-f]{64}", value) for key, value in requests_by_case.items())):
        raise ValueError("invalid approved wire commitments")
    return canonical_digest({"domain": "gravitre.nexus.synthetic-wire-plan.v1",
                             "runtime_sha256": runtime_sha256, "requests_by_case": dict(requests_by_case)})


async def collect_observed_receipt_answers(
    plan: FrozenCohort, cases: tuple[Case, ...], pin: ReceiptPolicyPin, *,
    approved_manifest_digest: str, observed_source_sha: str, observed_runner_sha256: str,
    selector: ModelSelector, observer: OfflineTransportObserver,
    registered_runtime_sha256: str, approved_requests: Mapping[str, str],
    produce: Callable[[Case, RouteChoice, Usage], Awaitable[tuple[str | None, float]]],
) -> ObservedReceiptAnswers:
    """Run matched synthetic adapters before label release. The meter stays independent.

    Results are taken from the observer of each adapter, not an executor's
    claimed model, attempt count or status. The final comparison still has to
    match the independent meter, budget, terminal answer and custody receipts.
    """
    requests = dict(approved_requests)
    if (set(requests) != {case.case_id for case in cases}
            or approved_wire_digest(registered_runtime_sha256, requests) != pin.common_runtime_sha256):
        raise ValueError("wire commitments do not match the approved manifest")
    async def read_frozen_routes() -> dict[Invocation, RouteChoice]:
        return await select_frozen_receipt_routes(
            selector, plan, cases, pin, approved_manifest_digest=approved_manifest_digest,
            observed_source_sha=observed_source_sha, observed_runner_sha256=observed_runner_sha256,
        )

    selected = await read_frozen_routes()

    async def require_unchanged_routes() -> None:
        if await read_frozen_routes() != selected:
            raise ValueError("receipt routes changed while collecting the observed comparison")

    pins = dict(plan.arm_pins)
    traces, answers, attempts, outcomes, bodies = [], {}, {}, {}, {}
    for case in sorted(cases, key=lambda c: (c.decision_at, c.case_id)):
        case_body = None
        for arm in sorted(pins):
            # Initial selection authorizes only the first invocation. Check
            # custody again before starting any later arm or case.
            if traces:
                await require_unchanged_routes()
            key = Invocation(plan.run_id, plan.scope, case.case_id, arm)
            choice = selected[key]
            answers[key] = await observer.observe_answer(
                key, pins[arm], lambda: produce(case, choice, plan.budget), require_wire_recommendation=True,
                expected_request_sha256=requests[case.case_id],
            )
            trace = observer.trace(key, pins[arm])
            models, states = observer.receipt_attempt_evidence(key)
            if not trace.complete or not models or any(model != choice.model for model in models.values()):
                raise ValueError("observed HTTP model differs from the frozen route or was not requested")
            if set(models).intersection(attempts):
                raise ValueError("observed attempt was reused")
            fingerprints = observer.request_fingerprints(key)
            unique = set(fingerprints.values())
            if set(fingerprints) != set(models) or len(unique) != 1 or (
                case_body is not None and case_body not in unique
            ):
                raise ValueError("wire inputs or settings differ across arms or retries")
            case_body = next(iter(unique))
            bodies.update(fingerprints)
            traces.append(trace)
            attempts.update(models)
            outcomes.update(states)
    # Evidence can change or consent can be withdrawn while the observer
    # collects results. Re-read the same frozen receipt set before releasing
    # a comparison envelope; never switch models or re-label completed attempts.
    await require_unchanged_routes()
    return ObservedReceiptAnswers(selected, tuple(traces), answers, attempts, outcomes, bodies)
