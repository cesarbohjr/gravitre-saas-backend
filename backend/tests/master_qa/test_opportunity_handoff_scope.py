"""Workspace identity cannot be inferred from a reused name."""
from copy import deepcopy

import pytest

from app.services.opportunity_handoff_scope import require_opportunity_workspace
from tests.master_qa.test_authenticated_sales_run_diagnosis import FakeClient

ORG = "tenant-A"
ENV = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
REPLACEMENT = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
CRM = "11111111-1111-4111-8111-111111111111"
GA = "22222222-2222-4222-8222-222222222222"
AGENT = "33333333-3333-4333-8333-333333333333"
SOURCES = {"crm": CRM, "analytics": GA}


def records():
    return {
        "environments": [{"id": ENV, "org_id": ORG, "name": "synthetic", "is_active": True}],
        "workflow_runs": [{
            "id": run_id, "org_id": ORG, "environment": "synthetic",
            "environment_id": ENV, "run_type": "execute", "status": "completed",
        } for run_id in (CRM, GA, AGENT)],
    }


def check(rows, sources=None, agent=AGENT):
    return require_opportunity_workspace(
        FakeClient(rows), org_id=ORG, environment_name="synthetic",
        source_run_ids=SOURCES if sources is None else sources, agent_run_id=agent,
    )


def test_complete_same_workspace_evidence():
    assert check(records()) == ENV
    assert check(records(), agent=None) == ENV


@pytest.mark.parametrize("field,value", [
    ("environment_id", None), ("environment_id", REPLACEMENT),
    ("environment", "other"), ("org_id", "other"), ("run_type", "dry_run"),
    ("status", "running"),
])
@pytest.mark.parametrize("index", [0, 1, 2])
def test_all_evidence_runs_must_stay_scoped(index, field, value):
    rows = records()
    rows["workflow_runs"][index][field] = value
    with pytest.raises(ValueError):
        check(rows)


def test_replaced_workspace_and_duplicate_run_fail_closed():
    rows = records()
    rows["environments"][0]["id"] = REPLACEMENT
    with pytest.raises(ValueError):
        check(rows)
    with pytest.raises(ValueError):
        check(records(), agent=CRM)
    with pytest.raises(ValueError):
        check(records(), {"crm": CRM, "analytics": CRM})
    rows = records()
    rows["environments"].append(deepcopy(rows["environments"][0]))
    with pytest.raises(ValueError):
        check(rows)
