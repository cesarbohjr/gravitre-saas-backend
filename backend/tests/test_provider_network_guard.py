"""The suite-wide guard refuses model and voice provider requests before they leave.

Local test runs sent real, billed requests to the OpenAI API: the cloud proxy adds
a real key for that host. These tests pin that every client this backend uses
raises instead, with or without a proxy configured, and that an unstubbed
ModelRouter call raises rather than sends.
"""

from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

from tests.provider_network_guard import ProviderCallBlocked, is_provider_host


@pytest.fixture
def no_outbound_connect(monkeypatch):
    """Record any socket connect to a non-loopback address; the test asserts none."""
    attempts: list[object] = []
    original = socket.socket.connect

    def connect(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if str(host) not in {"127.0.0.1", "::1", "localhost"}:
            attempts.append(address)
        return original(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    return attempts


def test_httpx_sync_request_is_refused(expect_provider_refusal, no_outbound_connect):
    with httpx.Client() as client, pytest.raises(ProviderCallBlocked) as exc:
        client.get("https://api.openai.com/v1/models")
    assert exc.value.host == "api.openai.com"
    assert no_outbound_connect == []


async def test_httpx_async_request_is_refused_through_a_proxy(
    expect_provider_refusal, monkeypatch, no_outbound_connect
):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")
    async with httpx.AsyncClient(trust_env=True) as client:
        with pytest.raises(ProviderCallBlocked) as exc:
            await client.post("https://api.anthropic.com/v1/messages", json={})
    assert exc.value.host == "api.anthropic.com"
    assert no_outbound_connect == []


async def test_openai_sdk_call_raises_instead_of_sending(
    expect_provider_refusal, _provider_call_site_stubs, no_outbound_connect
):
    import openai

    client = openai.AsyncOpenAI(api_key="sk-test-openai", max_retries=0)
    # The real SDK entry point, not the conftest stub: the guard must refuse it.
    with _provider_call_site_stubs.suspend(), pytest.raises(openai.APIConnectionError) as exc:
        await client.chat.completions.create(
            model="gpt-4o-mini", messages=[{"role": "user", "content": "hi"}], max_tokens=1
        )
    assert isinstance(exc.value.__cause__, ProviderCallBlocked)
    assert no_outbound_connect == []


async def test_unstubbed_model_router_call_raises_rather_than_sends(
    expect_provider_refusal,
    mock_settings,
    _refuse_provider_network,
    _provider_call_site_stubs,
    no_outbound_connect,
):
    from app.services.model_router import ModelRouter, TaskType
    from app.services.providers.base import AllProvidersFailedError

    before = len(_refuse_provider_network.blocked)
    router = ModelRouter(mock_settings)
    # Only the Supabase-backed policy, budget and cost bookkeeping is stubbed;
    # the provider calls themselves are not.
    with (
        patch.object(ModelRouter, "_assert_model_policy"),
        patch.object(ModelRouter, "_enforce_rate_and_budget"),
        patch.object(ModelRouter, "_log_guardrail_event"),
        patch("app.services.cost_attribution.insert_model_call", return_value=MagicMock(data=[])),
        pytest.raises(AllProvidersFailedError),
        # The real SDK entry points, not the conftest stubs.
        _provider_call_site_stubs.suspend(),
    ):
        await router.complete(TaskType.CLASSIFICATION, "hi", max_tokens=5)
    hosts = {host for host, _via in _refuse_provider_network.blocked[before:]}
    assert "api.openai.com" in hosts
    assert no_outbound_connect == []


def test_requests_call_is_refused(expect_provider_refusal, no_outbound_connect):
    import requests

    with pytest.raises(ProviderCallBlocked):
        requests.post("https://api.openai.com/v1/embeddings", json={}, timeout=1)
    assert no_outbound_connect == []


def test_dns_lookup_is_refused(expect_provider_refusal):
    with pytest.raises(ProviderCallBlocked):
        socket.getaddrinfo("api.openai.com", 443)


def test_grpc_channel_is_refused(expect_provider_refusal):
    import grpc

    with pytest.raises(ProviderCallBlocked):
        grpc.secure_channel("generativelanguage.googleapis.com:443", grpc.ssl_channel_credentials())


def test_websocket_connect_is_refused(expect_provider_refusal):
    import websockets

    with pytest.raises(ProviderCallBlocked):
        websockets.connect("wss://api.deepgram.com/v1/listen")


@pytest.mark.parametrize(
    ("target", "blocked"),
    [
        ("https://api.openai.com/v1/chat/completions", True),
        ("api.openai.com", True),
        ("myorg.openai.azure.com", True),
        ("dns:///us-central1-aiplatform.googleapis.com:443", True),
        ("generativelanguage.googleapis.com:443", True),
        ("wss://api.deepgram.com/v1/listen", True),
        ("https://test.supabase.co/rest/v1/conversations", False),
        ("https://gmail.googleapis.com/gmail/v1/users/me", False),
        ("https://www.googleapis.com/drive/v3/files", False),
        ("http://127.0.0.1:8000", False),
        ("notapi.openai.com.example.org", False),
    ],
)
def test_provider_host_matching(target, blocked):
    assert is_provider_host(target) is blocked


_BACKEND = Path(__file__).resolve().parents[1]
_ONLY_IN_GUARD_TESTS = ("expect_provider_refusal", "_provider_call_site_stubs")


def test_refusal_helpers_are_used_only_by_the_guard_tests():
    """Neither the refusal expectation nor suspending the conftest stubs may be
    used to let some other test reach, or try to reach, a provider."""
    allowed = {
        _BACKEND / "tests" / "conftest.py",
        _BACKEND / "tests" / "test_provider_network_guard.py",
    }
    offenders = [
        f"{path.relative_to(_BACKEND)}: {name}"
        for path in (_BACKEND / "tests").rglob("*.py")
        if path not in allowed
        for name in _ONLY_IN_GUARD_TESTS
        if name in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == []


_STRICT_PROBE = """
import httpx
from openai import OpenAI


def test_swallowed_provider_attempt():
    try:
        httpx.get("https://api.openai.com/v1/models")
    except Exception:
        pass


def test_stubbed_entry_point_records_nothing():
    try:
        OpenAI(api_key="sk-test", max_retries=0).embeddings.create(model="m", input="x")
    except Exception as exc:
        assert type(exc).__name__ == "APIConnectionError"
        assert type(exc.__cause__).__name__ == "ProviderCallBlocked"
    else:
        raise AssertionError("the stub returned a result")
"""


def test_strict_mode_fails_a_test_that_swallows_a_provider_attempt(tmp_path):
    probe = tmp_path / "test_strict_probe.py"
    probe.write_text(_STRICT_PROBE, encoding="utf-8")
    env = {**__import__("os").environ, "PYTHONPATH": str(_BACKEND)}
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        env.pop(name, None)
    env.pop("GRAVITRE_PROVIDER_GUARD_LOG", None)
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist",
         "-p", "tests.conftest", "--rootdir", str(tmp_path), "-o", "addopts=", str(probe)],
        cwd=_BACKEND, env=env, capture_output=True, text=True, timeout=300, check=False,
    )
    out = result.stdout + result.stderr
    assert result.returncode == 1, out
    assert "test_swallowed_provider_attempt" in out and "tried to reach a model or voice provider" in out, out
    # The swallowing test's body passes; strict mode then fails it at teardown.
    assert "2 passed" in out and "1 error" in out, out
    assert "test_stubbed_entry_point_records_nothing" not in out.split("short test summary")[-1], out
