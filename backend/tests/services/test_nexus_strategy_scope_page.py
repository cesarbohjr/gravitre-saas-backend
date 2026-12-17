import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services import strategy_performance_ledger as module

SOURCE = "source_of_record_verified_play_result"

def row(i, *, workspace="alpha", provenance=SOURCE, environment="test", segment="objective:won_revenue"):
    return {"id":str(i).zfill(8),"created_at":"2026-12-16T00:00:00+00:00","org_id":"org-a","strategy_key":"play:target","segment_key":segment,
            "outcome_polarity":"win", "metadata":{"learning_source":provenance,
            "measurement_environment":environment,"measurement_environment_id":workspace,
            "verified_result_id":f"result:{i}","governed_receipt_id":f"receipt:{i}"}}

class Query:
    def __init__(self, rows):
        self.rows = list(rows)
        self.projection = []
        self.cap = 1000
        self.count_mode = None
    def select(self, *args, count=None):
        self.count_mode = count
        return self
    def gte(self, key, value):
        self.rows = [r for r in self.rows if r[key] >= value]
        return self
    def lte(self, key, value):
        self.rows = [r for r in self.rows if r[key] <= value]
        return self
    def gt(self, key, value):
        self.rows = [r for r in self.rows if r[key] > value]
        return self
    def order(self, key):
        self.rows.sort(key=lambda r: r[key])
        return self
    def eq(self, field, expected):
        self.projection.append((field,expected))
        def get(r):
            return (r["metadata"].get(field.split("->>",1)[1]) if "->>" in field else r.get(field))
        self.rows = [r for r in self.rows if get(r) == expected]
        return self
    def or_(self, clause):
        assert clause == f"metadata->>learning_source.is.null,metadata->>learning_source.neq.{SOURCE}"
        self.rows = [r for r in self.rows if r["metadata"].get("learning_source") != SOURCE]
        return self
    def limit(self, value):
        self.cap = min(value,1000)
        return self
    def execute(self):
        return SimpleNamespace(data=self.rows[:self.cap], count=len(self.rows) if self.count_mode == "exact" else None)

def read(monkeypatch, rows, *, scoped=True):
    queries = []
    def table(_):
        q = Query(rows)
        queries.append(q)
        return q
    ledger = module.StrategyPerformanceLedger.__new__(module.StrategyPerformanceLedger)
    monkeypatch.setattr(ledger,"_client",lambda: SimpleNamespace(table=table))
    async def local(fn):
        return fn()
    monkeypatch.setattr(module,"run_io",local)
    monkeypatch.setattr(module,"_now",lambda: datetime(2026,12,16,12,tzinfo=timezone.utc))
    kw = {"provenance":SOURCE, "environment":"test","environment_id":"alpha"} if scoped else {}
    stats = asyncio.run(ledger.get_strategy_stats("org-a","play:target",segment_key="objective:won_revenue",**kw))
    return stats, queries[0].projection

@pytest.mark.parametrize("unrelated",["workspace","provenance","environment"])
def test_unrelated_records_cannot_mask_known_scoped_outcome(monkeypatch, unrelated):
    extras = {"workspace":{"workspace":"beta"},"provenance":{"provenance":"user_feedback"},
              "environment":{"environment":"production"}}[unrelated]
    stats, keys = read(monkeypatch,[row(i, **extras) for i in range(1000)]+[row("one")])
    assert stats["decided_samples"] == 1
    assert stats["win_rate"] == 1.0
    assert ("metadata->>measurement_environment_id","alpha") in keys

def test_replay_still_counts_once_and_other_metric_is_excluded(monkeypatch):
    stats, _ = read(monkeypatch,[row("one"),{**row("one"),"id":"replay"},row("different",segment="objective:meetings")])
    assert stats["decided_samples"] == 1

def test_non_provenance_call_excludes_workspace_verified_credit(monkeypatch):
    stats, keys = read(monkeypatch,[row("one",workspace="beta"),{**row("two",provenance="user_feedback"),"created_at":datetime.now(timezone.utc).isoformat()}],scoped=False)
    assert stats["decided_samples"] == 1
    assert not any(k.startswith("metadata->>") for k,_ in keys)
