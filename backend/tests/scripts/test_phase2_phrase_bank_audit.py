"""Provider-free checks for the Phase 2 shortcut audit contract."""
import runpy
from pathlib import Path

import pytest

from app.services.intent_gateway import GatewayContext, evaluate_intent_gateway
from tests.operators.test_agent_intelligence import intelligence  # noqa: F401

probe = runpy.run_path(str(Path(__file__).resolve().parents[3] / "scripts/verify-unified-turn-phase2-live.py"))


@pytest.mark.asyncio
@pytest.mark.parametrize("case_index,category", [(0, "greeting"), (1, "thanks"), (2, None)])
async def test_gateway_and_scoped_probe(case_index, category):
    case = probe["CASES"][case_index]
    gateway = await evaluate_intent_gateway(GatewayContext(message=case["message"]))
    if category:
        assert gateway.candidate_id == "phrase_bank"
        assert gateway.extras["category"] == category
    else:
        assert gateway.candidate_id != "phrase_bank"

    turn = {"http": 200, "assistant": "Understood."}
    judge = probe["judge_case"]
    assert "missing_shadow_audit" in judge(case, turn, None)["failures"]
    row = {"action": "intent_gateway.phrase_bank.completed",
           "metadata": {"outcome_kind": "conversational_reply", "category": "greeting"}}
    assert judge(case, turn, row)["ok"] == (category == "greeting")
    row["metadata"]["category"] = "thanks"
    assert judge(case, turn, row)["ok"] == (category == "thanks")

_GUARDED = __import__("contextvars").ContextVar("phase2_outbound_guarded", default=False)
_LOOPBACK = {"test", "testserver", "127.0.0.1", "localhost"}


def _guard_outbound(monkeypatch):
    """Refuse and record non-loopback httpx requests made by this test.

    Scoped to the calling test's context (and the tasks and threads it starts):
    a request still in flight from an earlier test in the same worker is not
    this test's and passes through (the suite-wide provider guard in
    tests/conftest.py still applies to it).
    """
    import httpx
    outbound = []
    def guard(send):
        def wrapped(self, request, *a, **kw):
            if _GUARDED.get() and request.url.host not in _LOOPBACK:
                outbound.append(request.url.host)
                raise httpx.ConnectError("outbound host refused in this test", request=request)
            return send(self, request, *a, **kw)
        return wrapped
    monkeypatch.setattr(httpx.Client, "send", guard(httpx.Client.send))
    monkeypatch.setattr(httpx.AsyncClient, "send", guard(httpx.AsyncClient.send))
    _GUARDED.set(True)
    return outbound


def _started_ms():
    """The probe's start time at the SQLite created_at default's precision (milliseconds):
    a row written in the same millisecond must not sort before it."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class AuditQuery:
    """SQLite transport for the audit writer and the probe's PostgREST operations."""
    def __init__(self, path):
        self.path = path
        self.predicates = []
        self.values = []
        self.row = None

    def insert(self, row):
        self.row = row
        return self

    def select(self, fields):
        assert fields == "action,created_at,metadata"
        return self

    def eq(self, key, value):
        assert key in {"org_id", "resource_type", "resource_id"}
        self.predicates.append(key + " = ?")
        self.values.append(value)
        return self

    def gte(self, key, value):
        assert key == "created_at"
        self.predicates.append("julianday(created_at) >= julianday(?)")
        self.values.append(value)
        return self

    def in_(self, key, values):
        assert key == "action"
        self.predicates.append("action in (" + ",".join("?" for _ in values) + ")")
        self.values.extend(values)
        return self

    def order(self, key, desc):
        assert key == "created_at" and desc
        return self

    def limit(self, count):
        assert count == 1
        return self

    def execute(self):
        import json
        import sqlite3
        from types import SimpleNamespace
        with sqlite3.connect(self.path) as conn:
            if self.row is not None:
                row = dict(self.row, metadata=json.dumps(self.row["metadata"]))
                conn.execute("insert into audit_events(org_id,actor_id,resource_id,resource_type,action,metadata) "
                             "values (:org_id,:actor_id,:resource_id,:resource_type,:action,:metadata)", row)
                return SimpleNamespace(data=[self.row])
            rows = conn.execute("select action,created_at,metadata from audit_events where "
                                + " and ".join(self.predicates) + " order by created_at desc limit 1", self.values)
            return SimpleNamespace(data=[dict(action=a, created_at=t, metadata=json.loads(m)) for a,t,m in rows])


