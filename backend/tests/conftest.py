from __future__ import annotations

import asyncio
import os
import traceback
from contextlib import ExitStack, contextmanager
from typing import Any, AsyncGenerator, Iterator
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import psycopg
import pytest
from httpx import ASGITransport, AsyncClient

# Fire-and-forget work spawned from worker threads (sync route handlers) is
# dropped in tests; left running it keeps calling the fake Supabase host for the
# rest of the session and stalls later tests. See app.core.async_bridge.
os.environ.setdefault("GRAVITRE_DROP_BACKGROUND_TASKS", "1")

from app.config import Settings
from tests.provider_network_guard import ProviderCallSiteStubs, ProviderNetworkGuard

# Provider entry points that tests reach without stubbing them themselves (found
# by the guard log; each entry's knockout fails known tests under strict mode).
# Each stub fails the way a refused request fails today (the SDK's connection
# error, caused by ProviderCallBlocked), so the code under test takes its existing
# fallback and no request is built. Nothing here returns a fabricated result.
# A test that needs real behaviour at one of these points patches it locally.
#   (site, "module:Class", attributes, kind, host, path)
PROVIDER_CALL_SITE_STUBS: list[tuple[str, str, tuple[str, ...], str, str, str]] = [
    # app/rag/embedding.py embed_with_failover: memory promotion and search,
    # tool retrieval.
    ("openai_embeddings", "openai.resources.embeddings:Embeddings", ("create",),
     "openai", "api.openai.com", "/v1/embeddings"),
    # app/services/ai_guardrails.py _moderation_flagged: input moderation.
    ("openai_moderation", "openai.resources.moderations:AsyncModerations", ("create",),
     "openai", "api.openai.com", "/v1/moderations"),
    # ModelRouter's OpenAI adapter: response_composer._llm_compose,
    # domain_intelligence_service._classify_by_llm and other routed calls.
    ("openai_chat", "openai.resources.chat.completions:AsyncCompletions", ("create",),
     "openai", "api.openai.com", "/v1/chat/completions"),
]


@pytest.fixture(scope="session", autouse=True)
def _refuse_provider_network():
    """No test reaches a model or voice provider (tests/provider_network_guard.py).

    The cloud proxy can add a real provider key in flight, so an unstubbed call is
    a billed call. No opt-out: stub the provider instead.
    """
    guard = ProviderNetworkGuard()
    guard.install()
    yield guard
    guard.uninstall()


@pytest.fixture(scope="session", autouse=True)
def _provider_call_site_stubs(_refuse_provider_network):
    stubs = ProviderCallSiteStubs(PROVIDER_CALL_SITE_STUBS)
    stubs.install()
    yield stubs
    stubs.uninstall()


@pytest.fixture(autouse=True)
def _strict_provider_guard(_refuse_provider_network, _provider_call_site_stubs):
    """Strict mode: a test fails if anything in it tried to reach a provider,
    even when the code under test swallowed the refusal."""
    before = len(_refuse_provider_network.blocked)
    yield
    attempts = _refuse_provider_network.blocked[before:]
    if attempts:
        del _refuse_provider_network.blocked[before:]
        pytest.fail(
            "This test tried to reach a model or voice provider "
            f"({sorted(set(attempts))}); the guard refused it. Stub the provider call.",
            pytrace=False,
        )


