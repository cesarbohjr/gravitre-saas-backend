"""Offline checks for observation plumbing and rejection, not application certification."""
import asyncio
import copy
from datetime import datetime, timezone, timedelta
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
from scheduler_tick import run_product_tick, verify_update_ticks
from observe import later_update_clocks, verify_later_update, LATER_UPDATE_KEYS, verify_dated_update, DATED_UPDATE_KEYS, verify_dated_learning, DATED_LEARNING_KEYS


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

    def test_later_clock_respects_actual_cadence_and_target(self):
        contract = {"target": {"window": {"kind": "dated", "timezone": "UTC",
            "start": "2026-12-01", "end": "2026-12-31"}}}
        plan = dict(contract=contract, planned_at="2026-12-02T00:00:00+00:00")
        after = datetime(2026, 12, 3, tzinfo=timezone.utc)
        later, replay, close, repeated = later_update_clocks(plan, after, timedelta(days=7))
        self.assertEqual(later, datetime(2026, 12, 9, 0, 5, tzinfo=timezone.utc))
        self.assertEqual(replay-later, timedelta(minutes=1))
        self.assertEqual(close, datetime(2027, 1, 1, 0, 5, tzinfo=timezone.utc))
        self.assertEqual(repeated-close, timedelta(minutes=1))
        with self.assertRaises(ValueError):
            later_update_clocks(plan, close, timedelta(days=7))

    def test_later_plan_requires_fresh_scoped_candidates_and_honest_verdict(self):
        target = dict(value=100, currency="USD", window={"start":"2026-12-01", "end":"2026-12-31"})
        contract = dict(environmentId="workspace", target=target, metricKey="won_revenue")
        original = dict(id="zero", candidates=[])
        confirmed = dict(id="one", revision=2, org="tenant", environment="workspace", contract=contract)
        later = dict(confirmed, id="two", revision=3, reason="scheduled", candidates=["shadow"],
            strategy={"source":"strategy_performance_ledger", "learningCandidateIds":["shadow"]})
        terminal = dict(later, id="three", revision=4, reason="dated_outcome_verdict", verdict=dict(
            identity="terminal", verdict="inconclusive", scope="receipted_objective_contribution",
            evidenceFingerprint=None, target=target["value"], currency=target["currency"], window=target["window"]))
        snapshot = dict(writes=[1], rows=[2], credit={"creditedReceipts":0}, runs=[3])
        learning = [{"metadata":{"metric_key":"won_revenue","learning_candidate":{"id":"shadow"}}},
                    {"metadata":{"metric_key":"deals_won","learning_candidate":{"id":"support"}}}]
        tick = dict(loop_completed=True, measurement_completed_once=True, replan_completed_once=True)
        args = dict(original=original, confirmed=confirmed, later=later, replay=copy.deepcopy(later),
            terminal=terminal, terminal_replay=copy.deepcopy(terminal), ticks=[tick]*4,
            learning_rows=learning, final_learning_rows=copy.deepcopy(learning),
            original_learning_exact=True, before=snapshot, after=copy.deepcopy(snapshot))
        checks = verify_later_update(**args)
        self.assertEqual(set(checks), set(LATER_UPDATE_KEYS))
        self.assertTrue(all(checks.values()), checks)
        for edit in (
            lambda a: a["later"].update(id="one"),
            lambda a: a["later"].update(stale_candidates=["shadow"]),
            lambda a: a["later"]["strategy"]["learningCandidateIds"].append("support"),
            lambda a: a["later"].update(strategy={"source":"other", "learningCandidateIds":["shadow"]}),
            lambda a: a["terminal"]["verdict"].update(evidenceFingerprint="fabricated"),
            lambda a: a["terminal"]["verdict"].update(contributionStatus="missed"),
            lambda a: a["replay"].update(id="different"),
            lambda a: a["after"].update(runs=[3, 4]),
            lambda a: a["final_learning_rows"].append({"metadata":{}}),
            lambda a: a.update(original_learning_exact=False),
        ):
            altered = copy.deepcopy(args); edit(altered)
            self.assertFalse(all(verify_later_update(**altered).values()))

    def test_dated_update_requires_actual_receipt_evidence_and_changed_approach(self):
        fp = "a"*64
        target = {"value":100,"currency":"USD","window":{"kind":"dated","timezone":"UTC","start":"2027-01-01","end":"2027-01-31"}}
        receipt = {"receiptId":"receipt","runId":"run"}
        source = {"record_id":"9001000","environment":"staging"}
        original = dict(id="old",org="tenant",environment="workspace",approach=[("forecast-hygiene","ready",None,{},None)])
        contract = dict(environmentId="workspace",metricKey="won_revenue",target=target,targetConfirmation=dict(
            parentRevisionId="old",revisionId="confirmed",runId="run",originVerifiedResultId="decision",executionAuthorized=False))
        confirmed = dict(original,id="confirmed",contract=contract,reason="confirmed_in_run_research_target")
        ref = {"receiptId":"receipt","resultId":"decision"}
        pace = dict(status="behind",basis="receipted_objective_contribution",environmentId="workspace",metricKey="won_revenue",
            target=100,currency="USD",windowStart="2027-01-01",windowEnd="2027-01-31",
            measured=0,expected=10,evidenceFingerprint=fp,evidenceRefs=[ref])
        successor = dict(confirmed,id="successor",reason="below_target",signal="dated:behind:"+fp,dated_progress=pace,
            approach=[("forecast-hygiene","ready",None,{},{"disposition":"defer_failed_supporting_approach"})],
            shortfall_review=dict(evidenceFingerprint=fp,executionAuthorized=False,causalSuperiorityEstablished=False,
                supportingReview=dict(deferredPlayKeys=["forecast-hygiene"],alternativePlayKeys=["other"])))
        terminal = dict(successor,id="terminal",reason="dated_outcome_verdict",verdict=dict(verdict="inconclusive",
            contributionStatus="missed",scope="receipted_objective_contribution",window=target["window"],target=100,
            currency="USD",evidenceFingerprint=fp,evidence=dict(pace,status="missed")))
        decision = dict(id="decision",metadata=dict(metric_key="won_revenue",play_key="forecast-hygiene",
            governed_receipt=receipt,verification_state="VERIFIED FAILURE",source_of_record_verified=True,
            counted_in_total=False,currency="USD",business_effective_date="2027-01-01",measurement_source=source))
        tick = dict(loop_completed=True,measurement_completed_once=True,replan_completed_once=True)
        boundary = dict(writes=[1],rows=[1],runs=[1],credit={"creditedReceipts":0})
        args = dict(original=original,confirmed=confirmed,successor=successor,replay=copy.deepcopy(successor),
            terminal=terminal,terminal_replay=copy.deepcopy(terminal),lifecycle=dict(proved=True,receipt=receipt,
            source=source,day="2027-01-01",target=target),decisions=[decision],actioned={"metadata":{"governed_receipt":receipt}},
            ticks=[tick]*6,before=boundary,after=copy.deepcopy(boundary))
        result=verify_dated_update(**args)
        self.assertEqual(set(result["checks"]),set(DATED_UPDATE_KEYS))
        self.assertTrue(all(result["checks"].values()),result)
        for edit in (
            lambda a:a["lifecycle"].update(proved=False),
            lambda a:a["decisions"][0]["metadata"].update(business_effective_date="2026-10-01"),
            lambda a:a["successor"].update(approach=a["confirmed"]["approach"]),
            lambda a:a["successor"]["shortfall_review"].update(executionAuthorized=True),
            lambda a:a["successor"]["dated_progress"].update(evidenceRefs=[]),
            lambda a:a["terminal"]["verdict"].update(evidenceFingerprint=None),
            lambda a:a["terminal"]["verdict"].update(verdict="failed"),
            lambda a:a["after"]["runs"].append(2),
        ):
            changed=copy.deepcopy(args);edit(changed)
            self.assertFalse(all(verify_dated_update(**changed)["checks"].values()))
    
    def test_dated_learning_requires_versioned_shadow_and_actual_later_plan_read(self):
        original=dict(id="original",org="org",environment="workspace",candidates=[])
        contract=dict(environmentId="workspace",metricKey="won_revenue")
        successor=dict(original,id="below",contract=contract,revision=3)
        later=dict(successor,id="later",revision=4,reason="scheduled",candidates=["primary"],
                   strategy={"learningCandidateIds":["primary"],"source":"strategy_performance_ledger","evidenceUsed":False})
        rows=[{"metadata":{"metric_key":metric,"plan_revision_id":"original","learning_candidate":{
            "id":ident,"policy":"verified-play-ranking/v1","state":"shadow"}}} for metric,ident in
            (("won_revenue","primary"),("deals_won","support"))]
        boundary=dict(writes=[1],runs=[1],rows=[1],credit={"creditedReceipts":0})
        tick=dict(loop_completed=True,measurement_completed_once=True,replan_completed_once=True)
        args=dict(original=original,successor=successor,later=later,replay=copy.deepcopy(later),
            terminal=dict(later,id="terminal"),decision_observation={"one_scoped_shadow_per_eligible_verified_loss":True,
                "learning_replay_identical":True},learning_rows=rows,final_learning_rows=copy.deepcopy(rows),
            ticks=[tick,tick],before=boundary,after=copy.deepcopy(boundary))
        proof=verify_dated_learning(**args)
        self.assertEqual(set(proof["checks"]),set(DATED_LEARNING_KEYS))
        self.assertTrue(all(proof["checks"].values()),proof)
        for edit in (
            lambda a:a["learning_rows"][0]["metadata"].update(plan_revision_id="successor"),
            lambda a:a["learning_rows"][0]["metadata"]["learning_candidate"].update(state="promoted"),
            lambda a:a["later"]["strategy"].update(learningCandidateIds=["support"]),
            lambda a:a["later"].update(stale_candidates=["primary"]),
            lambda a:a["later"]["strategy"].update(evidenceUsed=True),
            lambda a:a["final_learning_rows"].append({}),
            lambda a:a["after"]["runs"].append(2),
        ):
            invalid=copy.deepcopy(args); edit(invalid)
            self.assertFalse(all(verify_dated_learning(**invalid)["checks"].values()))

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
