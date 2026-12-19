"""ECO-002 bounded route timing on the current router, with offline dependencies."""
from __future__ import annotations

import ast
import asyncio
import inspect
import os
import textwrap
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from app.services import intelligence_router as router_module
from app.services import routing_stage_metrics as metrics
from app.services.context_stage_metrics import measure as measure_context_stage
from app.services.intelligence_router import IntelligenceRouter


class TestStaticStageContract(TestCase):
    def test_every_current_route_await_has_a_fixed_name_and_dag(self):
        tree = ast.parse(textwrap.dedent(inspect.getsource(inspect.unwrap(IntelligenceRouter.route))))
        names = []
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        await_count = 0
        for n in ast.walk(tree):
            if isinstance(n, ast.With):
                for item in n.items:
                    call = item.context_expr
                    if isinstance(call, ast.Call) and ast.unparse(call.func) == "route_stage":
                        assert len(call.args) == 1 and isinstance(call.args[0], ast.Constant)
                        names.append(call.args[0].value)
            if isinstance(n, ast.Await):
                # Preserve direct canonical awaits so existing architectural
                # guards and source traces still identify the real caller.
                await_count += 1
                assert isinstance(n.value, ast.Call)
                assert ast.unparse(n.value.func) != "measure_route_stage"
                ancestor = parents.get(n)
                enclosing_stages = []
                while ancestor is not None:
                    if isinstance(ancestor, ast.With):
                        for item in ancestor.items:
                            call = item.context_expr
                            if isinstance(call, ast.Call) and ast.unparse(call.func) == "route_stage":
                                enclosing_stages.append(call.args[0].value)
                    ancestor = parents.get(ancestor)
                self.assertEqual(len(enclosing_stages), 1, ast.unparse(n))
                self.assertIn(enclosing_stages[0], metrics.STAGES)
        self.assertEqual(await_count, 16)
        self.assertEqual(set(names) | {"route_total"}, metrics.STAGES)
        self.assertEqual(len(names), len(set(names)))
        # Every predecessor in this static graph is named and precedes its
        # consumer. It is not an authorization to parallelize any of them.
        seen = set()
        for stage, parents in metrics.ROUTE_STAGE_DEPENDENCIES.items():
            self.assertTrue(set(parents) <= seen, (stage, parents))
            seen.add(stage)
        self.assertIn("clarification", metrics.ROUTE_STAGE_DEPENDENCIES["context_assembly"])
        self.assertIn("risk_evaluation", metrics.ROUTE_STAGE_DEPENDENCIES["dialogue_policy"])


class TestObserver(IsolatedAsyncioTestCase):
    async def test_off_is_passthrough_and_on_uses_only_fixed_labels(self):
        value = object()
        with patch.dict(os.environ, {"ECO002_ROUTING_LATENCY_TRACE": ""}), \
                patch.object(metrics, "ROUTE_STAGE_SECONDS", Mock()) as sink, \
                patch.object(metrics.logger, "info") as log:
            self.assertIs(await metrics.measure_route_stage("classification", asyncio.sleep(0, result=value)), value)
            sink.labels.assert_not_called()
            log.assert_not_called()
            with patch.dict(os.environ, {"ECO002_ROUTING_LATENCY_TRACE": "true"}):
                self.assertIs(await metrics.measure_route_stage("classification", asyncio.sleep(0, result=value)), value)
            sink.labels.assert_called_once_with(stage="classification", outcome="ok")
            self.assertEqual(len(sink.labels.return_value.observe.call_args.args), 1)
            self.assertIn("eco002_route_stage stage=%s outcome=%s duration_ms=%.3f", str(log.call_args))

    async def test_permission_cancel_and_sink_failure_are_never_masked(self):
        async def refuse():
            raise PermissionError("scope denied")

        async def cancelled():
            raise asyncio.CancelledError

        with patch.dict(os.environ, {"ECO002_ROUTING_LATENCY_TRACE": "1"}), \
                patch.object(metrics, "ROUTE_STAGE_SECONDS", Mock()) as sink, \
                patch.object(metrics.logger, "info", side_effect=RuntimeError("logger unavailable")):
            sink.labels.side_effect = RuntimeError("exporter unavailable")
            with self.assertRaisesRegex(PermissionError, "scope denied"):
                await metrics.measure_route_stage("risk_evaluation", refuse())
            with self.assertRaises(asyncio.CancelledError):
                await metrics.measure_route_stage("context_assembly", cancelled())
            self.assertEqual([(c.kwargs["stage"], c.kwargs["outcome"]) for c in sink.labels.call_args_list],
                             [("risk_evaluation", "error"), ("context_assembly", "cancelled")])
            self.assertEqual(await metrics.measure_route_stage("model_selection", asyncio.sleep(0, result=42)), 42)

    async def test_unknown_label_refused_and_coroutine_closed(self):
        with patch.dict(os.environ, {"ECO002_ROUTING_LATENCY_TRACE": "1"}):
            unused = asyncio.sleep(0)
            with self.assertRaises(ValueError):
                await metrics.measure_route_stage("customer-specific-stage", unused)
            self.assertEqual(inspect.getcoroutinestate(unused), inspect.CORO_CLOSED)

    async def test_existing_context_observer_keeps_error_and_cancellation_semantics(self):
        from app.services import context_stage_metrics as context_metrics

        async def cancelled():
            raise asyncio.CancelledError

        with patch.dict(os.environ, {"ECO003_CONTEXT_LATENCY_TRACE": "1"}), \
                patch.object(context_metrics, "CONTEXT_STAGE_SECONDS", Mock()) as sink, \
                patch.object(context_metrics.logger, "info", side_effect=RuntimeError("logger unavailable")):
            with self.assertRaises(asyncio.CancelledError):
                await measure_context_stage("unified_retrieval", cancelled())
            sink.labels.assert_called_once_with(stage="unified_retrieval", outcome="error")