@pytest.fixture
def expect_provider_refusal(_refuse_provider_network, monkeypatch):
    """For tests/test_provider_network_guard.py only (enforced by a scan test).

    Requires at least one refused attempt and no non-loopback connect, then
    clears those records so strict mode does not count the refusals the test
    exists to produce. It allows no network call.
    """
    import socket

    before = len(_refuse_provider_network.blocked)
    connects: list[object] = []
    original_connect = socket.socket.connect

    def connect(sock, address):
        host = address[0] if isinstance(address, tuple) else address
        if str(host) not in {"127.0.0.1", "::1", "localhost"}:
            connects.append(address)
        return original_connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    yield
    refused = _refuse_provider_network.blocked[before:]
    del _refuse_provider_network.blocked[before:]
    assert refused, "expect_provider_refusal: the guard refused nothing in this test"
    assert connects == [], f"expect_provider_refusal: outbound connect attempted: {connects}"


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def mock_settings() -> Settings:
    return Settings(
        app_env="dev",
        supabase_url="https://test.supabase.co",
        supabase_anon_key="anon-test",
        supabase_service_role_key="service-role-test",
        supabase_jwt_secret="jwt-secret-test",
        openai_api_key="sk-test-openai",
        anthropic_api_key="sk-test-anthropic",
        google_api_key="test-google-key",
        ai_moderation_enabled=False,
    )


@pytest.fixture(autouse=True)
def _set_required_env_vars():
    os.environ.setdefault("SUPABASE_URL", "https://test.supabase.co")
    os.environ.setdefault("SUPABASE_ANON_KEY", "anon-test")
    os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "service-role-test")
    os.environ.setdefault("SUPABASE_JWT_SECRET", "jwt-secret-test")
    os.environ.setdefault("OPENAI_API_KEY", "sk-test-openai")
    os.environ.setdefault("BLOB_READ_WRITE_TOKEN", "blob_test_token")
    yield


@pytest.fixture(scope="session", autouse=True)
def _no_postgrest_retry_delay():
    """Tests have no database: the dummy Supabase host always fails at the network
    level. postgrest retries idempotent reads and sleeps 1, 2 and 4 s between
    attempts. Keep the retries and the final error; drop only the sleeps."""
    from unittest.mock import patch as _patch

    with _patch("postgrest._sync.request_builder.get_retry_delay", lambda _attempt: 0), _patch(
        "postgrest._async.request_builder.get_retry_delay", lambda _attempt: 0
    ):
        yield


class _AliveTask:
    """Stands in for the relay's asyncio.Task in lifecycle runtime tests."""

    def __init__(self) -> None:
        self.finished = False

    def done(self) -> bool:
        return self.finished


@pytest.fixture(autouse=True)
def _reset_lifecycle_runtime():
    """Runtime lifecycle evidence is process state; every test starts with none (not ready)."""
    from app.services.lifecycle_runtime import reset_lifecycle_runtime_for_tests

    reset_lifecycle_runtime_for_tests()
    yield
    reset_lifecycle_runtime_for_tests()


@pytest.fixture(autouse=True)
def _reset_chat_stop_requests():
    """Chat stop requests live in a process-local registry keyed by org and
    conversation; one left by an earlier test ends a later turn on the same ids
    as "cancelled" before routing."""
    from app.services.chat_turn_cancel_service import reset_local_stops_for_tests

    reset_local_stops_for_tests()
    yield
    reset_local_stops_for_tests()


@pytest.fixture
def lifecycle_runtime_ready():
    """Put this process in the state a healthy relay leaves it in.

    Relay task alive, a successful tick just now, the purge handler registered and a
    passing database probe. Yields the fake task so a test can make it exit.
    """
    from app.services import domain_events, lifecycle_runtime
    from app.services.source_lifecycle import register_source_lifecycle_handlers

    saved = {k: list(v) for k, v in domain_events._handlers.items()}
    register_source_lifecycle_handlers()
    task = _AliveTask()
    lifecycle_runtime.relay_started(task, interval_s=15, lease_s=120)
    lifecycle_runtime.record_relay_tick(ok=True)
    lifecycle_runtime.record_db_probe({"ok": True, "blockers": [], "checks": {"purge_rpc": "present"}})
    yield task
    domain_events._handlers.clear()
    domain_events._handlers.update(saved)


