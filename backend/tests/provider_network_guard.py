"""Refuse any request to a model or voice provider from the test suite.

A test that reaches a real provider can be billed: the cloud environment's proxy
adds a real key to every request for ``api.openai.com``, so the dummy test key
is replaced in flight. The guard refuses the request on the client side, before a
connection is opened, whether or not a proxy is configured.

Covered: httpx (the OpenAI, Anthropic and google-genai SDKs; the check runs in the
httpcore connection pool, so it applies with and without a proxy), requests and
urllib3, websockets, gRPC channels (google.generativeai), and DNS lookups for
anything that connects directly.

There is no opt-out. A test that needs a provider stubs the call. A live provider
test needs the founder's approval for that specific test.
"""

from __future__ import annotations

import json
import os
import socket
from contextlib import ExitStack
from typing import Any
from unittest.mock import patch
from urllib.parse import urlsplit

# Exact host, or any subdomain of it.
PROVIDER_HOSTS: tuple[str, ...] = (
    # Language and embedding models.
    "api.openai.com",
    "openai.azure.com",
    "api.anthropic.com",
    "generativelanguage.googleapis.com",
    "aiplatform.googleapis.com",
    "api.cohere.com",
    "api.cohere.ai",
    "api.voyageai.com",
    "api.mistral.ai",
    "api.groq.com",
    "api.together.xyz",
    "api.fireworks.ai",
    "api.perplexity.ai",
    "api-inference.huggingface.co",
    # Voice.
    "api.deepgram.com",
    "api.elevenlabs.io",
    "api.cartesia.ai",
    "api.assemblyai.com",
)


class ProviderCallBlocked(RuntimeError):
    """A test tried to reach a model or voice provider."""

    def __init__(self, host: str, via: str) -> None:
        super().__init__(
            f"Blocked a request to provider host {host!r} from the test suite (via {via}). "
            "Stub the provider call; tests must not reach live providers."
        )
        self.host = host
        self.via = via


def _host_of(value: Any) -> str:
    if isinstance(value, bytes):
        value = value.decode("ascii", "ignore")
    text = str(value or "").strip().lower()
    if text.startswith("dns:"):
        # gRPC name-resolver target: "dns:///host:443" or "dns:host:443".
        text = text.removeprefix("dns:").lstrip("/")
    if "://" in text:
        text = urlsplit(text).hostname or ""
    else:
        # "host", "host:443" or "[v6addr]:443".
        if text.startswith("["):
            text = text[1:].split("]", 1)[0]
        else:
            text = text.split(":", 1)[0]
    return text.rstrip(".")


def is_provider_host(value: Any) -> bool:
    host = _host_of(value)
    if not host:
        return False
    for known in PROVIDER_HOSTS:
        if host == known or host.endswith("." + known):
            return True
    # Regional Vertex AI endpoints, e.g. us-central1-aiplatform.googleapis.com.
    return host.endswith("-aiplatform.googleapis.com")


