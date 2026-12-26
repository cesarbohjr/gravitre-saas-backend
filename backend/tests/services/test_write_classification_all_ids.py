"""CH-61: one tool gets one write classification, whichever of its ids is called."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.config import get_settings
from app.connectors.action_catalog.action_id_aliases import ACTION_ID_ALIASES
from app.connectors.action_catalog.tool_aliases import REGISTRY_ACTION_ALIASES, equivalent_action_ids
from app.services import tool_service
from app.services.canvas_write_gate import definition_has_catalog_write_steps
from app.services.catalog_write_authority import invoke_action_requires_write_approval
from app.services.connector_execution_matrix import build_connector_execution_matrix
from app.services.tool_types import ToolContext, ToolValidationError

SHORT_WRITES = ("sheets.values.append", "sheets.values.batch_update", "docs.documents.batch_update",
                "docs.documents.replace_text", "docs.documents.insert_table", "calendar.events.quick_add",
                "calendar.batch.events", "drive.batch.permissions")


def _all_ids():
    ids = {*tool_service._TOOL_REGISTRY, *(e.action_key for e in build_connector_execution_matrix()),
           *ACTION_ID_ALIASES, *ACTION_ID_ALIASES.values(), *REGISTRY_ACTION_ALIASES, *REGISTRY_ACTION_ALIASES.values()}
    return ids | {name for action in ids for name in equivalent_action_ids(action)}


def test_every_id_of_a_tool_classifies_the_same():
    ids = _all_ids()
    assert len(ids) > 800
    assert [a for a in sorted(ids)
            if len({invoke_action_requires_write_approval(n) for n in equivalent_action_ids(a)}) > 1] == []


@pytest.mark.parametrize("action", SHORT_WRITES)
def test_short_named_writes_need_approval(action):
    assert invoke_action_requires_write_approval(action)
    assert definition_has_catalog_write_steps({"steps": [{"type": "invoke_tool", "config": {"action": action}}]})
    ctx = ToolContext(settings=get_settings(), client=object(), org_id="00000000-0000-4000-8000-000000000001",
                      actor_id="00000000-0000-4000-8000-000000000003", environment_name="production",
                      autonomous_write_guarded=True)
    with patch.dict(tool_service._TOOL_REGISTRY, {action: lambda *_a: pytest.fail("provider reached")}), \
            patch.object(tool_service, "_write_tool_audit"), pytest.raises(ToolValidationError) as refused:
        tool_service.invoke_tool(ctx, action, {})
    assert refused.value.code == "autonomous_write_approval_required"


@pytest.mark.parametrize("action", ["sheets.values.get", "docs.documents.get", "calendar.events.list",
                                    "outlook.messages.list", "drive.files.list"])
def test_reads_stay_reads(action):
    assert not invoke_action_requires_write_approval(action)
