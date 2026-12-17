"""Offline checks for observation plumbing and rejection, not application certification."""
import asyncio
import copy
from datetime import datetime, timezone
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
from scheduler_tick import run_product_tick, verify_update_ticks


def evidence():
    source = dict(record_id="synthetic", connector_id="connector", account="sandbox", environment="staging")
    row = dict(id="decision", metadata=dict(verification_state="VERIFIED FAILURE",
        source_of_record_verified=True, counted_in_total=False, measurement_source=source))
    tick = dict(loop_completed=True, measurement_completed_once=True, replan_completed_once=True)
    ticks = [dict(tick), dict(tick, summary={"failed": 1}), dict(tick)]
    credits = dict(creditedReceipts=0, verifiedWithoutReceipt=0)
    return dict(ticks=ticks, early_decisions=[], early_credit=credits, due_decisions=[row],
        repeated_decisions=[copy.deepcopy(row)], due_credit=credits, repeated_credit=dict(credits),
        approved_sources=[source], independent_reads=[dict(tenant="acme", method="GET",
            object_type="deals", status=200, record_ids=["synthetic"])], before_writes=[{"effect": 1}], after_writes=[{"effect": 1}])


class TickTests(unittest.TestCase):
    def test_exact_negative_case(self):
        self.assertTrue(all(verify_update_ticks(**evidence()).values()))

    def test_refuse_false_or_missing_observations(self):
        for edit in (
            lambda e: e["ticks"][0].update(measurement_completed_once=False),
            lambda e: e["ticks"][1]["summary"].update(failed=True),
            lambda e: e["early_decisions"].append({}),
            lambda e: e["due_decisions"][0]["metadata"].update(verification_state="VERIFIED SUCCESS"),
            lambda e: e["due_decisions"][0]["metadata"].update(source_of_record_verified=False),
            lambda e: e["due_decisions"][0]["metadata"].update(measurement_source={"record_id": "different"}),
            lambda e: e["independent_reads"][0].update(record_ids=["different"]),
            lambda e: e["independent_reads"][0].update(cross_tenant=True),
            lambda e: e["repeated_decisions"].append({"id":"duplicate"}),
            lambda e: e["after_writes"].append({"effect": 2}),
        ):
            e = evidence()
            edit(e)
            self.assertFalse(all(verify_update_ticks(**e).values()))

    def test_shared_carrier_observes_underlying_calls_and_rejects_wrong_org(self):
        settings, client = object(), object()
        clock = datetime.now(timezone.utc)
        for wrong_org in (False, True):
            calls = []
            promotion = ModuleType("memory_promotion_scheduler")
            composer = ModuleType("objective_capability_composer")
            measurement = ModuleType("play_outcome_measurement")
            ranking = ModuleType("strategy_performance_ledger")
            attribution = ModuleType("outcome_attribution_service")
            for module in (composer, measurement, ranking):
                module._now = lambda: None
            promotion.asyncio = asyncio
            promotion.get_active_org_ids = lambda *_args: []
            promotion.get_memory_promotion_service = lambda *_args: None
            def real_measure(*args, **kwargs):
                calls.append(("measure", measurement._now()))
                return {"failed": 1}
            def real_replan(*args, **kwargs):
                calls.append(("replan", composer._now()))
                return {"scanned": 1, "replanned": 0}
            measurement.measure_pending_play_results = real_measure
            composer.replan_due_objectives = real_replan
            class Service:
                def __init__(self, settings):
                    self.settings = settings
                def _client(self):
                    return None
                def _now(self):
                    return None
            attribution.OutcomeAttributionService = Service
            attribution.get_outcome_attribution_service = lambda _: None
            # Test double for loop boundary only. It calls the real wrappers and
            # records whether a wrong-org request was refused before forwarding.
            async def loop(interval, settings):
                await promotion.asyncio.sleep(interval)
                service = attribution.get_outcome_attribution_service(settings)
                self.assertIs(service._client(), client)
                if wrong_org:
                    with self.assertRaises(AssertionError):
                        measurement.measure_pending_play_results(client, settings=settings, org_id="foreign")
                else:
                    measurement.measure_pending_play_results(client, settings=settings, org_id="own")
                    composer.replan_due_objectives(client, settings=settings, org_id="own")
                await promotion.asyncio.sleep(interval)
            promotion._promotion_loop = loop
            modules = {"app": ModuleType("app"), "app.schedulers": SimpleNamespace(memory_promotion_scheduler=promotion),
                "app.services": SimpleNamespace(objective_capability_composer=composer,
                    outcome_attribution_service=attribution, play_outcome_measurement=measurement, strategy_performance_ledger=ranking)}
            with patch.dict(sys.modules, modules):
                result = asyncio.run(run_product_tick(client=client, org_id="own", clock=clock, settings=settings))
            self.assertTrue(result["loop_completed"])
            self.assertEqual(result["measurement_completed_once"], not wrong_org)
            self.assertEqual(result["replan_completed_once"], not wrong_org)
            self.assertEqual(calls, [] if wrong_org else [("measure", clock), ("replan", clock)])
            self.assertIs(measurement.measure_pending_play_results, real_measure)
            self.assertIs(composer.replan_due_objectives, real_replan)


if __name__ == "__main__":
    unittest.main()
