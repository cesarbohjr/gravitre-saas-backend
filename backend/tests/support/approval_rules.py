"""For tests about something else: the workspace's approval rules haven't changed since the run was opened."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def rules_unchanged(monkeypatch):
    from app.services import run_dispatch_authority

    monkeypatch.setattr(run_dispatch_authority, "under_rules_now",
                        lambda _client, _org, run: {**run, "required_approvals": run.get("required_approvals") or 1})