@pytest.fixture(autouse=True)
def _clear_conversation_write_guard_smoke_flags():
    """Prevent GRAVITRE_SMOKE_RUN / ContextVar leaks from blocking unit tests on org-1."""
    from app.services.conversation_write_guard import (
        clear_request_actor,
        set_smoke_run_context,
    )

    os.environ.pop("GRAVITRE_SMOKE_RUN", None)
    os.environ.pop("GRAVITREE_SMOKE_RUN", None)
    os.environ.pop("GRAVITRE_CONVERSATION_SMOKE", None)
    os.environ.pop("GRAVITREE_CONVERSATION_SMOKE", None)
    set_smoke_run_context(False)
    clear_request_actor()
    yield
    os.environ.pop("GRAVITRE_SMOKE_RUN", None)
    os.environ.pop("GRAVITREE_SMOKE_RUN", None)
    os.environ.pop("GRAVITRE_CONVERSATION_SMOKE", None)
    os.environ.pop("GRAVITREE_CONVERSATION_SMOKE", None)
    set_smoke_run_context(False)
    clear_request_actor()


@pytest.fixture(autouse=True)
def _disable_api_rate_limits():
    import app.core.rate_limiter as rate_limiter_module

    rate_limiter_module._memory._events.clear()
    noop = AsyncMock(return_value=None)
    with patch("app.core.rate_limiter.enforce_rate_limit", noop), patch(
        "app.middleware.api_rate_limit.enforce_rate_limit", noop
    ):
        yield
    rate_limiter_module._memory._events.clear()


@pytest.fixture(autouse=True)
def _clear_assistant_tool_caches():
    import app.services.assistant_tools as assistant_tools_module
    from app.services.connector_snapshot_cache import clear_connector_snapshot_cache
    from app.services.read_action_result_cache import clear_read_action_result_cache

    assistant_tools_module._CONNECTOR_STATUS_CACHE.clear()
    assistant_tools_module._ANALYTICS_CACHE.clear()
    clear_connector_snapshot_cache()
    clear_read_action_result_cache()
    yield


@pytest.fixture(autouse=True)
def _clear_org_context_caches():
    """Isolate the get_org_context TTL/singleflight cache + service-client
    singleton (backend/app/auth/dependencies.py, org_context_cache.py) between
    tests. Every test in this suite shares the same test SUPABASE_URL/
    SUPABASE_SERVICE_ROLE_KEY (see `_set_required_env_vars` above), so without
    this, one test's cached org-context resolution (or cached, patched
    `create_client` mock) would silently leak into the next test that happens
    to reuse the same user_id/org_id — exactly the class of shared-mutable-
    module-state bug this program has hit before with other short-TTL caches.
    """
    from app.auth.dependencies import clear_cached_service_client
    from app.auth.org_context_cache import clear_org_context_cache
    from app.core.org_state_cache import clear_org_state_caches

    clear_org_context_cache()
    clear_cached_service_client()
    clear_org_state_caches()
    yield
    clear_org_context_cache()
    clear_cached_service_client()
    clear_org_state_caches()


@pytest.fixture(autouse=True)
def _reset_singletons():
    import app.services.model_router as model_router_module
    import app.services.decision_service as decision_service_module
    import app.services.goal_service as goal_service_module
    import app.services.council_service as council_service_module
    import app.services.execution_service as execution_service_module
    import app.services.rag_service as rag_service_module
    import app.services.optimization_service as optimization_service_module
    import app.ml.registry as ml_registry_module
    import app.ml.inference as ml_inference_module
    import app.ml.classifiers as ml_classifiers_module
    import app.ml.anomaly as ml_anomaly_module

    model_router_module._model_router_singleton = None
    decision_service_module._decision_service_singleton = None
    goal_service_module._goal_service_singleton = None
    council_service_module._council_service_singleton = None
    execution_service_module._execution_service_singleton = None
    rag_service_module._rag_service_singleton = None
    optimization_service_module._optimization_service_singleton = None
    ml_registry_module._registry = None
    ml_inference_module._inference = None
    ml_classifiers_module._classifier_cache = {}
    ml_anomaly_module._anomaly_detector = None
    import app.services.ai_guardrails as ai_guardrails_module

    ai_guardrails_module.clear_moderation_cache()
    import app.services.knowledge_graph_service as knowledge_graph_module

    knowledge_graph_module.clear_entity_identify_cache()
    yield


