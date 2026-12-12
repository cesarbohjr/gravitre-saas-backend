"""ensure_active_workflow_version writes the zero-approval demo policy only when asked."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


@pytest.mark.parametrize("demo, expected_policy_writes", [(True, 1), (False, 0)])
def test_demo_execute_policy_is_optional(demo, expected_policy_writes):
    from app.services import vertical_workflow_helper as helper

    client = MagicMock()
    with patch.object(helper, "get_next_workflow_version_number", return_value=1), patch.object(
        helper, "create_workflow_version", return_value={"id": "version-1"}
    ), patch.object(helper, "set_active_workflow_version") as activate, patch.object(
        helper, "ensure_demo_execute_policy"
    ) as policy:
        version_id = helper.ensure_active_workflow_version(
            client, "org-1", "wf-1", {"steps": []}, actor_id="user-1", demo_execute_policy=demo
        )

    assert version_id == "version-1"
    activate.assert_called_once()
    assert policy.call_count == expected_policy_writes


def test_demo_execute_policy_defaults_on_for_existing_callers():
    from app.services import vertical_workflow_helper as helper

    with patch.object(helper, "get_next_workflow_version_number", return_value=1), patch.object(
        helper, "create_workflow_version", return_value={"id": "version-1"}
    ), patch.object(helper, "set_active_workflow_version"), patch.object(
        helper, "ensure_demo_execute_policy"
    ) as policy:
        helper.ensure_active_workflow_version(MagicMock(), "org-1", "wf-1", {"steps": []})

    policy.assert_called_once()