@pytest.mark.asyncio
async def test_signed_chat_persists_phase2_audits(async_client, tmp_path, monkeypatch):
    await _signed_chat_audits(async_client, tmp_path, monkeypatch)


@pytest.mark.asyncio
@pytest.mark.parametrize("connected", [False, True], ids=["disconnected", "stale_connected"])
async def test_signed_apollo_text_turn(async_client, tmp_path, monkeypatch, connected):
    await _signed_chat_audits(async_client, tmp_path, monkeypatch, apollo_connected=connected)


async def _signed_chat_audits(async_client, tmp_path, monkeypatch, *, apollo_connected=None):
    import asyncio
    import sqlite3
    import time
    import uuid
    import jwt
    from unittest.mock import AsyncMock, MagicMock
    from app.auth.dependencies import get_environment_context, get_org_context
    from app.config import get_settings
    from app.main import app
    from app.routers import assistant
    from app.services import unified_turn_reasoning_service as reasoning
    from tests.routers.test_assistant import _settings, _mock_prepare_stream_guardrails
    from tests.operators.test_typed_live_streaming import _make_intelligence

    path = tmp_path / "audit.db"
    with sqlite3.connect(path) as conn:
        conn.execute("create table audit_events(org_id text,actor_id text,resource_id text,resource_type text,"
                     "action text, metadata text,created_at text default (strftime('%Y-%m-%dT%H:%M:%fZ','now')))")
    actor, org = str(uuid.uuid4()), str(uuid.uuid4())
    settings = _settings(unified_turn_live_enabled=True, supabase_url="http://127.0.0.1:1")
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    monkeypatch.setitem(app.dependency_overrides, get_org_context, lambda: org)
    monkeypatch.setitem(app.dependency_overrides, get_environment_context, lambda: "synthetic")
    now = int(time.time())
    token = jwt.encode(dict(sub=actor, aud=settings.jwt_audience, iss=settings.jwt_issuer,
                            iat=now, exp=now+300), settings.supabase_jwt_secret, algorithm="HS256")
    db = MagicMock()
    other = MagicMock()
    other.execute.return_value.data = []
    for method in ("select", "eq", "order", "limit", "insert", "update", "upsert", "in_", "gte", "is_"):
        getattr(other, method).return_value = other
    db.table.side_effect = lambda name: AuditQuery(path) if name == "audit_events" else other
    monkeypatch.setattr(assistant, "get_supabase_client", lambda *a: db)
    # Modules bind get_supabase_client when first imported (`from ... import`), so
    # patching the source alone only covers modules this test imports first. Patch
    # every loaded app module bound to a real client factory: the result must not
    # depend on which tests ran earlier in the worker.
    import importlib
    import sys
    importlib.import_module("app.ml.training_consent")
    factories = {importlib.import_module(name).get_supabase_client
                 for name in ("app.workflows.repository", "app.core.db", "app.billing.service")}
    for module in [m for name, m in list(sys.modules.items()) if name == "app" or name.startswith("app.")]:
        if getattr(module, "get_supabase_client", None) in factories:
            monkeypatch.setattr(module, "get_supabase_client", lambda *a, **kw: db)
    # Provider-free: turn memory embeds through OpenAI, and with an embedding RAG
    # retrieval queries its own client built from the process settings
    # (test.supabase.co). Any non-loopback HTTP request fails the test below.
    def no_embedding_provider(*a, **kw):
        raise RuntimeError("embedding provider disabled in this test")
    monkeypatch.setattr("app.rag.embedding._get_sync_openai_client", no_embedding_provider)
    # Without an embedding, documents are looked up by their words, through a client of its own.
    monkeypatch.setattr("app.rag.retrieval.create_client", lambda *a, **kw: db)
    outbound = _guard_outbound(monkeypatch)
    monkeypatch.setattr(assistant, "get_agent_intelligence", lambda: intel)
    intel = _make_intelligence()
    from app.services.intelligence_orchestrator import AssistantTurnContext
    from app.services.unified_retrieval_service import UnifiedRetrievalBundle
    from app.operators import agent_intelligence as operator
    orchestrator = MagicMock()
    orchestrator.prepare_assistant_turn = AsyncMock(return_value=AssistantTurnContext(
        retrieval=UnifiedRetrievalBundle(org_context={}), agent={"id": "assistant", "name": "Assistant"},
        connected_integrations=[], context_explanation="fixture"))
    orchestrator.finalize_confidence.return_value = {"score": 0.8, "band": "high", "needs_clarification": False}
    monkeypatch.setattr("app.services.intelligence_orchestrator.get_intelligence_orchestrator", lambda *a: orchestrator)
    company = MagicMock()
    company.get_context_for_prompt = AsyncMock(return_value="")
    monkeypatch.setattr(operator, "get_company_intelligence_orchestrator", lambda *a: company)
    org_service = MagicMock()
    org_service.get_context_bundle.return_value = ({}, "")
    monkeypatch.setattr(operator, "get_org_context_service", lambda *a: org_service)
    monkeypatch.setattr(operator, "build_entity_context_section", AsyncMock(return_value=""))
    mcp = MagicMock()
    mcp.get_enabled_tools_for_org = AsyncMock(return_value=[])
    monkeypatch.setattr("app.services.mcp_client_service.get_mcp_client_service", lambda *a: mcp)
    from tests.conftest import patch_agent_streaming_dialogue_pipeline
    from app.workflows.audit import submit_audit_off_loop
    from unittest.mock import patch
    from app.services.model_router import ModelRouter, ModelResponse
    reply = ModelResponse(provider="fixture", model="fixture", content="{}", parsed={},
                          input_tokens=0, output_tokens=0, latency_ms=0, cost_usd=0)
    monkeypatch.setattr(ModelRouter, "complete", AsyncMock(return_value=reply))
    monkeypatch.setattr("app.services.canonical_cognitive_resolution.apply_canonical_cognitive_resolution",
                        AsyncMock(side_effect=lambda **kw: (None, kw["task_state"] or {})))
    original = intel.execute_task_streaming
    errors = []
    async def capture_errors(**kwargs):
        try:
            with (patch_agent_streaming_dialogue_pipeline(),
                  patch.object(operator, "submit_audit_off_loop", submit_audit_off_loop),
                  patch("app.workflows.audit.submit_audit_off_loop", submit_audit_off_loop)):
                async for event in original(**kwargs):
                    yield event
        except Exception as exc:
            errors.append(exc)
            raise
    monkeypatch.setattr(intel, "execute_task_streaming", capture_errors)
    monkeypatch.setattr(assistant, "_build_assistant_system_prompt", lambda *a, **kw: "Test assistant")
    monkeypatch.setattr(assistant, "_persist_conversation_turn", lambda *a, **kw: None)
    monkeypatch.setattr(assistant, "load_conversation_summary", lambda *a, **kw: None)
    monkeypatch.setattr(assistant, "load_interrupted_turn", lambda *a, **kw: None)
    state = AsyncMock()
    state.ensure_owned_conversation.side_effect = lambda **kw: kw["conversation_id"]
    state.get_task_state.return_value = {}
    monkeypatch.setattr(assistant, "get_conversation_state_service", lambda *a: state)
    monkeypatch.setattr("app.services.conversation_state_service.get_conversation_state_service", lambda *a: state)
    _mock_prepare_stream_guardrails(monkeypatch)
    monkeypatch.setattr(reasoning, "run_unified_turn_shadow", AsyncMock(return_value=reasoning.UnifiedTurnShadowResult(
        outcome_kind="clarifying_question", user_message="Which address should I use?")))
    from tests.services.test_shortcut_scoped_audits import _row
    from app.services.connector_status_reply_service import answer_connector_status_question
    inventory = [_row("gmail"), _row("slack", executable=False), _row("gmail")]
    monkeypatch.setattr("app.services.assistant_tools.tool_connector_status",
                        lambda *a, **kw: {"connectors": inventory})
    connector_case = next(c for c in probe["CASES"] if c["id"] == "imperfect_connectr")
    cases = [*probe["CASES"][:4], connector_case]
    if apollo_connected is not None:
        from app.services.chat_connector_execution_service import ChatConnectorExecutionService
        from app.services.tool_registry import ToolRegistry
        from tests.services.test_unified_turn_live_connect_first import PLAIN, _expected_connect_message

        cases = [{"id": "apollo_list_write", "message": PLAIN}]
        # Start with an empty snapshot and text only, as in the original failure.
        shadow = AsyncMock(return_value=reasoning.UnifiedTurnShadowResult(
            outcome_kind="conversational_reply", user_message="I can help with that list.",
            connected_integrations=[], model="fixture"))
        monkeypatch.setattr(reasoning, "run_unified_turn_shadow", shadow)
        checks = []

        def inventory_read(client, org_id, environment_name="production", *, force_live=False, action_key=None):
            if action_key == "apollo.lists.create":
                checks.append((client is db, org_id, environment_name, force_live))
                return ["apollo"] if apollo_connected else []
            return []

        monkeypatch.setattr(ToolRegistry, "list_connected_integrations", staticmethod(inventory_read))
        dispatch = AsyncMock(side_effect=AssertionError("proposal must not execute"))
        for cls, method in ((ToolRegistry, "execute_tool"), (ToolRegistry, "execute_invoke_action"),
                            (ChatConnectorExecutionService, "execute_confirmed_task"),
                            (ChatConnectorExecutionService, "execute_plan")):
            monkeypatch.setattr(cls, method, dispatch)
        approvals = MagicMock()
        db.table.side_effect = lambda name: (AuditQuery(path) if name == "audit_events" else
                                            approvals if name in {"approvals", "run_approvals"} else other)
        for method in ("select", "eq", "limit", "order", "insert", "upsert", "update"):
            getattr(approvals, method).return_value = approvals
        approvals.execute.return_value.data = []

    for case in cases:
        # Kept as the app keeps it: marked with the environment this chat is in.
        seed = case.get("seed", {})
        state.get_task_state.return_value = {**seed, "pending_task": {**seed["pending_task"], "environment_name": "synthetic"}} if seed.get("pending_task") else seed
        conv = str(uuid.uuid4())
        body = dict(messages=[dict(role="user", content=case["message"])], conversation_id=conv,
                    org_id=org, preferred_persona="default", mode=case.get("mode", "standard"))
        assert (await async_client.post("/api/assistant/chat", json=body)).status_code == 401
        started = _started_ms()
        response = await asyncio.wait_for(async_client.post("/api/assistant/chat", json=body, headers={"Authorization": "Bearer " + token}), timeout=45)
        assert response.status_code == 200, response.text[:300]
        if errors:
            raise errors[0]
        parsed = probe["parse_sse"](response.text)
        assert parsed["assistant"], response.text[-500:]
        row = await asyncio.to_thread(probe["fetch_shadow_audit"], db, org_id=org, conversation_id=conv,
                                      after_iso=started, phrase_category=case.get("phrase_category"),
                                      pending_status=case["id"] == "status_check_pending",
                                      connector_status=case is connector_case)
        assert row, case["id"]
        if case is connector_case:
            expected = answer_connector_status_question(case["message"], client=db, org_id=org, settings=settings)
            assert parsed["assistant"].strip() == expected.text
            assert row["metadata"]["connector_types"] == ["gmail", "slack"]
            assert row["metadata"]["connector_count"] == len(inventory)
            assert row["metadata"]["state"] == expected.state.value
        if apollo_connected is not None:
            shadow.assert_awaited_once()
            assert checks == [(True, org, "synthetic", True)]
            assert row["action"] == "unified_turn.live.completed"
            metadata = row["metadata"]
            expected = "connector_tool_proposal" if apollo_connected else "connector_connect_to_run"
            assert metadata["live_served"] is True and metadata["outcome_kind"] == expected
            assert not metadata.get("fallthrough_reason")
            assert any((entry.get("routing") or {}).get("unifiedOutcomeKind") == expected for entry in parsed["intel"])
            dispatch.assert_not_called()
            for method in ("insert", "upsert", "update", "delete"):
                getattr(approvals, method).assert_not_called()
            proposals = [patch["pending_task"] for call in state.update_task_state.await_args_list
                         for patch in (*call.args, *call.kwargs.values())
                         if isinstance(patch, dict) and patch.get("pending_task")]
            if apollo_connected:
                assert metadata["tool_invoke_action"] == "apollo.lists.create"
                assert metadata["requires_write_approval"] is True
                assert parsed["assistant"] != _expected_connect_message()
                proposal, = proposals
                assert proposal["status"] == "awaiting_confirm"
                assert proposal["params"]["invoke_action"] == "apollo.lists.create"
            else:
                assert parsed["assistant"] == _expected_connect_message()
                assert not proposals and not metadata.get("tool_invoke_action")
                assert not metadata.get("requires_write_approval")
        else:
            verdict = probe["judge_case"](case, {"http": 200, "assistant": parsed["assistant"]}, row)
            assert verdict["ok"], verdict["failures"]
        if case.get("phrase_category"):
            assert row["action"] == "intent_gateway.phrase_bank.completed"
        if case["id"] == "email_intent_no_catalog_dump":
            mapper = runpy.run_path(str(Path(__file__).resolve().parents[3] / "scripts/verify-unified-turn-phase4-live.py"))
            assert mapper["MAPPER_MESSAGE"] == case["message"]
            assert mapper["served_by_live_mapper"]({"http": response.status_code, "action": row["action"],
                                                     "live_served": row["metadata"].get("live_served")})
        with sqlite3.connect(path) as conn:
            assert conn.execute("select actor_id from audit_events where org_id=? and resource_id=? and action=?",
                                (org, conv, row["action"])).fetchall() == [(actor,)]
    assert outbound == [], sorted(set(outbound))