class ProviderNetworkGuard:
    """Installs the refusals; records each refused attempt."""

    def __init__(self) -> None:
        self.blocked: list[tuple[str, str]] = []
        self._stack: ExitStack | None = None

    def _refuse(self, value: Any, via: str) -> None:
        if is_provider_host(value):
            host = _host_of(value)
            self.blocked.append((host, via))
            log_path = os.environ.get("GRAVITRE_PROVIDER_GUARD_LOG")
            if log_path:
                # Audit aid only (which tests try to reach a provider); not an opt-out.
                with open(log_path, "a", encoding="utf-8") as fh:
                    fh.write(
                        json.dumps({"test": os.environ.get("PYTEST_CURRENT_TEST", ""), "host": host, "via": via})
                        + "\n"
                    )
            raise ProviderCallBlocked(host, via)

    def install(self) -> None:
        if self._stack is not None:
            return
        stack = ExitStack()
        guard = self

        import httpcore

        sync_handle = httpcore.ConnectionPool.handle_request
        async_handle = httpcore.AsyncConnectionPool.handle_async_request

        def handle_request(pool: Any, request: Any) -> Any:
            guard._refuse(request.url.host, "httpcore")
            return sync_handle(pool, request)

        async def handle_async_request(pool: Any, request: Any) -> Any:
            guard._refuse(request.url.host, "httpcore")
            return await async_handle(pool, request)

        stack.enter_context(patch.object(httpcore.ConnectionPool, "handle_request", handle_request))
        stack.enter_context(
            patch.object(httpcore.AsyncConnectionPool, "handle_async_request", handle_async_request)
        )

        import urllib3.connectionpool

        urlopen = urllib3.connectionpool.HTTPConnectionPool.urlopen

        def guarded_urlopen(pool: Any, *args: Any, **kwargs: Any) -> Any:
            guard._refuse(pool.host, "urllib3")
            return urlopen(pool, *args, **kwargs)

        stack.enter_context(
            patch.object(urllib3.connectionpool.HTTPConnectionPool, "urlopen", guarded_urlopen)
        )

        getaddrinfo = socket.getaddrinfo

        def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
            guard._refuse(host, "dns")
            return getaddrinfo(host, *args, **kwargs)

        stack.enter_context(patch.object(socket, "getaddrinfo", guarded_getaddrinfo))

        try:
            import websockets.asyncio.client as ws_async
        except ImportError:  # pragma: no cover - websockets is a dependency
            ws_async = None
        if ws_async is not None:
            ws_init = ws_async.connect.__init__

            def guarded_ws_init(self: Any, uri: Any, *args: Any, **kwargs: Any) -> None:
                guard._refuse(uri, "websockets")
                ws_init(self, uri, *args, **kwargs)

            stack.enter_context(patch.object(ws_async.connect, "__init__", guarded_ws_init))
            try:
                import websockets.legacy.client as ws_legacy
            except ImportError:  # pragma: no cover
                ws_legacy = None
            if ws_legacy is not None:
                legacy_init = ws_legacy.Connect.__init__

                def guarded_legacy_init(self: Any, uri: Any, *args: Any, **kwargs: Any) -> None:
                    guard._refuse(uri, "websockets")
                    legacy_init(self, uri, *args, **kwargs)

                stack.enter_context(patch.object(ws_legacy.Connect, "__init__", guarded_legacy_init))
            import websockets.sync.client as ws_sync

            sync_connect = ws_sync.connect

            def guarded_sync_connect(uri: Any = None, *args: Any, **kwargs: Any) -> Any:
                guard._refuse(uri, "websockets")
                return sync_connect(uri, *args, **kwargs)

            stack.enter_context(patch.object(ws_sync, "connect", guarded_sync_connect))

        try:
            import grpc
            import grpc.aio
        except ImportError:  # pragma: no cover
            grpc = None
        if grpc is not None:
            for module in (grpc, grpc.aio):
                for name in ("secure_channel", "insecure_channel"):
                    original = getattr(module, name)

                    def guarded_channel(target: Any, *args: Any, _original: Any = original, **kwargs: Any) -> Any:
                        guard._refuse(target, "grpc")
                        return _original(target, *args, **kwargs)

                    stack.enter_context(patch.object(module, name, guarded_channel))

        self._stack = stack

    def uninstall(self) -> None:
        if self._stack is not None:
            self._stack.close()
            self._stack = None


def _sdk_connection_error(kind: str, host: str, path: str, site: str) -> BaseException:
    """The error the SDK raises today when the guard refuses its request.

    The OpenAI and Anthropic SDKs wrap a transport failure as their
    APIConnectionError; gRPC-based Gemini sees ProviderCallBlocked itself. The
    cause is always ProviderCallBlocked, so nothing here pretends to succeed.
    """
    blocked = ProviderCallBlocked(host, f"stub:{site}")
    if kind in {"openai", "anthropic"}:
        import httpx

        sdk = __import__(kind)
        err = sdk.APIConnectionError(request=httpx.Request("POST", f"https://{host}{path}"))
        err.__cause__ = blocked
        return err
    return blocked


class ProviderCallSiteStubs:
    """Replaces provider SDK entry points so they fail the way a refused request fails.

    Each entry is ``(site, "module:Class", attributes, kind, host, path)``. The
    stub raises before any request is built, so the guard records nothing and the
    code under test takes the fallback it takes today. ``suspend()`` restores the
    real entry points; only the guard's own tests use it, to show the guard
    refuses the real SDK call.
    """

    def __init__(self, entries: list[tuple[str, str, tuple[str, ...], str, str, str]]) -> None:
        self.entries = entries
        self._stack: ExitStack | None = None

    def _build(self) -> ExitStack:
        import importlib
        import inspect

        stack = ExitStack()
        for site, target, attributes, kind, host, path in self.entries:
            module_name, _, class_name = target.partition(":")
            try:
                owner = getattr(importlib.import_module(module_name), class_name)
            except (ImportError, AttributeError):  # pragma: no cover - optional SDK
                continue
            for attribute in attributes:
                is_async_entry = inspect.iscoroutinefunction(getattr(owner, attribute))

                def make(site=site, kind=kind, host=host, path=path, is_async=is_async_entry):
                    if is_async:

                        async def stub(*_args: Any, **_kwargs: Any) -> Any:
                            raise _sdk_connection_error(kind, host, path, site)

                    else:

                        def stub(*_args: Any, **_kwargs: Any) -> Any:
                            raise _sdk_connection_error(kind, host, path, site)

                    return stub

                stack.enter_context(patch.object(owner, attribute, make()))
        return stack

    def install(self) -> None:
        if self._stack is None:
            self._stack = self._build()

    def uninstall(self) -> None:
        if self._stack is not None:
            self._stack.close()
            self._stack = None

    def suspend(self):
        from contextlib import contextmanager

        @contextmanager
        def _suspended():
            self.uninstall()
            try:
                yield
            finally:
                self.install()

        return _suspended()
