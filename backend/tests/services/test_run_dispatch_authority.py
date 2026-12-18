"""Nexus N4 gaps 2-3: what the run dispatch commit re-checks, resolved right before the commit."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import run_dispatch_authority as authority
from app.services.write_invoke_idempotency import (
    DISPATCH_DENIAL_REASONS,
    commit_run_write_dispatch,
)


class _Table:
    def __init__(self, rows):
        self.rows, self.filters = rows, {}

    def select(self, *_a):
        return self

    def eq(self, key, value):
        self.filters[key] = value
        return self

    def is_(self, key, value):
        self.filters[key] = None
        return self

    def limit(self, _n):
        return self

    def execute(self):
        return SimpleNamespace(data=[r for r in self.rows if all(r.get(k) == v for k, v in self.filters.items())])


def _client(tables):
    return SimpleNamespace(table=lambda name: _Table(tables.get(name, [])))


_RUN = {"id": "run-1", "org_id": "org-1", "workflow_id": "wf-1", "definition_snapshot": {"steps": []}}


def test_capable_roles_follow_the_saved_matrix():
    assert authority.capable_roles({}) == ["admin", "member", "owner"]
    saved = {"role_permissions": {"roles": [
        {"key": "admin", "name": "Admin", "capabilities": []},
        {"key": "member", "name": "Member", "capabilities": []},
        {"key": "viewer", "name": "Viewer", "capabilities": []},
        {"key": "reviewer", "name": "Reviewer", "capabilities": ["approve_writes"]},
    ]}}
    roles = authority.capable_roles(saved)
    assert "reviewer" in roles and "member" not in roles and "owner" in roles


def test_current_required_approvals_follows_the_workflow_policy_and_the_write_floor():
    policy = {"org_id": "org-1", "workflow_id": "wf-1", "required_approvals": 2, "approver_roles": ["admin"],
              "run_types": ["execute"]}
    client = _client({"approval_policies": [policy]})
    assert authority.current_required_approvals(client, "org-1", _RUN) == 2
    floor = {**policy, "required_approvals": 0}
    assert authority.current_required_approvals(_client({"approval_policies": [floor]}), "org-1", _RUN) == 1


def test_current_dispatch_authority_reads_the_run_and_the_settings_it_sends():
    client = _client({"workflow_runs": [_RUN], "organizations": [{"id": "org-1", "settings": {"x": 1}}]})
    got = authority.current_dispatch_authority(client, "org-1", "run-1")
    assert got.required_approvals == 1 and got.role_settings == {"x": 1} and "admin" in got.capable_roles


def test_an_unreadable_run_or_policy_is_unresolved_never_permissive():
    with pytest.raises(authority.DispatchAuthorityUnresolved):
        authority.current_dispatch_authority(_client({}), "org-1", "run-1")

    def broken(_name):
        raise RuntimeError("down")

    with pytest.raises(authority.DispatchAuthorityUnresolved):
        authority.current_dispatch_authority(SimpleNamespace(table=broken), "org-1", "run-1")


def _rpc(body, seen):
    def rpc(name, args):
        seen.append((name, args))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=body))
    return SimpleNamespace(rpc=rpc)


@pytest.mark.parametrize("reason", sorted(DISPATCH_DENIAL_REASONS))
def test_every_fence_refusal_is_a_clean_denial_not_uncertain(reason):
    seen: list = []
    result = commit_run_write_dispatch(
        _rpc({"outcome": "denied", "reason": reason}, seen), org_id="org-1", run_id="run-1",
        idempotency_key="k", claim_token="t", claim_generation=1, invoke_action="a",
        authority=authority.DispatchAuthority(2, ["admin"], {"s": 1}))
    assert (result.outcome, result.reason) == ("denied", reason)
    assert seen[0][1]["p_required_approvals"] == 2 and seen[0][1]["p_capable_roles"] == ["admin"]
    assert seen[0][1]["p_role_settings"] == {"s": 1}


def test_an_unknown_refusal_stays_uncertain():
    result = commit_run_write_dispatch(
        _rpc({"outcome": "denied", "reason": "something_else"}, []), org_id="org-1", run_id="run-1",
        idempotency_key="k", claim_token="t", claim_generation=1, invoke_action="a",
        authority=authority.DispatchAuthority(1, ["admin"], {}))
    assert result.outcome == "uncertain"
