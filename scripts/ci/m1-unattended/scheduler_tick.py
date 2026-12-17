"""Run one bounded real promotion scheduler iteration in an isolated fixture.

Only time, fixture org discovery and the unrelated memory evaluation are
controlled. Measurement, source reads, learning delivery and replanning invoke
the existing application functions unchanged. Returned values are observations,
not replacements. No product module is rewritten.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch


async def run_product_tick(*, client, org_id, clock, settings):
    from app.schedulers import memory_promotion_scheduler as promotion
    from app.services import (objective_capability_composer as composer,
                              outcome_attribution_service as attribution,
                              play_outcome_measurement as measurement,
                              strategy_performance_ledger as ranking)

    if not org_id or clock.utcoffset() is None:
        raise ValueError("A bound fixture org and aware due clock are required")
    sleeps, measured, replanned, learning_scope = [], [], [], []
    def ledger_scope():
        # Observe the actual singleton before delivery, without constructing it
        # or modifying settings. A cached old profile is not proof of scope.
        ledger = getattr(ranking, "_ledger", None)
        profile = getattr(ledger, "settings", None)
        configured = getattr(settings, "objective_verified_reuse_qualification_environment_id", None)
        return {
            "ledger_present": ledger is not None,
            "ledger_scope_matches": bool(profile and configured
                and getattr(profile, "objective_verified_reuse_qualification_enabled", False)
                and getattr(profile, "objective_verified_reuse_qualification_org_id", None) == org_id
                and getattr(profile, "objective_verified_reuse_qualification_environment_id", None) == configured),
        }
    real_measure, real_replan = measurement.measure_pending_play_results, composer.replan_due_objectives

    class TickDone(Exception):
        pass

    async def sleep(delay):
        sleeps.append(delay)
        if len(sleeps) == 2:
            raise TickDone

    async def evaluate(own_org):
        if own_org != org_id:
            raise AssertionError("not the registered fixture org")
        return {}

    def observe_measure(*args, **kwargs):
        if args != (client,) or kwargs.get("org_id") != org_id or kwargs.get("settings") is not settings:
            raise AssertionError("measurement escaped the signed-in scope")
        before_scope = ledger_scope()
        value = real_measure(*args, **kwargs)
        learning_scope.append({"before": before_scope, "after": ledger_scope()})
        measured.append(value)
        return value

    def observe_replan(*args, **kwargs):
        if args != (client,) or kwargs.get("org_id") != org_id or kwargs.get("settings") is not settings:
            raise AssertionError("replan escaped the signed-in scope")
        value = real_replan(*args, **kwargs)
        replanned.append(value)
        return value

    service = attribution.OutcomeAttributionService(settings)
    with (
        patch.object(promotion, "asyncio", SimpleNamespace(sleep=sleep, to_thread=asyncio.to_thread)),
        patch.object(promotion, "get_active_org_ids", return_value=[org_id]),
        patch.object(promotion, "get_memory_promotion_service", return_value=SimpleNamespace(run_evaluation=evaluate)),
        patch.object(attribution, "get_outcome_attribution_service", return_value=service),
        patch.object(service, "_client", return_value=client),
        patch.object(measurement, "_now", return_value=clock),
        patch.object(service, "_now", return_value=clock),
        patch.object(composer, "_now", return_value=clock),
        patch.object(ranking, "_now", return_value=clock),
        patch.object(measurement, "measure_pending_play_results", observe_measure),
        patch.object(composer, "replan_due_objectives", observe_replan),
    ):
        try:
            await promotion._promotion_loop(120, settings)
        except TickDone:
            pass
    summary = measured[0] if len(measured) == 1 and isinstance(measured[0], dict) else {}
    delivery = summary.get("learning_delivery") or {}
    return {
        "loop_completed": sleeps == [120, 120],
        "measurement_completed_once": len(measured) == 1 and bool(summary)
            and not any(summary.get(k) for k in ("errors", "measurement_scan_failed", "learning_pending"))
            and not any(delivery.get(k) for k in ("errors", "pending")),
        "replan_completed_once": len(replanned) == 1 and isinstance(replanned[0], dict),
        "summary": summary,
        "learning_scope": learning_scope[0] if len(learning_scope)==1 else {},
        "replan": replanned[0] if len(replanned) == 1 and isinstance(replanned[0], dict) else {},
    }


def verify_update_ticks(*, ticks, early_decisions, early_credit, due_decisions,
                        repeated_decisions, due_credit, repeated_credit, approved_sources,
                        independent_reads, before_writes, after_writes):
    """Grade independent observations of the original N scheduled decision."""
    early, due, replay = ticks if len(ticks) == 3 else ({}, {}, {})
    def zero(value):
        return type(value) is int and value == 0
    def verified(tick):
        return all(tick.get(k) is True for k in ("loop_completed", "measurement_completed_once", "replan_completed_once"))
    owners = [r.get("metadata") or {} for r in due_decisions]
    record = approved_sources[0] if len(approved_sources) == 1 and isinstance(approved_sources[0], dict) else {}
    source_id = record.get("record_id")
    summary = due.get("summary") or {}
    failures = summary.get("failed")
    return {
        "three_product_scheduler_ticks": len(ticks) == 3 and all(verified(t) for t in ticks),
        "no_early_decision_or_credit": not early_decisions and zero(early_credit.get("creditedReceipts")),
        "due_real_verified_failures": bool(owners) and type(failures) is int and failures == len(owners)
            and all(m.get("verification_state") == "VERIFIED FAILURE" and m.get("source_of_record_verified") is True
                    and m.get("counted_in_total") is False for m in owners),
        "same_approved_record_and_connector": bool(source_id and record.get("connector_id") and record.get("account")
            and record.get("environment")) and all(m.get("measurement_source") == record for m in owners),
        "independent_provider_reread": bool(source_id) and any(r.get("tenant") == "acme" and r.get("method") == "GET"
            and r.get("object_type") == "deals" and r.get("status") == 200 and r.get("record_ids") == [source_id]
            for r in independent_reads) and not any(r.get("cross_tenant") for r in independent_reads),
        "zero_duplicate_decisions_or_credit": bool(due_decisions) and sorted(due_decisions, key=lambda r: str(r.get("id"))) == sorted(repeated_decisions, key=lambda r: str(r.get("id")))
            and due_credit == repeated_credit and zero(due_credit.get("creditedReceipts"))
            and zero(due_credit.get("verifiedWithoutReceipt")),
        "no_additional_provider_writes": before_writes == after_writes and isinstance(before_writes, list)
            and len(before_writes) == 1,
    }
