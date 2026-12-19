"""An approval policy lookup for a run with no workflow (CH-73).

An agent's task run has no workflow_id. The workflow-specific lookup used to
filter the uuid column with an empty string, which the database rejects, so
the run dispatch authority could not resolve and every approved agent write
was refused. With no workflow the lookup goes straight to the org default.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.workflows.policy import resolve_policy


class _Query:
    def __init__(self, rows_by_workflow, calls):
        self._rows, self._calls, self._filters = rows_by_workflow, calls, {}

    def select(self, *_):
        return self

    def eq(self, name, value):
        if name == "workflow_id":
            # The database refuses a non-uuid value for this column.
            if not str(value or "").strip():
                raise ValueError('invalid input syntax for type uuid: ""')
        self._filters[name] = value
        return self

    def is_(self, name, value):
        self._filters[name] = None
        return self

    def limit(self, *_):
        return self

    def execute(self):
        self._calls.append(dict(self._filters))
        return SimpleNamespace(data=self._rows.get(self._filters.get("workflow_id"), []))


class _Client:
    def __init__(self, rows_by_workflow):
        self.calls = []
        self._rows = rows_by_workflow

    def table(self, name):
        assert name == "approval_policies"
        return _Query(self._rows, self.calls)


ORG = "11111111-1111-4111-8111-111111111111"
WF = "22222222-2222-4222-8222-222222222222"


@pytest.mark.parametrize("workflow_id", ["", None, "   "])
def test_no_workflow_uses_the_org_default_without_a_workflow_lookup(workflow_id):
    client = _Client({None: [{"required_approvals": 2, "approver_roles": ["admin"], "run_types": ["execute"]}]})
    required, roles = resolve_policy(client, ORG, workflow_id, "execute")
    assert (required, roles) == (2, ["admin"])
    assert all("workflow_id" not in call or call["workflow_id"] is None for call in client.calls)


def test_no_workflow_and_no_org_default_is_the_safe_default():
    from app.workflows.policy import SAFE_DEFAULT_APPROVER_ROLES, SAFE_DEFAULT_REQUIRED_APPROVALS

    required, roles = resolve_policy(_Client({}), ORG, "", "execute")
    assert (required, list(roles)) == (SAFE_DEFAULT_REQUIRED_APPROVALS, list(SAFE_DEFAULT_APPROVER_ROLES))


def test_a_workflow_policy_still_wins_over_the_org_default():
    client = _Client({
        WF: [{"required_approvals": 3, "approver_roles": ["owner"], "run_types": ["execute"]}],
        None: [{"required_approvals": 1, "approver_roles": ["admin"], "run_types": ["execute"]}],
    })
    assert resolve_policy(client, ORG, WF, "execute") == (3, ["owner"])
