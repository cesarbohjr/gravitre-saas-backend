"""HTTP-level attempt observation for the offline sales benchmark rehearsal."""
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import count
import json
from time import monotonic_ns

import asyncio
import httpx

from tests.master_qa.nexus_sales_reconciliation import Invocation, Trace, canonical_digest, observed_answer_digest


@dataclass(slots=True)
class Attempt:
    invocation: Invocation
    attempt_id: str
    model: str
    request_sha256: str
    state: str = "pending"
    recommendation_sha256: str | None = None


def _unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("ambiguous JSON field")
        result[name] = value
    return result


def _terminal_recommendation_digest(response: httpx.Response, requested_model: str) -> str | None:
    """Retain only a commitment, never raw provider response content."""
    try:
        payload = json.loads(response.content, object_pairs_hook=_unique_object)
        choices = payload["choices"]
        if payload["model"] != requested_model or not isinstance(choices, list) or len(choices) != 1:
            return None
        choice = choices[0]
        if (choice["finish_reason"] != "stop" or choice["message"]["role"] != "assistant"
                or choice["message"].get("refusal") or choice["message"].get("tool_calls")):
            return None
        answer = json.loads(choice["message"]["content"], object_pairs_hook=_unique_object)
        recommendation = answer["recommendation_id"]
        if (set(answer) != {"recommendation_id"} or type(recommendation) is not str
                or not 1 <= len(recommendation) <= 120 or recommendation.strip() != recommendation):
            return None
    except (KeyError, TypeError, ValueError, httpx.ResponseNotRead):
        return None
    return canonical_digest({"domain": "gravitre.nexus.synthetic-wire-recommendation.v1",
                             "recommendation_id": recommendation})


def wire_body_digest(body: dict) -> str:
    return canonical_digest({"domain": "gravitre.nexus.synthetic-matched-request.v1", "body": body})


