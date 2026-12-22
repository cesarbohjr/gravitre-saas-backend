"""NEXUS-LEARN-001. Separate advisory routing from signed Goal attribution.

One synthetic statement, two existing entry points. Never inject the advisory
classification into the plan or infer a link from the statement or org.
"""
import asyncio
import json
from collections import Counter
from functools import wraps
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import psycopg

from app.config import get_settings
from app.ml.causal_analysis import CausalImpactAnalyzer
from app.ml.classifiers import IntentClassifier
from app.ml.intelligence_training import CATALOG_MODEL_NAMES
from app.services import intelligence_router as routing
from app.services.intelligence_overview_policy import normalize_policy
from app.services.task_classifier import TaskClassifier
from tests.db import test_nexus_signed_goal_decision_proof_pg as journey
from tests.db.test_installed_sla_rescue_pg import ORG, REQUESTER, pack_definition  # noqa: F401

STATEMENT = "Rescue 3 tickets per week"


def trace_calls(patch):
    counts = Counter()

    def observe(cls, name):
        original = getattr(cls, name)

        @wraps(original)
        async def counted(*args, **kwargs):
            counts[name] += 1
            return await original(*args, **kwargs)

        patch.setattr(cls, name, counted)

    observe(routing.IntelligenceRouter, "route")
    observe(TaskClassifier, "classify")
    observe(IntentClassifier, "predict_text")
    return counts


async def advisory(patch, record):
    """Hold unrelated I/O and clarification fixed. Run the actual enrichment selection and adapters."""
    model = IntentClassifier(hyperparameters={"n_estimators": 8})
    texts = [f"{topic} example {i}" for topic in ("rescue tickets per week", "office hours") for i in range(10)]
    await model.train_from_text(texts, ["analytics"] * 10 + ["general"] * 10)
    registry = AsyncMock()
    registry.list_models.return_value = [
        SimpleNamespace(name=CATALOG_MODEL_NAMES["intent_classifier"], id="fixture", deployed_version=1)]
    registry.load_model_artifact.return_value = model.save()
    patch.setattr("app.ml.registry.get_model_registry", lambda: registry)
    consent = AsyncMock()
    patch.setattr("app.ml.training_consent.training_is_approved", consent)

    service = routing.IntelligenceRouter.__new__(routing.IntelligenceRouter)
    service.settings = get_settings()
    service._task_classifier = TaskClassifier(service.settings)
    service._understanding = SimpleNamespace(understand=AsyncMock(return_value={}))
    service._clarification = SimpleNamespace(should_clarify=AsyncMock(return_value={"should_clarify": False}))
    service._context_assembler = SimpleNamespace(assemble=AsyncMock(side_effect=lambda *_: {}))
    service._model_selector = SimpleNamespace(select=AsyncMock(return_value={}))
    service._consensus = SimpleNamespace(refine_if_warranted=AsyncMock(return_value={}))
    service._guidance = SimpleNamespace(get_suggestions=AsyncMock(return_value=[]))
    service._outcome_tracker = Mock()
    service._get_adaptive_context = AsyncMock(return_value={"status": "disabled"})
    patch.setattr(routing, "load_chat_dialogue_settings", AsyncMock(return_value={}))
    patch.setattr("app.services.knowledge_intelligence_service.enrich_classification_with_query_cluster",
                  AsyncMock(side_effect=lambda value, *_: value))
    patch.setattr("app.services.intelligence_overview_policy.load_overview_policy", lambda *_: normalize_policy({}))
    patch.setattr(routing, "get_model_router", lambda: SimpleNamespace(should_trigger_agent_debate=lambda *_: False))
    patch.setattr(routing, "get_decision_intelligence_service",
                  lambda *_: SimpleNamespace(recommend_next_action=AsyncMock(return_value={})))
    patch.setattr(routing, "resolve_average_source_reliability", AsyncMock(return_value=None))
    patch.setattr(routing, "get_confidence_scorer", lambda: SimpleNamespace(compute_with_calibration=lambda *a, **kw: .55))
    patch.setattr(routing, "get_explanation_generator", lambda: SimpleNamespace(explain=AsyncMock(return_value="Fixture")))
    patch.setattr("app.services.intelligence_visibility_service.get_intelligence_visibility_service",
                  lambda *_: SimpleNamespace(is_enabled=lambda: False))
    pairs = Mock(return_value=[])
    patch.setattr(CausalImpactAnalyzer, "_load_pairs", pairs)
    snapshot = AsyncMock(return_value={})
    patch.setattr("app.services.correlational_causal_context.get_outcome_attribution_service",
                  lambda *_: SimpleNamespace(load_admin_outcomes_snapshot=snapshot))
    prediction = AsyncMock(wraps=service._get_predictions)
    service._get_predictions = prediction

    for allowed in (True, False):
        for mock in (consent, registry, prediction, pairs, snapshot, service._outcome_tracker):
            mock.reset_mock()
        consent.return_value = allowed
        start = perf_counter_ns()
        result = await service.route(ORG, REQUESTER, STATEMENT)
        elapsed = perf_counter_ns() - start
        cls = result["classification"]
        consent.assert_awaited_once_with(ORG, "intent_classifier", service.settings)
        assert cls["artifact_loaded"] is allowed
        assert result["advisory_only"] and not result["actions_taken"] and not result["actions_pending_approval"]
        assert service._outcome_tracker.track.call_args.args[:4] == (ORG, None, None, None)
        enrich = result["enrichments"]
        states = [enrich["capabilities"][k]["status"] for k in ("predictive", "causal")]
        if allowed:
            registry.load_model_artifact.assert_awaited_once_with("fixture", 1)
            assert cls["intent"] == "data_analysis"
            prediction.assert_awaited_once_with(ORG, cls)
            pairs.assert_called_once()
            snapshot.assert_awaited_once()
            assert enrich["prediction"]["reason"] == "unsupported_domain"
            assert states == ["not_available", "correlational_insufficient_data"]
        else:
            assert cls["intent"] == "question_answering"
            registry.list_models.assert_not_awaited()
            registry.load_model_artifact.assert_not_awaited()
            prediction.assert_not_awaited()
            pairs.assert_not_called()
            snapshot.assert_not_awaited()
            assert states == ["not_requested", "not_requested"]
        record("allowed" if allowed else "denied", json.dumps({
            "path": cls["live_inference_path"], "strategy": result["strategy_key"],
            "statuses": states, "elapsed_ns": elapsed, "prediction_calls": prediction.await_count,
            "causal_reads": pairs.call_count, "actions": len(result["actions_taken"]),
        }, sort_keys=True))


