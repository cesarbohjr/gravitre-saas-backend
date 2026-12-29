"""What a chat turn saves after its reply must not freeze every other request while it waits for a provider."""
from __future__ import annotations

import threading
from unittest.mock import patch

from app.services.cognitive_loop_controller import CognitiveLoopController, CognitiveLoopTrace
from app.services.cognitive_turn_kernel import CognitiveTurnContext, CognitiveTurnRequest, get_cognitive_turn_kernel


async def test_memories_are_saved_away_from_the_loop():
    where = []

    def promote(*_a, **_k):
        where.append(threading.current_thread())
        return [{"id": "saved"}]
    request = CognitiveTurnRequest(org_id="org", user_id="u", message="Remember the plan", client=object())
    with patch("app.services.workspace_memory_service.promote_turn_memories", promote), \
            patch("app.services.workspace_memory_service.extract_typed_memories_from_act", return_value=[{"content": "x"}]):
        done = await get_cognitive_turn_kernel().run_learn(request, CognitiveTurnContext(turn_id="t"), act_result={"confirmed": True})
    assert done.learn["promoted_memory_ids"] == ["saved"]
    assert where and where[0] is not threading.main_thread()


async def test_the_audit_of_a_finished_turn_is_written_away_from_the_loop():
    where = []
    with patch.object(CognitiveLoopController, "_emit_completed_audit", lambda *_a, **_k: where.append(threading.current_thread())):
        controller = CognitiveLoopController()
        trace = CognitiveLoopTrace(loop_id="l", message="m", spoken_mode=False, operator_task=False)
        await controller.observe_and_learn(trace, request=None, cognitive_ctx=None, org_id="org", user_id="u")
    assert where and where[0] is not threading.main_thread()
