"""DEC-009 bounded telemetry contract; no provider, model, or live database."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from app.services import latency_tracking, unified_turn_pipeline_bridge as bridge
from app.services.speculative_execution import SpeculativeScope, speculative_scope


class _RecordingDB:
    """Record exactly what the canonical latency writer would persist."""
    def __init__(self):
        self.rows = []

    def table(self, table):
        assert table == "ai_pipeline_latency"
        return self

    def insert(self, row):
        self.rows.append(dict(row))
        return self

    def execute(self):
        return SimpleNamespace(data=[])


class TestBridgeSync(TestCase):
    def test_no_running_loop_uses_same_writer_and_fixed_stage_order(self):
        writer = AsyncMock()
        settings, client = object(), object()
        with patch.object(latency_tracking, "log_pipeline_latency", writer):
            bridge.bridge_unified_turn_breakdown_to_pipeline(
                settings, org_id="org-a", breakdown={
                    "wall_to_first_token_ms": 99.9,
                    "model_ttft_ms": 12.7,
                    "registry_tools_ms": 0,
                    "customer_payload": "must-not-be-written",
                }, model_used="fixture", message_id=None, client=client,
            )
        self.assertEqual(
            [(c.kwargs["stage_name"], c.kwargs["duration_ms"]) for c in writer.await_args_list],
            [("unified_registry_tools", 0), ("unified_model_ttft", 12), ("unified_wall_ttft", 99)],
        )
        for call in writer.await_args_list:
            self.assertEqual(call.args, (settings,))
            self.assertEqual(call.kwargs["org_id"], "org-a")
            self.assertEqual(call.kwargs["model_used"], "fixture")
            self.assertIsNone(call.kwargs["message_id"])
            self.assertIs(call.kwargs["client"], client)
            self.assertNotIn("customer_payload", call.kwargs)

    def test_all_established_stages_and_wall_waterfall_are_preserved(self):
        expected = [
            ("registry_tools_ms", "unified_registry_tools"),
            ("narrow_tools_ms", "unified_narrow_tools"),
            ("embed_query_ms", "unified_embed_query"),
            ("context_prompt_ms", "unified_context_prompt"),
            ("openai_create_schedule_ms", "unified_openai_schedule"),
            ("model_ttft_ms", "unified_model_ttft"),
            ("pre_first_token_overhead_ms", "unified_pre_token_overhead"),
            ("model_total_ms", "unified_model_total"),
            ("wall_to_first_token_ms", "unified_wall_ttft"),
        ]
        with patch.object(latency_tracking, "log_pipeline_latency", AsyncMock()) as writer:
            bridge.bridge_unified_turn_breakdown_to_pipeline(
                object(), org_id="org-a", breakdown={key: i for i, (key, _) in enumerate(expected)},
            )
        self.assertEqual(
            [(call.kwargs["stage_name"], call.kwargs["duration_ms"]) for call in writer.await_args_list],
            [(name, i) for i, (_, name) in enumerate(expected)],
        )

    def test_invalid_durations_are_not_offered_to_sink(self):
        invalid = (True, False, float("nan"), float("inf"), float("-inf"), -1, -0.1,
                   2**31, 10**100, "12", None, {"ms": 12})
        with patch.object(latency_tracking, "log_pipeline_latency", AsyncMock()) as writer:
            for value in invalid:
                with self.subTest(value=value):
                    bridge.bridge_unified_turn_breakdown_to_pipeline(
                        object(), org_id="org-a", breakdown={
                            "registry_tools_ms": value,
                            "wall_to_first_token_ms": value,
                            "model_total_ms": 2**31 - 1,
                        },
                    )
            self.assertEqual(writer.await_count, len(invalid))
            self.assertTrue(all(c.kwargs["stage_name"] == "unified_model_total"
                                and c.kwargs["duration_ms"] == 2**31 - 1 for c in writer.await_args_list))

    def test_empty_scope_or_no_valid_stages_writes_nothing(self):
        with patch.object(latency_tracking, "log_pipeline_latency", AsyncMock()) as writer:
            for org, breakdown in (("", {"model_ttft_ms": 1}), ("org-a", {}),
                                   ("org-a", {"arbitrary_stage": 10, "wall_to_first_token_ms": False})):
                bridge.bridge_unified_turn_breakdown_to_pipeline(object(), org_id=org, breakdown=breakdown)
            writer.assert_not_awaited()

    def test_sink_failure_does_not_drop_later_stages_or_log_payload(self):
        writer = AsyncMock(side_effect=[RuntimeError("private-provider-payload"), None, None])
        with patch.object(latency_tracking, "log_pipeline_latency", writer), patch.object(bridge.logger, "debug") as debug:
            bridge.bridge_unified_turn_breakdown_to_pipeline(
                object(), org_id="org-a", breakdown={
                    "registry_tools_ms": 1, "model_ttft_ms": 2, "wall_to_first_token_ms": 3,
                },
            )
        self.assertEqual(writer.await_count, 3)
        self.assertEqual(writer.await_args_list[-1].kwargs["stage_name"], "unified_wall_ttft")
        self.assertIn("RuntimeError", repr(debug.call_args))
        self.assertNotIn("private-provider-payload", repr(debug.call_args))


class TestBridgeAsync(IsolatedAsyncioTestCase):
    async def test_scheduled_values_are_a_snapshot_not_mutable_producer_reference(self):
        writer = AsyncMock()
        breakdown = {"registry_tools_ms": 1, "wall_to_first_token_ms": 2}
        with patch.object(latency_tracking, "log_pipeline_latency", writer):
            bridge.bridge_unified_turn_breakdown_to_pipeline(object(), org_id="org-a", breakdown=breakdown)
            writer.assert_not_called()
            breakdown["registry_tools_ms"] = 999
            breakdown["wall_to_first_token_ms"] = False
            breakdown["model_ttft_ms"] = 777
            await asyncio.sleep(0)
        self.assertEqual(
            [(c.kwargs["stage_name"], c.kwargs["duration_ms"]) for c in writer.await_args_list],
            [("unified_registry_tools", 1), ("unified_wall_ttft", 2)],
        )

    async def test_canonical_writer_rejects_invalid_values_even_without_bridge(self):
        db = _RecordingDB()
        clickhouse = SimpleNamespace(insert_events=AsyncMock())
        with patch("app.services.clickhouse_service.get_clickhouse_service", return_value=clickhouse), \
                patch.object(latency_tracking, "get_supabase_client", side_effect=AssertionError("live database forbidden")):
            for invalid in (False, True, float("nan"), float("inf"), -1, 2**31):
                await latency_tracking.log_pipeline_latency(
                    object(), org_id="org-a", stage_name="generation", duration_ms=invalid, client=db,
                )
            self.assertEqual(db.rows, [])
            clickhouse.insert_events.assert_not_called()
            await latency_tracking.log_pipeline_latency(
                object(), org_id="org-a", stage_name="generation", duration_ms=0, client=db,
            )
            await asyncio.sleep(0)
        self.assertEqual([(row["stage_name"], row["duration_ms"]) for row in db.rows], [("generation", 0)])
        clickhouse.insert_events.assert_awaited_once()

    async def test_authoritative_sink_failure_does_not_replicate_or_log_payload(self):
        db = _RecordingDB()
        clickhouse = SimpleNamespace(insert_events=AsyncMock())
        with patch.object(db, "execute", side_effect=RuntimeError("private-db-payload")), \
                patch("app.services.clickhouse_service.get_clickhouse_service", return_value=clickhouse), \
                patch.object(latency_tracking.logger, "debug") as debug:
            await latency_tracking.log_pipeline_latency(
                object(), org_id="org-a", stage_name="generation", duration_ms=1, client=db,
            )
            await asyncio.sleep(0)
        clickhouse.insert_events.assert_not_awaited()
        self.assertIn("RuntimeError", repr(debug.call_args))
        self.assertNotIn("private-db-payload", repr(debug.call_args))

    async def test_real_writer_defers_discarded_speculation_and_replays_adopted_once(self):
        # The actual latency writer and scope own admission; the two sinks are
        # recording doubles. No correlation is enabled and no model is invoked.
        db = _RecordingDB()
        clickhouse = SimpleNamespace(insert_events=AsyncMock())
        settings = object()

        def emit(scope):
            with speculative_scope(scope):
                bridge.bridge_unified_turn_breakdown_to_pipeline(
                    settings, org_id="org-a", client=db,
                    breakdown={"model_ttft_ms": 17, "wall_to_first_token_ms": 21},
                    message_id=None, model_used="fixture",
                )

        with patch("app.services.clickhouse_service.get_clickhouse_service", return_value=clickhouse), \
                patch.object(latency_tracking, "get_supabase_client", side_effect=AssertionError("live database forbidden")):
            discarded = SpeculativeScope()
            emit(discarded)
            await asyncio.sleep(0)
            self.assertEqual(discarded.deferred_labels, ["latency.pipeline", "latency.pipeline"])
            self.assertEqual(discarded.discard(), 2)
            self.assertEqual(db.rows, [])
            clickhouse.insert_events.assert_not_awaited()

            straggler = SpeculativeScope()
            emit(straggler)
            self.assertEqual(straggler.discard(), 0)
            await asyncio.sleep(0)
            self.assertEqual(db.rows, [])
            clickhouse.insert_events.assert_not_awaited()

            adopted = SpeculativeScope()
            emit(adopted)
            await asyncio.sleep(0)
            self.assertEqual(adopted.deferred_labels, ["latency.pipeline", "latency.pipeline"])
            self.assertEqual(db.rows, [])
            self.assertEqual(await adopted.commit(), 2)
            await asyncio.sleep(0)
            self.assertEqual(await adopted.commit(), 0)
            await asyncio.sleep(0)

        self.assertEqual(
            [(r["stage_name"], r["duration_ms"]) for r in db.rows],
            [("unified_model_ttft", 17), ("unified_wall_ttft", 21)],
        )
        self.assertTrue(all(r["org_id"] == "org-a" and r["message_id"] is None for r in db.rows))
        self.assertEqual(clickhouse.insert_events.await_count, 2)
        rows = [c.args[1][0] for c in clickhouse.insert_events.await_args_list]
        self.assertTrue(all(c.args[0] == "gravitre.pipeline_events" for c in clickhouse.insert_events.await_args_list))
        self.assertEqual([(r["stage_name"], r["duration_ms"]) for r in rows],
                         [("unified_model_ttft", 17), ("unified_wall_ttft", 21)])
        self.assertTrue(all(r["org_id"] == "org-a" and r["message_id"] is None for r in rows))