def test_standing_persona_requires_complete_text_and_fixed_unified_coverage():
    scorer = runpy.run_path(str(Path(__file__).resolve().parents[3] / "scripts/verify-unified-turn-persona-drift-live.py"))
    action = "unified_turn.live.completed"
    def replay(missing=0, bad_text=None):
        rows = []
        for i, msg in enumerate(scorer["PROMPTS"] * 3):
            audit = None
            if msg not in scorer["SHORTCUT_PROMPTS"]:
                if missing:
                    missing -= 1
                else:
                    audit = {"action": action, "metadata": {"user_message": "Understood."}}
            rows.append(scorer["score_turn"](i + 1, msg, 200,
                        "Thanks so much!!" if i == bad_text else "Understood.", audit, action))
        return rows
    summarize = scorer["summarize"]
    rows = replay()
    assert summarize(rows) == {"verdict": "PASS", "unified_required": 18, "unified_passed": 18,
                               "shortcut_text_turns": 12, "passed": 30}
    assert all(r["audit_outcome"] is None for r in rows if r["expected_path"] == "shortcut")
    assert summarize(replay(missing=3))["verdict"] == "PASS"
    assert summarize(replay(missing=4))["verdict"] == "FAIL"
    assert summarize(rows[:-1])["verdict"] == "FAIL"
    for i in range(30):
        assert summarize(replay(bad_text=i))["verdict"] == "FAIL"