class TestActualRouter(IsolatedAsyncioTestCase):
    async def route(self, *, action=True, clarify=False, refuse=False, enabled=True,
                    policy_clarify=False, overview_loader=None):
        router = IntelligenceRouter.__new__(IntelligenceRouter)
        router.settings = object()
        router._understanding = SimpleNamespace(understand=AsyncMock(return_value={"domain": "sales"}))
        classification = {"requires_action": action, "intent": "governed", "domain": {"department_key": "sales", "routing_active": False},
                          "classification_confidence": 0.8}
        router._task_classifier = SimpleNamespace(classify=AsyncMock(return_value=classification))
        router._clarification = SimpleNamespace(should_clarify=AsyncMock(return_value={
            "should_clarify": clarify, "question": "Clarify?", "reason": "scope",
        }))
        router._context_assembler = SimpleNamespace(assemble=AsyncMock(return_value={} ))
        router._risk_evaluator = SimpleNamespace(evaluate=AsyncMock(
            side_effect=PermissionError("scope denied") if refuse else None,
            return_value={"requires_approval": True, "can_proceed_without_approval": False},
        ))
        router._model_selector = SimpleNamespace(select=AsyncMock(return_value={}))
        router._run_enrichments = AsyncMock(return_value={})
        router._route_to_execution = AsyncMock(return_value={"answer": "approval required"})
        router._route_to_knowledge_response = AsyncMock(return_value={"answer": "fixture"})
        router._guidance = SimpleNamespace(get_suggestions=AsyncMock(return_value=[]))
        router._consensus = SimpleNamespace(refine_if_warranted=AsyncMock(return_value={"consensus_used": False}))
        policy = Mock(return_value={"mode": "clarify" if policy_clarify else "execute",
                                    "reason": "governance", "next_move": "Clarify?"})
        observations = []

        async def run_io(fn): return fn()

        with ExitStack() as stack:
            for target, value in {
                "app.services.intelligence_overview_policy.load_overview_policy": overview_loader or (lambda *_: {"adaptive": "conservative"}),
                "app.core.io_pool.run_io": run_io,
                "app.services.knowledge_intelligence_service.enrich_classification_with_query_cluster": AsyncMock(return_value=classification),
                "app.services.domain_routing_policy.build_routing_metadata": lambda *_: {},
                "app.services.intelligence_overview_policy.apply_response_sensitivity": lambda result, *_: result,
                "app.services.intelligence_visibility_service.get_intelligence_visibility_service": lambda *_: SimpleNamespace(is_enabled=lambda: False),
            }.items():
                stack.enter_context(patch(target, value))
            for name, value in {
                "load_chat_dialogue_settings": AsyncMock(return_value={}),
                "analyze_for_audience": lambda *_a, **_k: {},
                "audience_for_surface": lambda *_: "customer",
                "get_ai_trust_layer": lambda *_: SimpleNamespace(wrap_response=lambda **kwargs: dict(kwargs)),
                "get_dialogue_policy_engine": lambda **_kwargs: SimpleNamespace(select_mode=policy),
                "build_route_strategy_key": lambda *_: "strategy",
                "parse_segment_key": lambda *_: "segment",
            }.items():
                stack.enter_context(patch.object(router_module, name, value))
            stack.enter_context(patch.dict(os.environ, {"ECO002_ROUTING_LATENCY_TRACE": "true" if enabled else ""}))
            stack.enter_context(patch.object(metrics, "_record", side_effect=lambda s, o, d: observations.append((s, o))))
            if refuse:
                with self.assertRaisesRegex(PermissionError, "scope denied"):
                    await router.route("private-org", "private-user", "private request", "api")
                result = None
            else:
                result = await router.route("private-org", "private-user", "private request", "api")
        return result, router, policy, observations

    async def test_early_clarification_has_no_context_risk_or_execution(self):
        result, router, _, observed = await self.route(clarify=True)
        self.assertEqual(result["dialogue_mode"], "clarify")
        router._context_assembler.assemble.assert_not_awaited()
        router._risk_evaluator.evaluate.assert_not_awaited()
        router._route_to_execution.assert_not_awaited()
        self.assertEqual([s for s, _ in observed], [
            "dialogue_settings", "sentiment", "understanding", "classification",
            "query_cluster", "clarification", "route_total",
        ])
        self.assertTrue(all(outcome == "ok" for _, outcome in observed))

    async def test_route_behavior_identical_and_optional_execution_branch_distinct(self):
        off, _, _, no_observations = await self.route(enabled=False)
        on, router, policy, observed = await self.route(enabled=True)
        self.assertEqual(off, on)
        self.assertEqual(no_observations, [])
        router._risk_evaluator.evaluate.assert_awaited_once()
        self.assertTrue(policy.call_args.args[3]["requires_approval"])
        router._route_to_execution.assert_awaited_once()
        router._route_to_knowledge_response.assert_not_awaited()
        names = [s for s, _ in observed]
        self.assertLess(names.index("risk_evaluation"), names.index("dialogue_policy"))
        self.assertLess(names.index("dialogue_policy"), names.index("execution_route"))
        self.assertEqual(names[-1], "route_total")
        _, reader, _, read_observed = await self.route(action=False)
        reader._risk_evaluator.evaluate.assert_not_awaited()
        reader._route_to_execution.assert_not_awaited()
        reader._route_to_knowledge_response.assert_awaited_once()
        self.assertNotIn("execution_route", [s for s, _ in read_observed])

    async def test_failed_risk_gate_keeps_no_downstream_execution_and_marks_error(self):
        _, router, _, observed = await self.route(refuse=True)
        router._model_selector.select.assert_not_awaited()
        router._route_to_execution.assert_not_awaited()
        self.assertEqual(observed[-2:], [("risk_evaluation", "error"), ("route_total", "error")])

    async def test_unavailable_overview_does_not_block_either_clarification_exit(self):
        for early in (True, False):
            with self.subTest(early=early):
                loader = Mock(side_effect=RuntimeError("overview unavailable"))
                result, router, policy, _ = await self.route(
                    clarify=early, policy_clarify=not early, overview_loader=loader)
                self.assertEqual(result["dialogue_mode"], "clarify")
                self.assertEqual(policy.call_count, int(not early))
                loader.assert_not_called()
                router._model_selector.select.assert_not_awaited()
                router._route_to_execution.assert_not_awaited()
                router._route_to_knowledge_response.assert_not_awaited()

    async def test_dispatch_uses_loader_defaults_on_database_failure(self):
        from app.services.intelligence_overview_policy import load_overview_policy, normalize_policy

        with patch("app.workflows.repository.get_supabase_client", side_effect=ConnectionError) as db:
            result, router, _, _ = await self.route(overview_loader=load_overview_policy)
        db.assert_called_once()
        self.assertEqual(result["intelligence_overview_policy"], normalize_policy({}))
        router._risk_evaluator.evaluate.assert_awaited_once()
        router._route_to_execution.assert_awaited_once()

    async def test_unhandled_overview_error_stops_before_model_selection(self):
        loader = Mock(side_effect=RuntimeError("overview unavailable"))
        with patch.object(metrics, "observe_duration", wraps=metrics.observe_duration) as stages:
            with self.assertRaisesRegex(RuntimeError, "overview unavailable"):
                await self.route(overview_loader=loader)
        loader.assert_called_once()
        observed = [call.args[0] for call in stages.call_args_list]
        self.assertIn("overview_policy", observed)
        self.assertNotIn("model_selection", observed)
        self.assertNotIn("execution_route", observed)
