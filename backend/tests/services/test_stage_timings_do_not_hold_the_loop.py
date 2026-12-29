"""A turn's stage timings are diagnostics: writing them must not stop the API from answering anyone else."""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.services import latency_tracking, unified_turn_pipeline_bridge as bridge


class _SlowDatabase:
    """Doesn't answer until told to, so a write on the event loop could never finish."""

    def __init__(self) -> None:
        self.answer, self.threads, self.stages = threading.Event(), [], []

    def table(self, name: str):
        assert name == "ai_pipeline_latency"
        return self

    def insert(self, row: dict):
        self.stages.append(row["stage_name"])
        return self

    def execute(self):
        self.threads.append(threading.get_ident())
        assert self.answer.wait(5), "the event loop was held, so nobody could answer"
        return SimpleNamespace(data=[])


@pytest.mark.asyncio
async def test_other_work_goes_on_while_the_database_is_slow():
    db = _SlowDatabase()
    clickhouse = SimpleNamespace(insert_events=AsyncMock())
    with patch("app.services.clickhouse_service.get_clickhouse_service", return_value=clickhouse):
        bridge.bridge_unified_turn_breakdown_to_pipeline(
            object(), org_id="org-a", client=db, breakdown={"registry_tools_ms": 1, "model_ttft_ms": 2, "wall_to_first_token_ms": 3})
        for _ in range(200):  # Only possible if the loop is free while the first write waits.
            await asyncio.sleep(0.01)
            if db.threads:
                break
        assert db.threads and not db.answer.is_set()
        db.answer.set()
        for _ in range(200):
            await asyncio.sleep(0.01)
            if clickhouse.insert_events.await_count == 3:
                break
    assert db.stages == ["unified_registry_tools", "unified_model_ttft", "unified_wall_ttft"]  # Each kept, in the same order.
    assert threading.get_ident() not in db.threads


@pytest.mark.asyncio
async def test_a_failed_client_is_still_only_a_missing_diagnostic():
    with patch.object(latency_tracking, "get_supabase_client", side_effect=RuntimeError("no database")):
        await latency_tracking.log_pipeline_latency(object(), org_id="org-a", stage_name="generation", duration_ms=5)
