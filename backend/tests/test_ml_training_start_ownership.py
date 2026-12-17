"""POST /api/ml/train/start only starts a training job owned by the caller's organization."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import BackgroundTasks, HTTPException

from app.routers import ml_models


class _Jobs:
    """Fake training_jobs table: rows keyed by id, filtered by every eq() applied."""

    def __init__(self, rows):
        self.rows, self.filters = rows, {}

    def table(self, name):
        assert name == "training_jobs"
        self.filters = {}
        return self

    def select(self, *_):
        return self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def limit(self, _):
        return self

    def execute(self):
        data = [r for r in self.rows if all(r.get(k) == v for k, v in self.filters.items())]
        return MagicMock(data=data)


def _start(job_id, org_id, rows):
    tasks = BackgroundTasks()
    worker = MagicMock()
    with patch("app.workflows.repository.get_supabase_client", return_value=_Jobs(rows)), \
         patch.object(ml_models, "create_training_worker", return_value=worker):
        result = ml_models.start_training(job_id, tasks, {"id": "u1"}, org_id)
    return result, tasks, worker


ROWS = [{"id": "job-a", "org_id": "org-a"}, {"id": "job-b", "org_id": "org-b"}]


def test_owner_can_start_its_own_job():
    result, tasks, worker = _start("job-a", "org-a", ROWS)
    assert result["ok"] is True and len(tasks.tasks) == 1 and tasks.tasks[0].args == ("job-a",)


def test_another_organizations_job_is_refused_and_never_scheduled():
    with pytest.raises(HTTPException) as err:
        _start("job-b", "org-a", ROWS)
    assert err.value.status_code == 404


def test_unknown_job_is_refused():
    with pytest.raises(HTTPException) as err:
        _start("missing", "org-a", ROWS)
    assert err.value.status_code == 404


def test_missing_org_context_is_refused():
    with pytest.raises(HTTPException) as err:
        _start("job-a", None, ROWS)
    assert err.value.status_code == 403