def test_phase2_pending_status_checks_observed_seed():
    from app.services.action_lifecycle import recent_write_status_turn
    case = next(c for c in probe["CASES"] if c["id"] == "status_check_pending")
    follow = recent_write_status_turn(case["message"], case["seed"])
    row = {"action": "action_lifecycle.write_status.answered", "metadata": follow["status_evidence"]}
    turn = {"http": 200, "assistant": "It is waiting for approval."}
    judge = probe["judge_case"]
    assert judge(case, turn, row)["ok"]
    assert judge(case, turn, row)["shadow_outcome"] is None
    for key in ("pending_task_type", "pending_task_status", "pending_invoke_action"):
        assert not judge(case, turn, dict(row, metadata={**row["metadata"], key: "different"}))["ok"]
    # Stage and observation: the probe's expectation is what the backend derives for
    # the seed, and any other value, or a missing or non-bool one, fails.
    from app.services.action_lifecycle import semantic_stage_from_state
    expected = case["expected_status_evidence"]
    assert expected["stage"] == semantic_stage_from_state(case["seed"])
    assert {k: row["metadata"][k] for k in expected} == expected
    for change in (dict(stage="EXECUTING"), dict(stage="COMPLETED"), dict(stage=None),
                   dict(observation_present=True), dict(observation_present=0),
                   dict(observation_present=None)):
        verdict = judge(case, turn, dict(row, metadata={**row["metadata"], **change}))
        assert verdict["failures"] == ["pending_status_stage_mismatch"], change
    for key in expected:
        trimmed = {k: v for k, v in row["metadata"].items() if k != key}
        assert judge(case, turn, dict(row, metadata=trimmed))["failures"] == ["pending_status_stage_mismatch"]
    assert not judge(case, turn, dict(row, action="unified_turn.live.completed"))["ok"]
    assert not judge(case, turn, None)["ok"]


