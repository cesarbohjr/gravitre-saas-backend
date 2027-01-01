"""The Intelligence overview, Chat there and its report: a source that can't be read is named, never counted as zero."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.services import intelligence_projection_service as projection
from app.services.intelligence_context_compiler import compile_intelligence_context_for_query, resolve_intelligence_hub_deterministic_answer

ORG = "00000000-0000-4000-8000-00000000c0de"
AT = "app.services.intelligence_projection_service."


class _Db:
    """Answers every read with nothing, except the tables that are down."""

    def __init__(self, *down):
        self.down = down

    def table(self, name):
        query = MagicMock()
        for step in ("select", "eq", "in_", "order", "limit", "range", "gte", "is_", "neq", "like"):
            getattr(query, step).return_value = query
        query.execute.side_effect = ConnectionError("down") if name in self.down else None
        query.execute.return_value = SimpleNamespace(data=[], count=0)
        return query


async def _snapshot(db=None, *, signals=None, memory=None, graph=None, models=None):
    db = db or _Db()
    from app.services.outcome_learning_service import OutcomeLearningService

    results = OutcomeLearningService(SimpleNamespace())
    results._client = lambda: db
    with (patch(AT + "get_supabase_client", return_value=db), patch(AT + "get_outcome_learning_service", return_value=results),
          patch("app.services.intelligence_agent_roster.list_operators", return_value=[]),
          patch("app.services.org_learning_profile_service.get_org_learning_profile_service",
                return_value=SimpleNamespace(current_private_outcome_opt_in=AsyncMock(return_value=None))),
          patch(AT + "get_knowledge_graph_service", return_value=SimpleNamespace(get_admin_summary=AsyncMock(return_value={}, side_effect=graph))),
          patch(AT + "get_business_signals_engine", return_value=SimpleNamespace(collect_signals=AsyncMock(return_value=signals or {"signals": []}))),
          patch(AT + "get_training_signal_service", return_value=SimpleNamespace(get_training_readiness=AsyncMock(return_value={}, side_effect=models))),
          patch(AT + "get_memory_promotion_service", return_value=SimpleNamespace(list_candidates=MagicMock(return_value={"items": [], "total": 0}, side_effect=memory)))):
        return await projection.IntelligenceProjectionService(SimpleNamespace()).build_snapshot(ORG, use_cache=False)


@pytest.mark.asyncio
async def test_an_empty_workspace_is_zero_and_nothing_is_missing():
    seen = await _snapshot()
    assert seen.unavailable == [] and "SOURCE_UNAVAILABLE" not in seen.qualityFlags
    assert seen.metrics.execution["awaitingApproval"] == 0 and seen.metrics.outcomes["measuredOutcomes"] == 0


DOWN = ConnectionError("down")


@pytest.mark.asyncio
@pytest.mark.parametrize(("given", "named", "unknown"), [
    ({"db": _Db("workflow_runs")}, {"approvals", "running workflows"}, {"awaitingApproval", "runningWorkflows"}),
    ({"db": _Db("agents")}, {"agents"}, {"configuredActiveAgents", "currentlyRunningAgents"}),
    ({"db": _Db("intelligence_outcome_events")}, {"recorded results"}, {"actionsCompleted", "recommendationsCreated", "measuredOutcomes", "outcomeEventsInWindow", "departmentsWithActivity"}),
    ({"memory": DOWN}, {"approvals", "learned patterns"}, {"awaitingApproval", "recentLearnings"}),
    ({"graph": DOWN}, {"the knowledge map"}, {"knownEntities", "knownRelationships", "relationshipsLearned"}),
    ({"models": DOWN}, {"models"}, {"modelsTracked"}),
    ({"signals": {"signals": [], "unavailable": ["early_warnings", "failure_alerts"]}}, {"forecasts", "workflow alerts"}, {"activePredictions", "highPriorityPredictions", "predictionsNeedingEvidence"}),
], ids=["runs", "agents", "results", "memory", "map", "models", "signals"])
async def test_what_cannot_be_read_is_named_and_not_counted(given, named, unknown):
    seen = await _snapshot(**given)
    assert set(seen.unavailable) == named and "SOURCE_UNAVAILABLE" in seen.qualityFlags
    counts = {key: value for group in seen.metrics.model_dump().values() for key, value in group.items()}
    assert {key for key, value in counts.items() if value is None} == unknown


@pytest.mark.asyncio
async def test_chat_there_does_not_answer_none_when_it_could_not_look():
    for question, down, name in (("Which agents are currently active?", {"db": _Db("agents")}, "agents"),
                                 ("What predictions need attention?", {"signals": {"signals": [], "unavailable": ["domain_predictions"]}}, "forecasts"),
                                 ("What has Gravitre learned recently?", {"memory": DOWN}, "learned patterns")):
        fine, broken = await _snapshot(), await _snapshot(**down)
        assert "couldn't read" not in resolve_intelligence_hub_deterministic_answer(fine, question)
        assert f"couldn't read {name}" in resolve_intelligence_hub_deterministic_answer(broken, question)
        assert name in compile_intelligence_context_for_query(broken, question)[0].split("COULD NOT BE READ JUST NOW:")[1].split("\n")[0]


@pytest.mark.asyncio
async def test_the_signals_engine_says_which_source_failed(monkeypatch):
    from app.services import business_signals_engine as engine

    made = engine.BusinessSignalsEngine(SimpleNamespace())
    monkeypatch.setattr(engine, "list_failure_alerts", MagicMock(side_effect=DOWN))
    monkeypatch.setattr(engine, "get_optimization_suggestion_service", lambda _s: SimpleNamespace(list_suggestions=AsyncMock(return_value={"suggestions": []})))
    monkeypatch.setattr(engine, "get_org_context_service", lambda: SimpleNamespace(get_snapshot=lambda *_a, **_k: {"alerts": []}))
    made._quality = SimpleNamespace(opted_in=AsyncMock(return_value=None), rank_recommendations=AsyncMock(return_value=[]))
    assert (await made.collect_signals(ORG, client=_Db(), use_cache=False, include_predictive=False))["unavailable"] == ["failure_alerts"]


def test_the_emailed_report_does_not_say_zero_or_none():
    from app.services.intelligence_reports_service import build_report_summary

    unread = {"execution": {"awaitingApproval": None, "actionsCompleted": None}, "outcomes": {"measuredOutcomes": None}}
    assert "couldn't be read" in build_report_summary("governance", 7, roi=None, metrics=unread)[1]
    said = build_report_summary("business", 7, roi=None, metrics=unread)[1]
    assert said.count("couldn't be read") == 2
    none = {"execution": {"awaitingApproval": 0, "actionsCompleted": 0}, "outcomes": {"measuredOutcomes": 0}}
    assert "couldn't" not in build_report_summary("business", 7, roi=None, metrics=none)[1]


def test_apps_that_cannot_be_read_are_not_apps_that_are_not_connected(monkeypatch):
    from app.routers import intelligence_overview as overview
    from app.services.recommendation_heuristics_service import load_heuristic_signals

    assert "connected apps" in load_heuristic_signals(_Db("connectors"), ORG)["unavailable"]
    assert load_heuristic_signals(_Db(), ORG)["unavailable"] == []
    monkeypatch.setenv("INTELLIGENCE_OVERVIEW_SWEEP_WORKER_ENABLED", "1")
    for db, status in ((_Db("connectors"), 502), (_Db(), 409)):
        monkeypatch.setattr(overview, "_db", lambda _s, db=db: db)
        with pytest.raises(HTTPException) as refused:
            overview.request_sweep(ORG, ({"user_id": "u"}, ORG, "admin"), SimpleNamespace())
        assert refused.value.status_code == status


@pytest.mark.asyncio
@pytest.mark.parametrize(("question", "down", "line", "never"), [
    ("Which agent handles invoices?", ["agents", "running agents"], "configuredActive=not known, currentlyRunning=not known, concurrentSwarmRuns=not known", ("None configured", "do NOT say agent status is unavailable", "=0", "=None")),
    ("Tell me about my agents", ["running agents"], "configuredActive=0, currentlyRunning=not known", ("do NOT say agent status is unavailable", "=None")),
    ("Is there any risk?", ["forecasts"], "couldn't", ("No scoped predictions",)),
    ("Any pattern worth knowing?", ["learned patterns"], "couldn't", ("No validated business learning",)),
])
async def test_the_model_is_not_told_there_are_none(question, down, line, never):
    """Questions without a fixed answer go to the model with this text."""
    seen = (await _snapshot()).model_copy(update={"unavailable": down})
    text, _ = compile_intelligence_context_for_query(seen, question)
    assert line in text
    assert not [words for words in never if words in text]


@pytest.mark.parametrize(("down", "kinds"), [
    ((), {"connector_connected_unused"}),
    (("audit_events", "audit_logs"), set()),
])
def test_no_suggestion_comes_from_something_unread(monkeypatch, down, kinds):
    from app.services import recommendation_heuristics_service as cards

    monkeypatch.setattr(cards, "load_connected_connectors", lambda *_: [{"vendor": "hubspot", "status": "active", "executable": True, "label": "HubSpot"}])
    signals = cards.load_heuristic_signals(_Db(*down), ORG)
    made = cards.build_heuristic_recommendations(**{k: v for k, v in signals.items()})
    assert {card["kind"] for card in made["recommendations"]} == kinds
    assert ("app use" in signals["unavailable"]) == bool(down)


@pytest.mark.parametrize("table", ["org_department_pack_installs", "marketplace_installs"])
def test_packs_that_could_not_be_read_are_not_suggested(monkeypatch, table):
    from app.services import recommendation_heuristics_service as cards

    monkeypatch.setattr(cards, "load_connected_connectors", lambda *_: [{"vendor": "hubspot", "status": "active", "executable": True, "label": "HubSpot"}])
    monkeypatch.setattr(cards, "load_usage_by_connector", lambda *_a, **_k: {"hubspot": 9})
    read, unread = (cards.build_heuristic_recommendations(**cards.load_heuristic_signals(db, ORG)) for db in (_Db(), _Db(table)))
    assert [card["kind"] for card in read["recommendations"]] == ["connector_missing_pack"]
    assert unread["recommendations"] == []
    assert cards.load_heuristic_signals(_Db(table), ORG)["unavailable"] == ["installed packs"]


def test_a_deeper_look_fails_when_the_apps_cannot_be_read():
    from app.services.intelligence_overview_sweep_worker import assessment_for_org

    with pytest.raises(RuntimeError):
        assessment_for_org(_Db("connectors"), ORG)
