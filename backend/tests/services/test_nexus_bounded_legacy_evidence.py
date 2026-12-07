"""Historical ranking uses time-bounded, family-specific ledger evidence once."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.services.meta_learning_service import MetaLearningService
from app.services.strategy_performance_ledger import StrategyPerformanceLedger

ORG, SEGMENT, FAMILY, KEY = "fixture-org", "sales:objective_review", "model", "llm:reasoning"
DEFAULT = "llm:standard"


class LedgerTable:
    """Minimal, provider-free PostgREST adapter preserving actual query filters."""

    def __init__(self, rows):
        self.rows = rows

    def table(self, name):
        assert name == StrategyPerformanceLedger.TABLE
        return LedgerTable(self.rows)

    def select(self, _):
        return self

    def eq(self, key, value):
        self.rows = [row for row in self.rows if row[key] == value]
        return self

    def gte(self, key, value):
        self.rows = [row for row in self.rows if row[key] >= value]
        return self

    def lte(self, key, value):
        self.rows = [row for row in self.rows if row[key] <= value]
        return self

    def order(self, _key, **_kwargs):
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows)


@pytest.mark.asyncio
@pytest.mark.parametrize(("fixture", "support", "status"), [
    ("double_written", 5, "insufficient_data"),
    ("stale_mirror", 0, "insufficient_data"),
    ("neutral", 0, "insufficient_data"),
    ("foreign_family", 0, "insufficient_data"),
    ("foreign_scope", 0, "insufficient_data"),
    ("future", 0, "insufficient_data"),
    ("recent", 12, "guidance"),
    ("ledger_unavailable", 0, "insufficient_data"),
])
async def test_use_one_bounded_source_for_decision_confidence(monkeypatch, fixture, support, status):
    settings = Settings(app_env="test", _env_file=None, domain_adaptive_learning_enabled=True)
    meta, ledger = MetaLearningService(settings), StrategyPerformanceLedger(settings)
    meta._ledger = ledger
    now = datetime.now(timezone.utc)
    row = {"org_id": ORG, "strategy_family": FAMILY, "strategy_key": KEY, "segment_key": SEGMENT,
           "outcome_polarity": "win", "latency_ms": None,
           "created_at": (now - timedelta(hours=1)).isoformat()}

    count, mirrored = 12, 0
    if fixture == "double_written":
        count = mirrored = 5
    if fixture == "stale_mirror":
        row["created_at"], mirrored = (now - timedelta(days=31)).isoformat(), 12
    if fixture == "neutral":
        row["outcome_polarity"] = "neutral"
    if fixture == "foreign_family":
        row["strategy_family"] = "route"
    if fixture == "foreign_scope":
        row["org_id"] = "another-org"
    if fixture == "future":
        row["created_at"] = (now + timedelta(hours=1)).isoformat()
    if fixture == "ledger_unavailable":
        mirrored = 12

    def client():
        if fixture == "ledger_unavailable":
            raise RuntimeError("synthetic unavailable ledger")
        return LedgerTable([dict(row) for _ in range(count)])

    monkeypatch.setattr(ledger, "_client", client)
    mirror = AsyncMock(return_value={"meta_learning_state": {
        FAMILY: {KEY: {"wins": mirrored, "losses": 0, "samples": mirrored}},
    }})
    monkeypatch.setattr(meta, "_load_segment_state", mirror)
    result = await meta.get_selection_guidance(ORG, SEGMENT, FAMILY, [KEY, DEFAULT], default_key=DEFAULT)
    assert (result["sample_count"], result["status"]) == (support, status)
    if status == "guidance":
        assert result["recommended_key"] == KEY
    mirror.assert_not_awaited()