@pytest.fixture
def mock_openai_response() -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1234567890,
        "model": "gpt-5.4-mini",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": '{"result":"test"}'}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
    }


@pytest.fixture
def mock_anthropic_response() -> dict[str, Any]:
    return {
        "id": "msg-test",
        "type": "message",
        "role": "assistant",
        "content": [{"type": "text", "text": '{"result":"test"}'}],
        "model": "claude-sonnet-4-6",
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 100, "output_tokens": 50},
    }


@pytest.fixture
def mock_embedding_response() -> dict[str, Any]:
    return {
        "object": "list",
        "data": [{"object": "embedding", "index": 0, "embedding": [0.1] * 1536}],
        "model": "text-embedding-3-small",
        "usage": {"prompt_tokens": 10, "total_tokens": 10},
    }


_DEFAULT_DIALOGUE_SETTINGS = {
    "clarification_threshold": 0.65,
    "escalation_threshold": 0.40,
    "proactive_suggestions_enabled": True,
    "max_suggestions_per_response": 2,
    "consensus_enabled": True,
    "sentiment_detection_enabled": True,
    "memory_retention_days": 90,
    "default_persona": "friendly_assistant",
}


@contextmanager
def patch_agent_streaming_dialogue_pipeline() -> Iterator[None]:
    """Stub conversational pipeline deps added to execute_task_streaming()."""
    mock_load = AsyncMock(return_value=_DEFAULT_DIALOGUE_SETTINGS)
    patch_targets = (
        "app.services.chat_dialogue_settings.load_chat_dialogue_settings",
        "app.services.persona_service.load_chat_dialogue_settings",
        "app.services.proactive_guidance_service.load_chat_dialogue_settings",
        "app.services.conversational_consensus_service.load_chat_dialogue_settings",
        "app.services.intelligence_router.load_chat_dialogue_settings",
    )
    import app.services.persona_service as persona_module

    with ExitStack() as stack:
        for target in patch_targets:
            stack.enter_context(patch(target, mock_load))
        # Streaming unit tests exercise the injected ReAct response, not live
        # perception/classification. New shared perception previously escaped
        # this helper and could call OpenAI/Google before the fake ReAct ran.
        stack.enter_context(patch(
            "app.services.contextual_understanding_service.perceive_turn",
            AsyncMock(return_value=(
                _DEFAULT_DIALOGUE_SETTINGS,
                {"recommended_adaptation": "none", "status": "test"},
                {"intent": "informational", "domain": {}, "goal": "test"},
            )),
        ))
        classifier = MagicMock()
        classifier.classify = AsyncMock(return_value={
            "intent": "informational", "task_type": "question_answering",
            "requires_action": False, "classification_confidence": 1.0,
        })
        stack.enter_context(patch(
            "app.services.task_classifier.get_task_classifier", return_value=classifier,
        ))
        stack.enter_context(patch(
            "app.services.hybrid_memory_service.HybridMemoryService.query_all_memory",
            AsyncMock(return_value={"episodic_memories": [], "graph_context": []}),
        ))
        # The shared context prefetch can launch graph entity discovery even
        # when LIVE eventually answers and cancels the prefetch. Its coalesced
        # lookup is shielded, so cancellation doesn't guarantee model traffic
        # stops. Keep the actual graph/retrieval path and isolate only the
        # model-provider boundary in transport tests.
        graph_router = MagicMock()
        graph_router.complete = AsyncMock(return_value=SimpleNamespace(
            content='{"entity_type":"unknown","entity_id":"unknown"}',
        ))
        stack.enter_context(patch(
            "app.services.knowledge_graph_service.get_model_router",
            return_value=graph_router,
        ))
        # Transport/SSE unit tests do not certify audit persistence; its own
        # suites cover the writer. Prevent off-loop audit workers from creating
        # a separate real Supabase client behind the injected mock client.
        for target in (
            "app.operators.agent_intelligence.submit_audit_off_loop",
            "app.services.response_composer.submit_audit_off_loop",
            "app.workflows.audit.submit_audit_off_loop",
        ):
            stack.enter_context(patch(target, MagicMock()))
        stack.enter_context(patch("app.services.outcome_tracker.OutcomeTracker.track", MagicMock()))
        stack.enter_context(patch(
            "app.services.proactive_guidance_service.ProactiveGuidanceService.get_suggestions",
            AsyncMock(return_value=[]),
        ))
        stack.enter_context(patch(
            "app.services.execution_memory_service.ExecutionMemoryService.find_similar_patterns",
            AsyncMock(return_value=[]),
        ))
        stack.enter_context(
            patch(
                "app.services.persona_service.PersonaService._load_user_preference",
                AsyncMock(return_value=None),
            )
        )
        persona_module._persona_service = None
        mock_retrieval = MagicMock()
        mock_retrieval.rag_sources = []
        mock_retrieval.rag_section = ""
        mock_retrieval.memory_section = ""
        mock_retrieval.org_context = {"connectedIntegrations": ["hubspot"]}
        mock_turn = MagicMock()
        mock_turn.agent = {"id": "assistant", "name": "Assistant"}
        mock_turn.retrieval = mock_retrieval
        mock_turn.connected_integrations = ["hubspot"]
        mock_turn.org_context_block = ""
        mock_turn.memory_block = ""
        mock_turn.company_block = ""
        mock_turn.entity_block = ""
        mock_turn.task_state_section = ""
        mock_turn.context_explanation = "Org and knowledge context were considered."
        mock_turn.context_profile = {"sourcesUsed": []}
        mock_turn.pre_execution_confidence = {"risk_level": "low"}
        mock_turn.business_signals = []
        mock_turn.strategic_plan = None
        mock_turn.knowledge_assignments = []
        mock_turn.assigned_sources_used = []
        mock_turn.knowledge_gap_message = None
        mock_turn.missing_assignment_labels = []
        mock_turn.memory_conflicts = []
        mock_turn.specialist_modifier = ""
        mock_orchestrator = MagicMock()
        mock_orchestrator.prepare_assistant_turn = AsyncMock(return_value=mock_turn)
        mock_orchestrator.finalize_confidence = MagicMock(
            return_value={"score": 0.82, "band": "high", "needs_clarification": False}
        )
        stack.enter_context(
            patch(
                "app.services.intelligence_orchestrator.get_intelligence_orchestrator",
                return_value=mock_orchestrator,
            )
        )
        stack.enter_context(
            patch(
                "app.operators.agent_intelligence.validate_grounded_answer",
                AsyncMock(return_value={"is_valid": True, "confidence": 0.9}),
            )
        )
        mock_facade = MagicMock()
        mock_facade.enrich_classification = AsyncMock(side_effect=lambda classification, org_id, query_text: classification)
        mock_facade.run_router_enrichments = AsyncMock(return_value={})
        mock_facade.simulate_action_if_required = AsyncMock(return_value=None)
        mock_facade.resolve_chat_model = AsyncMock(return_value=("gpt-test", {"source": "test"}))
        mock_facade.build_route_metadata = MagicMock(
            return_value={"strategy_key": "test", "segment_key": "test", "model_selection": {}},
        )
        mock_facade.build_trust_metadata = MagicMock(return_value={"trust_envelope": {}})
        stack.enter_context(
            patch(
                "app.services.chat_intelligence_facade.get_chat_intelligence_facade",
                return_value=mock_facade,
            )
        )
        yield


