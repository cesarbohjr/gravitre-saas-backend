"""What a chat asks the database must not run on the event loop: every other request of the process would wait for the answer."""
from __future__ import annotations

import asyncio
import copy
import threading
import time
from types import SimpleNamespace

import pytest

from app.services import persona_service
from app.services.adaptive_learning_service import AdaptiveLearningService
from app.services.domain_optimization_engine import DomainOptimizationEngine
from app.services.execution_memory_service import ExecutionMemoryService
from app.services.meta_learning_service import MetaLearningService
from app.services.optimization_suggestion_service import OptimizationSuggestionService
from app.services.outcome_learning_service import OutcomeLearningService


class Database:
    """Takes any question; notes which thread waits for the answer."""

    def __init__(self):
        self.asked_by = []

    def __getattr__(self, _name):
        return lambda *_a, **_k: self

    def execute(self):
        self.asked_by.append(threading.current_thread())
        return SimpleNamespace(data=[], count=0)


READS = {
    DomainOptimizationEngine: lambda it: it.get_admin_summary("o"),
    ExecutionMemoryService: lambda it: asyncio.gather(it.find_similar_patterns("o", "q"), it.recall_recent_workflow_outcomes("o")),
    MetaLearningService: lambda it: it._load_segment_state("o", "a|b|c|d"),
    OptimizationSuggestionService: lambda it: it.list_suggestions("o"),
    OutcomeLearningService: lambda it: it.get_department_outcome_summary("o", "Sales"),
    persona_service.PersonaService: lambda it: it._load_user_preference("u"),
}


@pytest.mark.parametrize("service", READS, ids=lambda s: s.__name__)
def test_the_event_loop_does_not_wait_for_the_database(service, monkeypatch):
    database = Database()
    monkeypatch.setattr(persona_service, "get_supabase_client", lambda *_a: database)
    one = service.__new__(service)
    one.settings = SimpleNamespace()
    if service is not persona_service.PersonaService:
        monkeypatch.setattr(service, "_client", lambda _self: database)

    async def ask():
        await READS[service](one)
    asyncio.run(ask())
    assert database.asked_by and threading.main_thread() not in database.asked_by


def test_no_count_is_lost_when_several_outcomes_are_saved_at_once(monkeypatch):
    """Both services read the same row, add to it and write it back whole."""
    saved: dict = {}

    class Row(Database):
        wrote = None

        def upsert(self, row, **_k):
            one = Row()
            one.wrote = row
            return one

        def execute(self):
            if self.wrote is not None:
                saved.update(self.wrote)
                return SimpleNamespace(data=[])
            read = copy.deepcopy(saved)
            time.sleep(0.003)
            return SimpleNamespace(data=[read] if read else [])

    async def nothing(*_a, **_k):
        return None
    for service in (MetaLearningService, AdaptiveLearningService):
        monkeypatch.setattr(service, "_client", lambda _self: Row())
        monkeypatch.setattr(service, "is_enabled", lambda _self: True)
    meta, adaptive = MetaLearningService(), AdaptiveLearningService()
    meta._ledger = SimpleNamespace(record=nothing)

    async def answers():
        await asyncio.gather(*(one for _ in range(6) for one in (
            meta.record_strategy_outcome("o", "a|b|c|d", "model", "m", "positive"),
            adaptive.ingest_response_outcome("o", segment_key="a|b|c|d", polarity="positive"))))
    asyncio.run(answers())
    assert (saved["meta_learning_state"]["model"]["m"]["wins"], saved["sample_count"], saved["positive_count"]) == (6, 6, 6)
