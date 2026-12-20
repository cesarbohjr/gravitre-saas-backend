"""Deterministic replay of the nine Phase 2 failures in run 50582886327.

From 04:56:55 UTC the provider rejected every model call with a 400
(``BadRequestError``). This replays those nine cases provider-free: the real
unified-turn runner gets a client whose call raises a ``BadRequestError``, the
real live-fallthrough audit writer records the turn, and the Phase 2 judge
grades the stored row. It reproduces the live result exactly: outcome
``error``, ``fallthrough_reason`` ``outcome_error``, ``live_served`` false and
the failure ``shadow_outcome:error``. A control with a working model shows the
same cases do not fail that way. This proves the failure mechanism only; it is
not live acceptance and grades nothing.
"""
import runpy
import socket
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services import unified_turn_reasoning_service as reasoning
from app.services.narrowed_tools import mark_narrowed

probe = runpy.run_path(str(Path(__file__).resolve().parents[3] / "scripts/verify-unified-turn-phase2-live.py"))

FAILED_IN_RUN = (
    "imperfect_creaet_list", "imperfect_mix_hubspot_creatd", "imperfect_missing_to_words",
    "imperfect_disordered_hubspot", "imperfect_doubled_drafte", "imperfect_adjacent_senf_mesage",
    "imperfect_thansk_then_task", "imperfect_voice_um_email", "imperfect_voice_runon_list",
)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Offline by construction: refuse and count every outbound connection.

    The token counter would otherwise fetch a tiktoken encoding over the network
    (both through ``_get_encoding`` and through ``tiktoken.encoding_for_model``);
    its own fallback (len // 4) is used instead.
    """
    attempts = []

    def refuse(self, address, *args, **kwargs):
        attempts.append(address)
        raise ConnectionRefusedError("outbound connections are disabled in this test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    from app.services import real_token_counter

    monkeypatch.setattr(real_token_counter, "_get_encoding", lambda name: None)

    def no_model_encoding(model):
        # encoding_for_model loads the encoding itself, outside _get_encoding.
        raise KeyError("encoding lookup disabled in this test")

    import tiktoken

    monkeypatch.setattr(tiktoken, "encoding_for_model", no_model_encoding)
    yield
    assert attempts == [], f"{len(attempts)} outbound connection attempt(s)"


class BadRequestError(Exception):
    """Same class name and status as the provider SDK's 400; no SDK needed."""

    status_code = 400


def _settings():
    return MagicMock(
        unified_turn_shadow_enabled=True, unified_turn_shadow_max_tools=24,
        unified_turn_embedding_tool_retrieval=False, unified_turn_task_max_tools=16,
        unified_turn_task_model_tier="", openai_api_key="sk-test",
    )


def _client(fail: bool):
    async def create(**kwargs):
        if fail:
            raise BadRequestError("provider body never exported")

        async def gen():
            yield SimpleNamespace(choices=[SimpleNamespace(
                delta=SimpleNamespace(content="Sure, I can help with that.", tool_calls=None))])
        return gen()

    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=create)
    return client


async def _replay(case, *, fail: bool):
    router = MagicMock()
    router._openai = _client(fail)
    narrowed = mark_narrowed([], stats={"visibleTools": 0}, source="narrow_tools_for_turn")
    with patch.object(reasoning, "get_tool_registry") as registry, \
            patch.object(reasoning, "get_model_router", return_value=router), \
            patch.object(reasoning, "narrow_tools_for_turn", return_value=(narrowed, {"visibleTools": 0})):
        registry.return_value.get_tools_for_agent.return_value = []
        result = await reasoning.run_unified_turn_shadow(
            org_id="org", user_id="user", conversation_id="conv", message=case["message"],
            task_state=dict(case.get("seed") or {}), conversation_history=[],
            connected_integrations=[], settings=_settings(), spoken_mode=False,
        )
    # The live text path for an error outcome (unified_turn_reasoning_service:2614).
    if result.outcome_kind in {"skipped", "error"}:
        reasoning._mark_live_fallthrough(result, f"outcome_{result.outcome_kind}")
    written = []
    with patch("app.workflows.audit.write_audit_event",
               side_effect=lambda client, org, actor, action, rtype, rid, meta: written.append((action, meta))):
        reasoning.emit_unified_turn_shadow_audit(
            client=MagicMock(), org_id="org", actor_id="user", conversation_id="conv", result=result)
    assert len(written) == 1
    action, meta = written[0]
    row = {"action": action, "metadata": meta}
    verdict = probe["judge_case"](case, {"http": 200, "assistant": "Sure, I can help with that."}, row)
    return result, row, verdict


@pytest.mark.asyncio
@pytest.mark.parametrize("case_id", FAILED_IN_RUN)
async def test_provider_400_reproduces_the_live_phase2_failure(case_id):
    case = next(c for c in probe["CASES"] if c["id"] == case_id)
    result, row, verdict = await _replay(case, fail=True)
    assert (result.outcome_kind, result.error) == ("error", "BadRequestError")
    assert row["action"] == "unified_turn.live.fallthrough"
    assert (row["metadata"]["fallthrough_reason"], row["metadata"]["live_served"]) == ("outcome_error", False)
    assert "provider body" not in repr(row)
    assert "shadow_outcome:error" in verdict["failures"]
    assert (verdict["shadow_outcome"], verdict["shadow_error"], verdict["live_served"]) == (
        "error", "BadRequestError", False)


@pytest.mark.asyncio
@pytest.mark.parametrize("case_id", FAILED_IN_RUN)
async def test_a_working_model_does_not_fail_the_same_way(case_id):
    case = next(c for c in probe["CASES"] if c["id"] == case_id)
    result, _row, verdict = await _replay(case, fail=False)
    assert result.outcome_kind != "error"
    assert "shadow_outcome:error" not in verdict["failures"]
    assert verdict["shadow_error"] is None