def optimization_detector_names() -> tuple[str, ...]:
    """Every ``self._detect_*`` awaited by ``detect_suggestions_for_org``.

    Read from the source rather than hardcoded. Two tests previously listed the
    detectors by hand in nested ``with`` blocks; when ``_detect_process_sequences``
    was added, both kept passing their old nine and let the tenth run for real,
    so each test opened a live Supabase connection -- failing on DNS locally and
    on a placeholder key in CI. Deriving the list means a new detector is stubbed
    automatically instead of reaching the network.
    """
    import ast
    import inspect
    import textwrap

    from app.services.optimization_suggestion_service import OptimizationSuggestionService

    source = textwrap.dedent(
        inspect.getsource(OptimizationSuggestionService.detect_suggestions_for_org)
    )
    names = {
        node.func.attr
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr.startswith("_detect_")
    }
    assert names, "no detectors discovered — this guard is blind"
    return tuple(sorted(names))


@contextmanager
def patch_optimization_detectors(service: Any, **overrides: Any) -> Iterator[None]:
    """Stub every detector to return ``[]``, with named exceptions.

    Keeps a detection test scoped to the detectors it actually asserts on without
    letting the others touch the network.
    """
    names = optimization_detector_names()
    unknown = sorted(set(overrides) - set(names))
    assert not unknown, f"not detectors on detect_suggestions_for_org: {unknown}"

    with ExitStack() as stack:
        for name in names:
            replacement = (
                overrides[name] if name in overrides else AsyncMock(return_value=[])
            )
            stack.enter_context(patch.object(service, name, new=replacement))
        yield


