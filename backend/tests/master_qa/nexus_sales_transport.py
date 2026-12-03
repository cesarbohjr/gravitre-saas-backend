"""HTTP-level attempt observation for the offline sales benchmark rehearsal."""
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import count

import asyncio
import httpx

from tests.master_qa.nexus_sales_reconciliation import Invocation, Trace


@dataclass(slots=True)
class Attempt:
    invocation: Invocation
    attempt_id: str
    state: str = "pending"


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

    async def handle(self, request: httpx.Request) -> httpx.Response:
        key = self._invocation.get()
        if (key is None or key in self._sealed or request.url.scheme != "https"
                or request.url.host != "benchmark.invalid" or request.method != "POST"
                or request.url.path != "/v1/chat/completions"):
            raise ValueError("unscoped or unexpected offline HTTP attempt")
        attempt = Attempt(key, f"offline-request-{next(self._ordinal)}")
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
        return response

    def client_transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def trace(self, invocation: Invocation, arm_pin: str) -> Trace:
        items = self._attempts[invocation]
        return Trace(invocation, arm_pin, tuple(a.attempt_id for a in items),
                     invocation in self._sealed and all(a.state != "pending" for a in items))

    def states(self, invocation: Invocation) -> tuple[str, ...]:
        return tuple(a.state for a in self._attempts[invocation])
