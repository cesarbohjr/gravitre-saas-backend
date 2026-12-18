"""The run metrics alias refuses a request with no organization (it used to crash instead)."""
import pytest
from fastapi import HTTPException

from app.routers import metrics


def test_runs_without_an_organization_is_refused_not_crashed():
    with pytest.raises(HTTPException) as refused:
        metrics.runs(_user={"user_id": "u"}, org_id=None, settings=object())
    assert refused.value.status_code == 403


def test_runs_counts_statuses_per_day(monkeypatch):
    rows = [{"created_at": "2026-12-01T10:00:00+00:00", "status": "completed"},
            {"created_at": "2026-12-01T11:00:00+00:00", "status": "failed"},
            {"created_at": "2026-12-02T09:00:00+00:00", "status": "running"},
            {"created_at": None, "status": "completed"}]

    class Query:
        def __getattr__(self, _name):
            return lambda *_a, **_k: self

        def execute(self):
            return type("R", (), {"data": rows})()

    monkeypatch.setattr(metrics, "shared_service_client", lambda *_a, **_k: type("C", (), {"table": lambda *_: Query()})())
    result = metrics.runs(_user={"user_id": "u"}, org_id="org-1", settings=object(), range="30d", period=None)
    series = result["series"] if "series" in result else result["data"]["series"]
    assert series == [{"timestamp": "2026-12-01", "completed": 1, "failed": 1, "pending": 0},
                      {"timestamp": "2026-12-02", "completed": 0, "failed": 0, "pending": 1}]
