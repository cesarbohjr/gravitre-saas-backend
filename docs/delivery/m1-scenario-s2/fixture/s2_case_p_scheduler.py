"""Case P qualification via the actual product promotion loop, using a fixture-only due clock."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

METRIC = "opportunities_created"
FLAGS = (
    "product_ticks_completed", "no_early_credit", "expected_opportunity_credit",
    "same_action_and_receipt", "same_record_and_connector", "independent_provider_read",
    "replay_preserved_decisions", "no_duplicate_credit", "no_won_credit", "no_provider_writes",
)


def _meta(row):
    return row.get("metadata") or {}


def _decision_ids(rows):
    return {r["id"] for r in rows if _meta(r).get("verified_from_actioned_outcome_id")}


def measure(*, client, org_id, objective_id, run_id, record_id, fixture_state, arm):
    from app.config import get_settings
    from app.schedulers import memory_promotion_scheduler as promotion
    from app.services import objective_capability_composer as composer, objective_continuation, play_outcome_measurement
    from app.services import outcome_attribution_service as attribution
    from app.services.objective_outcome_receipts import credit_objective_results
    from app.plays.impact import counts_in_total

    def rows():
        return (client.table(play_outcome_measurement.LEDGER).select("id,metadata,created_at,workflow_run_id")
                .eq("org_id", org_id).eq("workflow_run_id", run_id).execute().data or [])

    def credit(values):
        return credit_objective_results(values, objective_id)

    initial = rows()
    actions = [r for r in initial if _meta(r).get("verification_state") == "ACTIONED"]
    rejected = arm == "reject"
    if len(actions) != (0 if rejected else 1):
        return {"result": "unexpected_actioned_count", "passed": False}
    receipts = (client.table("write_invoke_idempotency").select("id,status,connector_id,verified_record_id")
                .eq("org_id", org_id).eq("authority_run_id", run_id).execute().data or [])
    if len(receipts) != (0 if rejected else 1):
        return {"result": "unexpected_receipt_count", "passed": False}
    anchor = (datetime.now(timezone.utc) if rejected else
              datetime.fromisoformat(str(actions[0]["created_at"]).replace("Z", "+00:00")))
    settings = get_settings()
    ticks = []

    async def evaluate(own_org):
        if own_org != org_id:
            raise AssertionError("not the registered fixture org")
        return {}

    async def no_continue(*_args):
        return None

    class TickDone(Exception):
        pass

    async def tick(clock):
        sleeps = []

        async def sleep(delay):
            sleeps.append(delay)
            if len(sleeps) == 2:
                raise TickDone

        # Real scheduler loop, real product measurement service and default CRM read.
        # Skip unrelated memory, replan and continuation jobs in this measurement check.
        service = attribution.OutcomeAttributionService(settings)
        with (
            patch.object(promotion, "asyncio", SimpleNamespace(sleep=sleep, to_thread=asyncio.to_thread)),
            patch.object(promotion, "get_active_org_ids", return_value=[org_id]),
            patch.object(promotion, "get_memory_promotion_service", return_value=SimpleNamespace(run_evaluation=evaluate)),
            patch.object(attribution, "get_outcome_attribution_service", return_value=service),
            patch.object(service, "_client", return_value=client),
            patch.object(play_outcome_measurement, "_now", return_value=clock),
            patch.object(service, "_now", return_value=clock),
            patch.object(composer, "replan_due_objectives", return_value=None),
            patch.object(objective_continuation, "continue_due_objectives", no_continue),
        ):
            try:
                await promotion._promotion_loop(120, settings)
            except TickDone:
                ticks.append(sleeps == [120, 120])

    boundary = fixture_state.snapshot()
    asyncio.run(tick(anchor + timedelta(hours=23)))
    early = rows()
    due_cursor = len(fixture_state.snapshot()["requests"])
    asyncio.run(tick(anchor + timedelta(hours=25)))
    due = rows()
    observed_reads = fixture_state.snapshot()["requests"][due_cursor:]
    asyncio.run(tick(anchor + timedelta(hours=26)))
    replay = rows()
    final = fixture_state.snapshot()
    early_credit, due_credit, replay_credit = map(credit, (early, due, replay))
    metrics = due_credit["attributedToObjective"]
    successes = [r for r in due if _meta(r).get("verification_state") == "VERIFIED SUCCESS"
                 and _meta(r).get("metric_key") == METRIC and counts_in_total(_meta(r))]
    if rejected:
        lineage_ok = source_ok = not successes
        read_ok = not any(r.get("object_type") == "deals" and r.get("method") == "GET" for r in observed_reads)
    else:
        a, rc = actions[0], receipts[0]
        expected = _meta(a).get("governed_receipt") or {}
        v = _meta(successes[0]) if len(successes) == 1 else {}
        bound = v.get("governed_receipt") or {}
        src = expected.get("source") or {}
        lineage_ok = (bool(rc.get("id")) and rc.get("status") == "completed"
                      and expected.get("receiptId") == bound.get("receiptId") == rc.get("id")
                      and str(v.get("verified_from_actioned_outcome_id") or "") == str(a["id"]))
        source_ok = (bool(record_id) and src.get("record_id") == rc.get("verified_record_id") == str(record_id)
                     and bool(rc.get("connector_id")) and src.get("connector_id") == rc["connector_id"]
                     and bool(src.get("environment")) and bool(src.get("account"))
                     and src == v.get("measurement_source"))
        read_ok = (any(r.get("tenant") == "acme" and r.get("method") == "GET"
                       and r.get("object_type") == "deals" and r.get("status") == 200
                       and r.get("record_ids") == [str(record_id)] for r in observed_reads)
                   and not any(r.get("cross_tenant") for r in observed_reads))
    expected_count = 0 if rejected else 1
    checks = {
        "product_ticks_completed": ticks == [True, True, True],
        "no_early_credit": (not _decision_ids(initial) and not _decision_ids(early)
                            and not early_credit["attributedToObjective"] and early_credit["creditedReceipts"] == 0),
        "expected_opportunity_credit": (metrics.get(METRIC, 0) == expected_count and len(successes) == expected_count
                                        and due_credit["creditedReceipts"] == expected_count
                                        and due_credit["verifiedWithoutReceipt"] == 0),
        "same_action_and_receipt": lineage_ok,
        "same_record_and_connector": source_ok,
        "independent_provider_read": read_ok,
        "replay_preserved_decisions": _decision_ids(due) == _decision_ids(replay),
        "no_duplicate_credit": due_credit == replay_credit,
        "no_won_credit": metrics.get("deals_won", 0) == metrics.get("won_revenue", 0) == 0,
        "no_provider_writes": final["writes"] == boundary["writes"],
    }
    return {"result": "measured", **checks, "passed": all(checks.values())}