def test_phase2_connector_status_checks_pinned():
    case = next(c for c in probe["CASES"] if c["id"] == "imperfect_connectr")
    meta = {"lookup": "getConnectorStatus", "connector_types": ["gmail", "slack"], "connector_count": 3}
    row = {"action": "intent_gateway.connector_status.completed", "metadata": meta}
    turn = {"http": 200, "assistant": "Slack is connected."}
    judge = probe["judge_case"]
    assert judge(case, turn, row)["ok"]
    assert judge(case, turn, dict(row, metadata=dict(meta, connector_types=[], connector_count=0)))["ok"]
    for change in (dict(connector_types=["slack", "gmail"]), dict(connector_types=["gmail", "gmail"]),
                   dict(connector_types=["gmail", ""]), dict(connector_types="gmail"),
                   dict(connector_count=1), dict(connector_count="3"), dict(connector_count=True),
                   dict(connector_types=[], connector_count=2), dict(connector_count=0),
                   dict(lookup="listConnectors")):
        verdict = judge(case, turn, dict(row, metadata=dict(meta, **change)))
        assert "connector_status_evidence_mismatch" in verdict["failures"], change
    for bad_row, bad_turn in ((dict(row, action="unified_turn.live.completed"), turn),
                              (row, dict(turn, assistant="  "))):
        assert "connector_status_evidence_mismatch" in judge(case, bad_turn, bad_row)["failures"]
    assert "missing_shadow_audit" in judge(case, turn, None)["failures"]


