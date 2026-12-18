from unittest.mock import MagicMock

import pytest

from app.services.pipecat_voice import low_usage_route as lur

ORG = "00000000-0000-4000-8000-000000000001"


@pytest.mark.parametrize(("stored", "reason"), [
    ({"model": "auto"}, None),
    ({"model": "gpt-5.5"}, "agent_model_pinned"),
    ({"model": "auto", "trained_model_id": "trained"}, "agent_fine_tuned"),
    ({"model": "auto", "config": {"model": "gpt-5.5"}}, "agent_model_pinned"),
    (None, "agent_model_unknown"),
])
def test_pcm_session_agent_model_gate(monkeypatch, stored, reason):
    from app.routers import pipecat_voice as socket

    client = MagicMock()
    query = client.table.return_value
    query.eq.return_value = query
    query.limit.return_value = query

    def select(columns):
        row = {"id": "agent", **(stored or {})}
        query.execute.return_value.data = [
            {key: row.get(key) for key in columns.split(",")}
        ] if stored is not None else []
        return query

    query.select.side_effect = select
    for name, result in [
        ("get_supabase_client", client), ("list_member_org_ids", [ORG]),
        ("is_platform_admin", False), ("assert_voice_org_enabled", {}),
        ("resolve_seat_context", object()), ("assert_agent_voice_use", None),
    ]:
        monkeypatch.setattr(socket, name, MagicMock(return_value=result))
    policy_client = MagicMock()
    policy_client.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [{"settings": {}}]
    session = socket._resolve_session_access(
        object(), user_id="owner", requested_org=ORG, agent_id="agent"
    )
    assert lur.small_lane_block_reason(session["agent"], org_id=ORG, client=policy_client) == reason
