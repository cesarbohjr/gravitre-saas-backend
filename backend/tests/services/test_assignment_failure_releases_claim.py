"""An approved assignment that raises must not stay "executing" until the lease expires.

Live run 50445698866 left every native approval at pending status ``executing``
with no job, because the except branch never updated the pending task. The
claim is released only when an independent read shows that no job exists. If a
job exists, or the read fails, the claim stays held so a second "yes" cannot
create a duplicate.
"""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import httpx
import pytest
from postgrest.exceptions import APIError

from app.services.conversational_execution_service import ConversationalExecutionService

ORG, USER, CID = "org-1", "user-1", "conv-1"
PARAMS = {"assignment_task": "Draft a two sentence welcome note for Alex."}
SECRET = "PGRST202 internal detail"


def _missing_rpc():
    return APIError({"message": SECRET, "code": "PGRST202"})


class _State:
    def __init__(self):
        self.s = {
            "pending_task": {
                "type": "create_assignment",
                "status": "awaiting_confirm",
                "params": PARAMS,
            }
        }

    async def get_task_state(self, cid, org, client=None, strict=False):
        return dict(self.s)

    async def update_task_state(self, cid, org, update, client=None):
        self.s.update(update)


class _Query:
    def __init__(self, sink, rows, fail):
        self.sink, self.rows, self.fail = sink, rows, fail

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.sink.append((name, args))
            return self

        return record

    def execute(self):
        if self.fail:
            raise RuntimeError("read failed")
        return MagicMock(data=self.rows)


def _client(rows=(), read_fails=False):
    client = MagicMock()
    client.reads = []

    def table(name):
        assert name == "agent_jobs"
        return _Query(client.reads, list(rows), read_fails)

    client.table.side_effect = table
    return client


async def _approve(svc, client, create_side_effect):
    with (
        patch("app.services.conversation_write_guard.assert_org_write_allowed"),
        patch(
            "app.operators.agent_jobs.create_job", side_effect=create_side_effect
        ) as create,
        patch("app.services.execution_outcome.finalize_execution_outcome") as finalize,
    ):
        result = await svc.execute_task(
            org_id=ORG,
            user_id=USER,
            conversation_id=CID,
            task_type="create_assignment",
            clarified=PARAMS,
            client=client,
            classification={},
        )
    return result, create, finalize


def _service():
    svc = ConversationalExecutionService()
    svc._state = _State()
    return svc


@pytest.mark.asyncio
async def test_failure_before_any_job_releases_the_claim_for_a_retry():
    svc, client = _service(), _client(rows=[])
    result, _, finalize = await _approve(svc, client, _missing_rpc())
    pending = svc._state.s["pending_task"]
    assert pending["status"] == "awaiting_confirm"
    assert pending["params"] == PARAMS
    assert result.error_code == pending["error_code"] == "ASSIGNMENT_NOT_CREATED"
    assert SECRET not in result.body and SECRET not in str(pending)
    assert [c.kwargs["status"] for c in finalize.call_args_list] == ["failed"]
    # The retry is a real attempt, not "already running".
    retry, create_again, _ = await _approve(svc, client, _missing_rpc())
    assert retry.error_code == "ASSIGNMENT_NOT_CREATED"
    create_again.assert_called_once()


@pytest.mark.asyncio
async def test_failure_after_a_job_exists_keeps_the_claim_and_reports_uncertain():
    svc, client = _service(), _client(rows=[{"id": "job-1"}])
    result, _, finalize = await _approve(svc, client, _missing_rpc())
    assert svc._state.s["pending_task"]["status"] == "executing"
    assert result.error_code == "OUTCOME_UNCERTAIN" and not result.success
    assert SECRET not in result.body
    finalize.assert_not_called()
    replay, create_again, _ = await _approve(svc, client, _missing_rpc())
    assert replay.error_code == "WRITE_IN_FLIGHT"
    create_again.assert_not_called()


@pytest.mark.asyncio
async def test_unreadable_job_state_keeps_the_claim():
    svc, client = _service(), _client(read_fails=True)
    result, _, finalize = await _approve(svc, client, _missing_rpc())
    assert svc._state.s["pending_task"]["status"] == "executing"
    assert result.error_code == "OUTCOME_UNCERTAIN"
    finalize.assert_not_called()


@pytest.mark.asyncio
async def test_existence_read_is_scoped_to_this_actor_and_conversation_with_a_skew_margin():
    svc, client = _service(), _client(rows=[])
    await _approve(svc, client, _missing_rpc())
    calls = dict(client.reads)
    assert ("org_id", ORG) in [args for name, args in client.reads if name == "eq"]
    assert ("created_by", USER) in [args for name, args in client.reads if name == "eq"]
    assert calls["contains"] == ("payload", {"context": {"conversation_id": CID}})
    assert calls["gte"][0] == "created_at"
    floor = datetime.fromisoformat(calls["gte"][1])
    # One full lease before the claim: skew or an earlier job can only make it uncertain.
    assert (datetime.now(UTC) - floor).total_seconds() >= 600


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        APIError({"message": SECRET, "code": "08007"}),
        APIError({"message": SECRET, "code": "40003"}),
        APIError({"message": SECRET, "code": "57P01"}),
        APIError({"message": SECRET, "code": "57P02"}),
        APIError({"message": SECRET, "code": "57P03"}),
        APIError({"message": SECRET, "code": "PGRST000"}),
        APIError({"message": SECRET, "code": "PGRST001"}),
        httpx.ReadTimeout(SECRET),
        httpx.RemoteProtocolError(SECRET),
        TimeoutError(SECRET),
        APIError({"message": SECRET}),  # gateway answer without a database code
        RuntimeError(SECRET),
    ],
    ids=["transaction_unknown", "statement_unknown", "admin_shutdown", "crash_shutdown", "server_unavailable",
         "rest_connection", "rest_pool", "read_timeout", "dropped", "timeout", "gateway", "unclassified"],
)
async def test_ambiguous_errors_keep_the_claim_without_trusting_an_empty_read(error):
    # The insert may have committed and not be visible yet: an empty read proves nothing.
    svc, client = _service(), _client(rows=[])
    result, _, finalize = await _approve(svc, client, error)
    assert svc._state.s["pending_task"]["status"] == "executing"
    assert result.error_code == "OUTCOME_UNCERTAIN"
    assert SECRET not in result.body
    finalize.assert_not_called()
    assert client.reads == []
    replay, create_again, _ = await _approve(svc, client, error)
    assert replay.error_code == "WRITE_IN_FLIGHT"
    create_again.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        ValueError("Assignment task is required"),
        APIError({"message": SECRET, "code": "23514"}),
    ],
    ids=["local_refusal", "sqlstate"],
)
async def test_definite_errors_release_when_no_job_exists(error):
    svc, client = _service(), _client(rows=[])
    result, _, _ = await _approve(svc, client, error)
    assert svc._state.s["pending_task"]["status"] == "awaiting_confirm"
    assert result.error_code == "ASSIGNMENT_NOT_CREATED"