def _refusal_row(availability=None):
    from app.services.chat_connector_execution_service import availability_facts
    return {"action": "connector_action.execution.refused", "metadata": {
        "integration": "gmail", "invoke_action": "gmail.messages.send",
        "pending_task_type": "connector_action", "pending_task_status": "awaiting_confirm",
        "run_id": "run-1", "error_code": "connector_not_connected", **availability_facts(availability)}}


@pytest.mark.parametrize("case_id", ["imperfect_aprove_pending", "imperfect_voice_filler_aprove"])
def test_phase2_approve_refusal_matches_seed_availability(case_id):
    import copy
    case = next(c for c in probe["CASES"] if c["id"] == case_id)
    assert case["refusal_expected"] and case["seed"] is probe["GMAIL_PENDING_SEED"]
    judge = probe["judge_case"]
    turn = {"http": 200, "assistant": "I couldn't complete that: Connect Gmail in Settings and I can run this."}
    row, after = _refusal_row(), copy.deepcopy(case["seed"])
    verdict = judge(case, turn, None, refusal=row, task_state_after=after)
    assert verdict["ok"], verdict["failures"]
    assert (verdict["coverage"], verdict["evidence_path"], verdict["shadow_outcome"]) == (
        "classical_refusal", "connector_action.execution.refused", None)
    assert not verdict["shadow_audit_missing"]
    # Without the refusal audit the case is held to the unified-turn evidence.
    assert "missing_shadow_audit" in judge(case, turn, None, task_state_after=after)["failures"]
    shadow = {"action": "unified_turn.live.completed", "metadata": {"outcome_kind": "clarifying_question"}}
    assert judge(case, turn, shadow)["coverage"] == "unified_turn"

    def failures(meta_change=None, state=after, refusal=row):
        refusal = dict(refusal, metadata={**refusal["metadata"], **(meta_change or {})})
        return judge(case, turn, None, refusal=refusal, task_state_after=state)["failures"]
    for change in (dict(invoke_action="slack.chat.postMessage"), dict(integration="slack"),
                   dict(pending_task_type="assignment"), dict(pending_task_status="executing")):
        assert failures(change) == ["refusal_action_mismatch"], change
    assert failures(refusal=dict(row, action="workflow.execute.failed")) == ["refusal_action_mismatch"]
    # Matching on error_code alone is not enough: the availability facts must match.
    for change in (dict(availability_error_code="auth_expired"), dict(availability_found=True),
                   dict(availability_found=None), dict(execution_available=True),
                   dict(execution_available=None)):
        assert failures(change) == ["refusal_availability_mismatch"], change
    for state in (None, {}, {"pending_task": None},
                  {"pending_task": dict(after["pending_task"], status="executing")},
                  {"pending_task": dict(after["pending_task"], type="assignment")},
                  {"pending_task": dict(after["pending_task"], params={"invoke_action": "gmail.drafts.create"})}):
        assert failures(state=state) == ["pending_task_not_preserved"], state

    # A run that expects an expired token, not a missing connection.
    globs = probe["judge_refusal"].__globals__
    expired = _refusal_row({"execution_available": False, "auth_status": "auth_expired",
                            "blocking_reason": "token_expired"})
    assert failures(refusal=expired) == ["refusal_availability_mismatch"]
    saved = globs["APPROVE_EXPECTED_AVAILABILITY"]
    try:
        globs["APPROVE_EXPECTED_AVAILABILITY"] = "auth_expired"
        assert failures(refusal=expired) == []
        assert failures() == ["refusal_availability_mismatch"]
    finally:
        globs["APPROVE_EXPECTED_AVAILABILITY"] = saved