class OfflineTransportObserver:
    """Wrap a local stub, never a live HTTP transport.

    Only the fixture executor opens invocation scopes. The mock provider keeps
    its own meter receipts; this observer records attempts, not costs.
    """
    def __init__(self, stub: Callable):
        self.stub = stub
        self._ordinal = count(1)
        self._invocation: ContextVar[Invocation | None] = ContextVar("offline_benchmark_invocation", default=None)
        self._attempts: dict[Invocation, list[Attempt]] = {}
        self._sealed: set[Invocation] = set()
        self._answers: dict[Invocation, tuple[str, str, int]] = {}
        self._expected_requests: dict[Invocation, str] = {}
        self._rejected_requests: set[Invocation] = set()

    @contextmanager
    def observe(self, invocation: Invocation) -> Iterator[None]:
        if self._invocation.get() is not None or invocation in self._attempts:
            raise ValueError("invocation is already open or recorded")
        self._attempts[invocation] = []
        token = self._invocation.set(invocation)
        try:
            yield
        finally:
            self._invocation.reset(token)
            self._sealed.add(invocation)

    async def observe_answer(
        self, invocation: Invocation, arm_pin: str, produce: Callable[[], Awaitable[tuple[str | None, float]]],
        *, require_wire_recommendation: bool = False, expected_request_sha256: str | None = None,
    ) -> tuple[str | None, float]:
        """Seal only an actual terminal output, before the caller can export it."""
        with self.observe(invocation):
            if expected_request_sha256 is not None:
                self._expected_requests[invocation] = expected_request_sha256
            started = monotonic_ns()
            try:
                answer = await produce()
            except Exception as exc:
                if invocation in self._rejected_requests:
                    raise ValueError("wire inputs or settings differ from the approved manifest") from exc
                raise
            if invocation in self._rejected_requests:
                raise ValueError("wire inputs or settings differ from the approved manifest")
            elapsed = monotonic_ns() - started
            if require_wire_recommendation:
                items = self._attempts[invocation]
                terminal = items[-1] if items else None
                if terminal is not None and terminal.state.startswith("http-2"):
                    selected = canonical_digest({"domain": "gravitre.nexus.synthetic-wire-recommendation.v1",
                                                 "recommendation_id": answer[0]})
                    if terminal.recommendation_sha256 != selected:
                        raise ValueError("terminal recommendation does not match the observed HTTP response")
                elif terminal is None or answer != (None, 0):
                    raise ValueError("terminal recommendation does not match the observed HTTP response")
            commitment = observed_answer_digest(invocation, arm_pin, answer)
            if elapsed <= 0:
                raise ValueError("invalid observed execution time")
            self._answers[invocation] = (arm_pin, commitment, elapsed)
        return answer

    async def handle(self, request: httpx.Request) -> httpx.Response:
        key = self._invocation.get()
        if (key is None or key in self._sealed or request.url.scheme != "https"
                or request.url.host != "benchmark.invalid" or request.method != "POST"
                or request.url.path != "/v1/chat/completions"):
            raise ValueError("unscoped or unexpected offline HTTP attempt")
        try:
            body = json.loads(request.content, object_pairs_hook=_unique_object)
            if not isinstance(body, dict):
                raise ValueError
            model = body.pop("model")
            if type(model) is not str or not model or model.strip() != model:
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            if key in self._expected_requests:
                return self._reject_unapproved_body(key)
            raise ValueError("offline attempt has no concrete request model") from exc
        fingerprint = wire_body_digest(body)
        if key in self._expected_requests and (
            key in self._rejected_requests or self._expected_requests[key] != fingerprint
        ):
            return self._reject_unapproved_body(key)
        attempt = Attempt(key, f"offline-request-{next(self._ordinal)}", model, fingerprint)
        self._attempts[key].append(attempt)
        try:
            response = await self.stub(request, attempt)
        except asyncio.CancelledError:
            attempt.state = "cancelled"
            raise
        except httpx.TransportError:
            attempt.state = "transport-error"
            raise
        attempt.state = f"http-{response.status_code}"
        if 200 <= response.status_code < 300:
            attempt.recommendation_sha256 = _terminal_recommendation_digest(response, model)
        return response

    def _reject_unapproved_body(self, invocation: Invocation) -> httpx.Response:
        self._rejected_requests.add(invocation)
        # A deterministic, nonretryable local rejection. The fixture provider
        # and its independent meter never see this request.
        return httpx.Response(400, json={"error": {"message": "offline request differs from approved input"}})

    def client_transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def trace(self, invocation: Invocation, arm_pin: str) -> Trace:
        items = self._attempts[invocation]
        answer = self._answers.get(invocation)
        if answer is not None and answer[0] != arm_pin:
            raise ValueError("observed answer belongs to another arm configuration")
        return Trace(invocation, arm_pin, tuple(a.attempt_id for a in items),
                     invocation in self._sealed and all(a.state != "pending" for a in items),
                     elapsed_ns=answer[2] if answer else None, answer_sha256=answer[1] if answer else None)

    def states(self, invocation: Invocation) -> tuple[str, ...]:
        return tuple(a.state for a in self._attempts[invocation])


    def receipt_attempt_evidence(self, invocation: Invocation) -> tuple[dict[str, str], dict[str, str]]:
        """Export actual HTTP-request model and terminal status for a sealed answer.

        Status is not billing or business evidence. The independent meter and
        answer observers must still reconcile every attempt and the terminal output.
        """
        if invocation not in self._sealed or invocation not in self._answers:
            raise ValueError("cannot export attempts without a sealed terminal output")
        models, outcomes = {}, {}
        for attempt in self._attempts[invocation]:
            state = attempt.state
            if state == "transport-error":
                outcome = "retryable_failure"
            elif state.startswith("http-"):
                code = int(state[5:])
                if 200 <= code < 300:
                    outcome = "completed"
                elif code in {408, 429} or 500 <= code < 600:
                    outcome = "retryable_failure"
                elif 400 <= code < 500:
                    outcome = "terminal_failure"
                else:
                    raise ValueError("unexpected HTTP status in sealed evidence")
            else:
                raise ValueError("cannot export incomplete or cancelled attempt")
            models[attempt.attempt_id] = attempt.model
            outcomes[attempt.attempt_id] = outcome
        return models, outcomes


    def request_fingerprints(self, invocation: Invocation) -> dict[str, str]:
        """Seal comparable wire payloads without storing their raw content."""
        if invocation not in self._sealed or invocation not in self._answers:
            raise ValueError("cannot export request fingerprints without a sealed terminal output")
        return {attempt.attempt_id: attempt.request_sha256 for attempt in self._attempts[invocation]}