class Lineage(journey.FreshserviceTriggerProbe):
    bound = True

    def check_bound(self, client, run, receipt, http, headers, calls, settings):
        super().check_bound(client, run, receipt, http, headers, calls, settings)
        # Independent read after replay. Keep reviewer identity and metric credit distinct.
        with psycopg.connect(client.db.info.dsn) as db:
            db.execute("SET TRANSACTION READ ONLY")
            [(decision, recommendation)] = db.execute(
                "SELECT decision_id::text, observed_recommendation_id::text FROM core_planner_step_handoffs "
                "WHERE step_row_id=%s", (self.targets[0].step_row_id,)).fetchall()
            assert (decision, recommendation) == (self.decision, self.expected)
            [vote] = [row for _, row in journey._votes(db) if row["metric_key"] == "tickets_rescued"]
            assert vote["decision_id"] is None and vote["verified_recommendation_id"] == recommendation
            assert (vote["objective_id"], vote["plan_revision_id"], vote["governed_receipt_id"]) == (
                self.goal, self.revision, receipt)
            [result] = db.execute(
                "SELECT id::text FROM intelligence_outcome_events WHERE org_id=%s AND workflow_run_id=%s "
                "AND recommendation_id=%s AND metadata->>'metric_key'='tickets_rescued' "
                "AND metadata->>'verification_state'='VERIFIED SUCCESS'", (ORG, run, recommendation)).fetchall()
            assert result[0] == vote["verified_result_id"]
            [(later,)] = db.execute(
                "SELECT id::text FROM goal_plans WHERE org_id=%s AND goal_id=%s "
                "AND estimated_impact->>'predecessorId'=%s", (ORG, self.goal, self.revision)).fetchall()
            self.link = dict(goal=self.goal, revision=self.revision, run=run, reviewer_decision=decision,
                             recommendation=recommendation, receipt=receipt, outcome=result[0], successor=later)


def test_intent_route_and_signed_goal_lineage(monkeypatch, record_property):
    counts = trace_calls(monkeypatch)
    with monkeypatch.context() as patch:
        asyncio.run(advisory(patch, record_property))
    # Positive control for the observers before entering the signed route.
    assert counts == {"route": 2, "classify": 2, "predict_text": 1}
    counts.clear()
    installed = journey.installed
    monkeypatch.setattr(installed, "ENVIRONMENT", "staging")
    probe = Lineage(True)
    installed.run_installed_sla_rescue(
        monkeypatch, interrupt=True, triggered=True, restart=False, review_probe=probe,
        dated_goal={"statement": STATEMENT, "metricKey": "tickets_rescued",
                    "definitionConfirmed": True, "target": 3, "period": "week"})
    assert probe.checked and all(probe.link.values())
    record_property("signed_goal", json.dumps({
        "calls": {name: counts[name] for name in ("route", "classify", "predict_text")},
        "lineage": probe.link, "metric_credits": 1, "vote_decision_id": None,
    }, sort_keys=True))
    # Characterization of this entry point. Reassess attribution if it starts consuming the classifier.
    assert not counts
