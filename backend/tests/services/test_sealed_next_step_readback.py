"""Ordinary completion must read the exact approved field, even on a projecting source."""
from types import SimpleNamespace
from unittest.mock import patch

from app.services import sealed_read_execution
from app.services.outcome_verification import verify_sealed_write_readback


def test_ordinary_next_step_sealed_projection():
    ctx = SimpleNamespace(connector_id="fixture", step_id="fix-deal")
    change = {"hs_next_step": "Schedule a follow-up"}
    args = {"connector_id": ctx.connector_id, "deal_id": "9001000", "properties": change}

    def verify(payload, connector="fixture"):
        def read(context, action, params):
            # Like the ordinary connector, omit hs_next_step unless explicitly requested.
            deal = {**payload, "properties": {
                k: v for k, v in payload["properties"].items() if k in params.get("properties", [])
            }}
            return SimpleNamespace(success=True, action=action, connector_id=connector, data={"deal": deal})

        with patch.object(sealed_read_execution, "invoke_compiled_read", side_effect=read) as reader:
            evidence = verify_sealed_write_readback(
                ctx=ctx, invoke_action="hubspot.deals.update", sealed_args=args, result_data={"id": "9001000"},
            )
        reader.assert_called_once_with(ctx, "hubspot.deals.get", {
            "connector_id": ctx.connector_id, "deal_id": "9001000", "properties": ["hs_next_step"],
        })
        return evidence.verified

    exact = {"id": "9001000", "properties": change}
    assert verify(exact)
    assert not verify(exact, "other")
    assert not verify({**exact, "id": "9001001"})
    assert not verify({**exact, "properties": {}, "metadata": change})
    assert not verify({**exact, "properties": {"hs_next_step": "Schedule a follow-up "}})
