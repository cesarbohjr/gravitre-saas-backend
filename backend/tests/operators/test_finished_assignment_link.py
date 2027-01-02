"""A finished assignment's notification leads to that assignment."""
import asyncio
from types import SimpleNamespace

import pytest

from app.operators import agent_jobs


@pytest.mark.parametrize("result,url", [({}, "/assignments/job-1"), ({"error": "x"}, "/assignments/job-1"), ({"requires_approval": True}, "/approvals?id=job-1")])
def test_the_notification_opens_the_assignment_or_its_approval(monkeypatch, result, url):
    told = {}
    monkeypatch.setattr(agent_jobs, "resolve_bound_run", lambda *_: "run-1")
    monkeypatch.setattr("app.services.execution_outcome.finalize_execution_outcome", lambda *_, **kw: told.update(kw))
    job = {"id": "job-1", "org_id": "o", "created_by": "u", "kind": "operator_task", "status": "completed", "payload": {"task": "Weekly report", "session_id": "s-1"}}
    asyncio.run(agent_jobs._notify_operator_job_finished(SimpleNamespace(), None, job, result))
    assert told["verified_output"].result_url == url
    assert told["verified_output"].entity_id == "run-1"  # The run it settles is unchanged.