@pytest.mark.asyncio
@pytest.mark.parametrize("case_id", ["imperfect_aprove_pending", "imperfect_voice_filler_aprove"])
async def test_phase2_approve_refusal_from_the_classical_turn(intelligence, monkeypatch, case_id):  # noqa: F811
    """Fixture replay: the probe's approve case through execute_task_streaming with no
    Gmail availability row (Core's deterministic helper, e552d6b95). The refusal the
    turn writes, and the task state its patches leave, satisfy the probe's matching."""
    import copy
    from unittest.mock import MagicMock
    import tests.services.test_shortcut_scoped_audits as scoped
    from tests.services.test_execution_refused_audit import _approve
    outbound = _guard_outbound(monkeypatch)
    services = []
    class Recorded(MagicMock):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            services.append(self)
    # _stream builds the conversation-state service from this name; record it so
    # the patches the turn saved can be replayed onto the seed.
    monkeypatch.setattr(scoped, "MagicMock", Recorded)
    case = next(c for c in probe["CASES"] if c["id"] == case_id)
    done, submitted = await _approve(intelligence, availability=None, state=copy.deepcopy(case["seed"]),
                                     query=case["message"])
    refusals = [a for a in submitted if a.get("action") == probe["REFUSED_ACTION"]]
    assert len(refusals) == 1 and refusals[0]["resource_type"] == "conversation", done.full_content
    state_service = services[0]
    assert state_service.update_task_state_from.call_count == 0
    assert state_service.compare_and_set_pending_status.call_count == 0
    after = copy.deepcopy(case["seed"])
    for call in state_service.update_task_state.await_args_list:
        after.update(call.args[2] if len(call.args) > 2 else call.kwargs["updates"])
    verdict = probe["judge_case"](case, {"http": 200, "assistant": done.full_content}, None,
                                  refusal={"action": refusals[0]["action"], "metadata": refusals[0]["metadata"]},
                                  task_state_after=after)
    assert verdict["ok"], verdict["failures"]
    assert verdict["coverage"] == "classical_refusal"
    assert outbound == [], sorted(set(outbound))

