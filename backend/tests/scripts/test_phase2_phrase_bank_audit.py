"""Provider-free checks for the Phase 2 shortcut audit contract."""
import runpy
from pathlib import Path

import pytest

from app.services.intent_gateway import GatewayContext, evaluate_intent_gateway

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
