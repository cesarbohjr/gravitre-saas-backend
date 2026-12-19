"""The suite-wide guard refuses model and voice provider requests before they leave.

Local test runs sent real, billed requests to the OpenAI API: the cloud proxy adds
a real key for that host. These tests pin that every client this backend uses
raises instead, with or without a proxy configured, and that an unstubbed
ModelRouter call raises rather than sends.
"""

from __future__ import annotations

import socket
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


def test_httpx_sync_request_is_refused(no_outbound_connect):
    with httpx.Client() as client, pytest.raises(ProviderCallBlocked) as exc:
        client.get("https://api.openai.com/v1/models")
    assert exc.value.host == "api.openai.com"
    assert no_outbound_connect == []


async def test_httpx_async_request_is_refused_through_a_proxy(monkeypatch, no_outbound_connect):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")
    async with httpx.AsyncClient(trust_env=True) as client:
        with pytest.raises(ProviderCallBlocked) as exc:
            await client.post("https://api.anthropic.com/v1/messages", json={})
    assert exc.value.host == "api.anthropic.com"
    assert no_outbound_connect == []


async def test_openai_sdk_call_raises_instead_of_sending(no_outbound_connect):
    import openai

    client = openai.AsyncOpenAI(api_key="sk-test-openai", max_retries=0)
    with pytest.raises(openai.APIConnectionError) as exc:
        await client.chat.completions.create(
            model="gpt-4o-mini", messages=[{"role": "user", "content": "hi"}], max_tokens=1
        )
    assert isinstance(exc.value.__cause__, ProviderCallBlocked)
    assert no_outbound_connect == []


async def test_unstubbed_model_router_call_raises_rather_than_sends(
    mock_settings, _refuse_provider_network, no_outbound_connect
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
    ):
        await router.complete(TaskType.CLASSIFICATION, "hi", max_tokens=5)
    hosts = {host for host, _via in _refuse_provider_network.blocked[before:]}
    assert "api.openai.com" in hosts
    assert no_outbound_connect == []


def test_requests_call_is_refused(no_outbound_connect):
    import requests

    with pytest.raises(ProviderCallBlocked):
        requests.post("https://api.openai.com/v1/embeddings", json={}, timeout=1)
    assert no_outbound_connect == []


def test_dns_lookup_is_refused():
    with pytest.raises(ProviderCallBlocked):
        socket.getaddrinfo("api.openai.com", 443)


def test_grpc_channel_is_refused():
    import grpc

    with pytest.raises(ProviderCallBlocked):
        grpc.secure_channel("generativelanguage.googleapis.com:443", grpc.ssl_channel_credentials())


def test_websocket_connect_is_refused():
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