def test_phase2_refusal_fetch_reads_only_this_conversations_refusal(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setattr("time.sleep", lambda _s: None)
    path = tmp_path / "audit.db"
    with sqlite3.connect(path) as conn:
        conn.execute("create table audit_events(org_id text,actor_id text,resource_id text,resource_type text,"
                     "action text, metadata text,created_at text default (strftime('%Y-%m-%dT%H:%M:%fZ','now')))")
    db = type("Db", (), {"table": lambda self, name: AuditQuery(path)})()
    started = _started_ms()
    def write(conv, action, **meta):
        db.table("audit_events").insert(dict(org_id="org", actor_id="u", resource_id=conv,
                                             resource_type="conversation", action=action, metadata=meta)).execute()
    fetch = probe["fetch_shadow_audit"]
    write("conv", "unified_turn.live.completed", outcome_kind="clarifying_question")
    write("other", "connector_action.execution.refused", invoke_action="gmail.messages.send")
    assert fetch(db, org_id="org", conversation_id="conv", after_iso=started, refused_write=True) is None
    assert fetch(db, org_id="org", conversation_id="conv", after_iso=started)["action"] == "unified_turn.live.completed"
    write("conv", "connector_action.execution.refused", invoke_action="gmail.messages.send")
    row = fetch(db, org_id="org", conversation_id="conv", after_iso=started, refused_write=True)
    assert row["action"] == "connector_action.execution.refused"
    assert row["metadata"] == {"invoke_action": "gmail.messages.send"}
    assert fetch(db, org_id="org", conversation_id="conv", after_iso=started)["action"] == "unified_turn.live.completed"


@pytest.mark.asyncio
async def test_outbound_guard_is_scoped_to_the_calling_test(monkeypatch):
    import asyncio
    import contextvars
    import httpx
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    def fetch():
        with httpx.Client(transport=transport) as client:
            return client.get("https://test.supabase.co/rest/v1/x").status_code
    outbound = _guard_outbound(monkeypatch)
    # A request from a context the test did not start (an earlier test's leftover
    # task or thread) is not this test's: it passes through.
    assert contextvars.Context().run(fetch) == 200
    assert outbound == []
    # The test's own requests, and those of the threads it starts, are refused.
    with pytest.raises(httpx.ConnectError):
        fetch()
    with pytest.raises(httpx.ConnectError):
        await asyncio.to_thread(fetch)
    assert outbound == ["test.supabase.co", "test.supabase.co"]


def test_failed_model_call_exports_its_error_code_not_its_text():
    case = next(c for c in probe["CASES"] if c["id"] == "imperfect_creaet_list")
    row = {"action": "unified_turn.live.fallthrough",
           "metadata": {"outcome_kind": "error", "error": "RateLimitError",
                        "fallthrough_reason": "outcome_error", "live_served": False}}
    verdict = probe["judge_case"](case, {"http": 200, "assistant": "Sure."}, row)
    assert "shadow_outcome:error" in verdict["failures"]
    assert (verdict["shadow_outcome"], verdict["shadow_error"], verdict["fallthrough_reason"]) == (
        "error", "RateLimitError", "outcome_error")
    assert probe["judge_case"](case, {"http": 200, "assistant": "Sure."}, None)["shadow_error"] is None


def test_exception_text_in_the_audit_error_is_dropped():
    case = next(c for c in probe["CASES"] if c["id"] == "imperfect_creaet_list")
    row = {"action": "unified_turn.live.fallthrough",
           "metadata": {"outcome_kind": "error", "error": "provider said: key sk-private-never-export",
                        "fallthrough_reason": "outcome_error", "live_served": False}}
    verdict = probe["judge_case"](case, {"http": 200, "assistant": "Sure."}, row)
    assert verdict["shadow_error"] == "unredacted_text_dropped"
    assert "private" not in repr({k: v for k, v in verdict.items() if k != "shadow"})