@pytest.fixture
def mock_supabase_client() -> MagicMock:
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []
    client.table.return_value.insert.return_value.execute.return_value.data = [{"id": "test-id"}]
    client.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [{"id": "test-id"}]
    return client


@pytest.fixture
async def async_client() -> AsyncGenerator[AsyncClient, None]:
    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
def sample_workflow_nodes() -> list[dict[str, Any]]:
    return [
        {"id": "node_1", "node_type": "trigger", "name": "Start", "config": {"trigger_type": "manual"}, "order_index": 0},
        {"id": "node_2", "node_type": "action", "name": "Process Data", "config": {"action": "transform"}, "order_index": 1},
        {
            "id": "node_3",
            "node_type": "decision",
            "name": "Check Result",
            "config": {"paths": [{"id": "success", "label": "Success"}, {"id": "failure", "label": "Failure"}]},
            "order_index": 2,
        },
        {"id": "node_4", "node_type": "end", "name": "Complete", "config": {}, "order_index": 3},
    ]


@pytest.fixture
def approved_durable_source_copy(monkeypatch):
    """Treat every connector as holding a valid DATA-RETENTION-001 durable-copy approval.

    For tests of what an approved legacy sync does (cursors, deletion propagation,
    quotas, worker scheduling). The default refusal, the approval rules and the
    worker hold are covered without this fixture in test_source_copy_policy.py.
    """
    from app.services import source_copy_policy

    monkeypatch.setattr(source_copy_policy, "durable_copy_hold_reason", lambda *_a, **_k: None)
    monkeypatch.setattr(source_copy_policy, "job_durable_copy_hold_reason", lambda *_a, **_k: None)


@pytest.fixture(autouse=True)
def _stand_ins_without_billing_are_paid(monkeypatch):
    """Many tests start runs on a stand-in database that has no billing table. For those the workspace counts as paid.

    A refusal is never hidden, nor a fault in the rule itself: only a stand-in that fails while being read is let through.
    """
    from app.billing import entitlement_service as billing

    real = billing.assert_org_can_start_work

    def ask(client, org_id):
        try:
            real(client, org_id)
        except (AssertionError, AttributeError, TypeError, KeyError, IndexError, NotImplementedError) as exc:
            if not any(f.name in ("get_org_billing", "load_org_settings") for f in traceback.extract_tb(exc.__traceback__)):
                raise
        except psycopg.errors.UndefinedTable as exc:  # A test database made without the billing tables.
            if not any(f'relation "{name}" does not exist' in str(exc) for name in ("org_billing", "public.org_billing", "organizations", "public.organizations")):
                raise

    monkeypatch.setattr(billing, "assert_org_can_start_work", ask)
