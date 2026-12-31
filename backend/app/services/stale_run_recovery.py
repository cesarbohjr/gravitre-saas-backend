"""Recover workflow runs left in flight by a worker restart or crash.

A run executes inside one worker process. If that process dies, the run stays
``running`` (or ``verifying``) forever: production on 2026-10-13 had 19 runs
``running`` since June to September with no step activity. Users see a run
that never ends, and nothing tells them whether its effects happened.

This sweep never re-executes anything. For each run with no activity for longer
than the threshold:

* a ``running`` step that may have reached a provider (a write tool call, a
  send, a delegated agent) makes the run ``flagged_for_review``: someone must
  check the source system before anything is retried;
* otherwise the run is ``failed`` with an explicit interruption message, since
  no external effect was in flight;
* a run stuck ``verifying`` becomes ``verification_inconclusive`` (the write
  was accepted; the read-back never finished).

One case is settled instead of flagged (S2 G3-5): the run's only running step
holds the run's one write receipt whose dispatch was committed. The sweep then
fences that receipt to ``uncertain`` through the existing claim (only once its
lease has expired), reads the provider back with the receipt's bound connector
and original arguments, and requires every sealed value to be present. Only
then does it settle the receipt (``settle_reconciled_run_write``), complete the
step with the reconciliation evidence and continue the run through the queue job
(inline when no queue is available, as a new run would), from the next step:
completed steps are never executed again. An absent, differing
or unknown result is ``flagged_for_review`` as before. Nothing is re-dispatched.

Interrupted steps are marked ``failed`` with ``error_code='interrupted'``.
Every transition is compare-and-set on the old status, so concurrent replicas
or a late-finishing worker win over the sweep, and each recovery is audited.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.logging import get_logger
from app.core.safe_dict import safe_normalize_stored_dict
from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG

logger = get_logger(__name__)

INTERRUPTED = "interrupted"
_PAGE = 200


@dataclass
class RecoveryDecision:
    run_id: str
    org_id: str
    from_status: str
    to_status: str
    reason: str
    interrupted_steps: list[str] = field(default_factory=list)
    write_in_flight: bool = False
    never_started: bool = False  # No step has begun, so its charge is taken back as it is closed.
    idle_before: datetime | None = None  # A run set running since then is left alone.
    not_settled: str | None = None  # Why the write could not be confirmed, kept on the audit record.

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "org_id": self.org_id,
            "from_status": self.from_status,
            "to_status": self.to_status,
            "reason": self.reason,
            "interrupted_steps": list(self.interrupted_steps),
            "write_in_flight": self.write_in_flight,
            "not_settled": self.not_settled,
        }


def _ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _last_activity(run: dict[str, Any], steps: list[dict[str, Any]]) -> datetime | None:
    # Approving, resuming or retrying a run sets it running again, however long ago it was created.
    stamps = [_ts(run.get("created_at")), _ts(run.get("running_since"))]
    for s in steps:
        stamps.extend(_ts(s.get(k)) for k in ("created_at", "started_at", "completed_at"))
    stamps = [t for t in stamps if t]
    return max(stamps) if stamps else None


def _step_may_have_external_effect(step: dict[str, Any]) -> bool:
    from app.services.outcome_verification import step_action, step_is_consequential

    try:
        action = step_action(step)
        if str(step.get("step_type") or "").strip().lower() == "invoke_tool":
            # A worker can die before writing its action snapshot, or its old
            # catalog entry can disappear. Neither proves that retry is safe.
            if not action:
                return True
            from app.connectors.action_catalog.registry import get_action_spec
            from app.services.catalog_write_authority import find_matrix_entry_for_invoke_action

            if get_action_spec(action) is None and find_matrix_entry_for_invoke_action(action) is None:
                return True
        return bool(step_is_consequential(step.get("step_type"), action))
    except Exception:  # noqa: BLE001  (unknown means assume it may have)
        return True


def decide(run: dict[str, Any], steps: list[dict[str, Any]], *, now: datetime, threshold: timedelta,
           verifying_threshold: timedelta) -> RecoveryDecision | None:
    status = str(run.get("status") or "")
    last = _last_activity(run, steps)
    if last is None:
        return None
    if status == "verifying":
        if now - last < verifying_threshold:
            return None
        return RecoveryDecision(
            run_id=str(run["id"]),
            org_id=str(run["org_id"]),
            from_status=status,
            to_status="verification_inconclusive",
            reason=(
                "The write was accepted but its read-back did not finish "
                f"(no activity since {last.isoformat()}). Check the source system to confirm."
            ),
        )
    if status != "running" or now - last < threshold:
        return None
    in_flight = [s for s in steps if str(s.get("status") or "") == "running"]
    risky = [s for s in in_flight if _step_may_have_external_effect(s)]
    if risky:
        return RecoveryDecision(
            run_id=str(run["id"]),
            org_id=str(run["org_id"]),
            from_status=status,
            to_status="flagged_for_review",
            reason=(
                "Interrupted while a step that changes an external system was in progress "
                f"(no activity since {last.isoformat()}). It may or may not have taken effect: "
                "check the source system before retrying. Nothing was re-run."
            ),
            interrupted_steps=[str(s.get("id")) for s in in_flight],
            write_in_flight=True,
        )
    return RecoveryDecision(
        run_id=str(run["id"]),
        org_id=str(run["org_id"]),
        from_status=status,
        to_status="failed",
        reason=(
            f"Interrupted: no progress since {last.isoformat()} (worker restart or crash). "
            "No external change was in progress. Nothing was re-run."
        ),
        interrupted_steps=[str(s.get("id")) for s in in_flight],
        never_started=all(s.get("status") == "pending" and not s.get("started_at") for s in steps),
        idle_before=now - threshold,
    )


_RECEIPT_COLUMNS = (
    "idempotency_key,org_id,status,claim_generation,dispatch_claim_generation,dispatch_committed_at,"
    "authority_run_id,invoke_action,logical_action_id,lease_expires_at,connector_id,original_args,"
    "recovery_context_bound_at,result"
)
CONTINUED = "continued"


@dataclass
class _Settlement:
    """What the committed-write path decided for one stale run."""

    outcome: str  # "continued", "flag" (apply the decision as today) or "skip" (leave the run this tick)
    detail: str = ""


def _committed_in_own_generation(row: dict[str, Any]) -> bool:
    return bool(row.get("dispatch_committed_at")) and row.get("dispatch_claim_generation") is not None \
        and row.get("dispatch_claim_generation") == row.get("claim_generation")


def _settled_by_reconciliation(row: dict[str, Any]) -> bool:
    result = row.get("result") if isinstance(row.get("result"), dict) else {}
    return row.get("status") == "completed" and result.get("settlement") == "reconciliation"


def _run_receipts(client: Any, org_id: str, run_id: str) -> list[dict[str, Any]]:
    rows = (
        client.table("write_invoke_idempotency")
        .select(_RECEIPT_COLUMNS)
        .eq("org_id", org_id)
        .eq("authority_run_id", run_id)
        .execute()
    ).data or []
    return [r for r in rows if isinstance(r, dict) and str(r.get("org_id")) == str(org_id)
            and str(r.get("authority_run_id")) == str(run_id)]


def _receipt(client: Any, org_id: str, run_id: str, key: str) -> dict[str, Any] | None:
    return next((r for r in _run_receipts(client, org_id, run_id) if r.get("idempotency_key") == key), None)


def _node_action(client: Any, run: dict[str, Any], step: dict[str, Any]) -> str:
    """The invoke action of the step's node in the run's definition snapshot ("" when unknown).

    A running step row carries no input snapshot yet, so the node definition is
    what ties the step to the write receipt. When another node of the run has the
    same action, a receipt cannot be tied to this step, so the action is unknown
    and the run is flagged.
    """
    from app.services.outcome_verification import step_action

    node_id = str(step.get("step_id") or "")
    if not node_id:
        return ""
    rows = (
        client.table("workflow_runs").select("definition_snapshot")
        .eq("id", run["id"]).eq("org_id", run["org_id"]).limit(1).execute()
    ).data or []
    definition = (rows[0] or {}).get("definition_snapshot") if rows else None
    definition = definition if isinstance(definition, dict) else {}
    graph = definition.get("graph") if isinstance(definition.get("graph"), dict) else {}
    for collection in (graph.get("nodes"), definition.get("steps")):
        nodes = [n for n in collection if isinstance(n, dict)] if isinstance(collection, list) else []
        actions = {str(n.get("id") or ""): step_action({"config": n.get("config")}) or step_action(n) for n in nodes}
        action = actions.get(node_id) or ""
        if action:
            # Another node with the same action makes the run's receipts ambiguous: unknown.
            same = [nid for nid, a in actions.items() if nid != node_id and _same_action(a, action)]
            return "" if same else action
    return ""


def _same_action(left: str, right: str) -> bool:
    a, b = str(left or "").strip().lower(), str(right or "").strip().lower()
    if not a or not b:
        return False
    if a == b:
        return True
    try:
        from app.connectors.action_catalog.tool_aliases import resolve_registry_action
        from app.services.tool_service import list_registered_actions

        registered = set(list_registered_actions())
        ra, rb = resolve_registry_action(a, registered), resolve_registry_action(b, registered)
        if ra == rb:
            return True
        # A capability node (``capability.crm.deal.update``) is dispatched as the provider action it
        # resolved to at run time, and the receipt records that provider action
        # (``hubspot.deals.update``). They are the same action when the provider action is one of the
        # capability's catalog bindings. Two different provider actions never match.
        bound_a, bound_b = _capability_bindings(a, registered), _capability_bindings(b, registered)
        if bound_a is not None and bound_b is not None:
            # Two capabilities that can resolve to one provider action (``email.send`` and
            # ``cs.customer.message`` both bind ``gmail.messages.send``) could write the same receipt
            # action, so a receipt cannot be tied to either: the same action (Nexus 7683289088).
            return bool(bound_a & bound_b)
        return (bound_a is not None and rb in bound_a) or (bound_b is not None and ra in bound_b)
    except Exception:  # noqa: BLE001
        return False


def _capability_bindings(action: str, registered: set[str]) -> set[str] | None:
    """The resolved provider actions a capability binds, or None when ``action`` is not a capability."""
    from app.capability_ontology.registry import get_capability
    from app.connectors.action_catalog.tool_aliases import resolve_registry_action

    definition = get_capability(action.removeprefix("capability.").strip())
    if definition is None:
        return None
    return {resolve_registry_action(str(b.action_key).strip().lower(), registered) for b in definition.bindings}


def _write_hidden_in_flight(client: Any, run: dict[str, Any], steps: list[dict[str, Any]],
                            decision: RecoveryDecision) -> bool:
    """A running step is a write although its row does not show it yet.

    True when the run holds an open receipt whose dispatch committed, or when
    an interrupted step's node in the definition snapshot is a write.
    """
    from app.services.outcome_verification import step_is_consequential

    try:
        if any(_committed_in_own_generation(r) and r.get("status") in ("in_progress", "uncertain")
               for r in _run_receipts(client, decision.org_id, decision.run_id)):
            return True
        interrupted = set(decision.interrupted_steps)
        return any(
            step_is_consequential(s.get("step_type"), _node_action(client, run, s))
            for s in steps if str(s.get("id")) in interrupted
        )
    except Exception as exc:  # noqa: BLE001  (unreadable: keep the step-based decision)
        logger.info("stale_run_write_check_unreadable run_id=%s error=%s", decision.run_id, exc)
        return False


def _as_write_in_flight(decision: RecoveryDecision) -> RecoveryDecision:
    """A committed dispatch with no outcome is a write in flight, whatever the step row shows."""
    return RecoveryDecision(
        run_id=decision.run_id,
        org_id=decision.org_id,
        from_status=decision.from_status,
        to_status="flagged_for_review",
        reason=(
            "Interrupted after a write to an external system was sent and before its result was recorded. "
            "It may or may not have taken effect: check the source system before retrying. Nothing was re-run."
        ),
        interrupted_steps=list(decision.interrupted_steps),
        write_in_flight=True,
    )


def _deal_read_revision(client: Any, run: dict[str, Any], receipt: dict[str, Any],
                        source: Any) -> datetime | None:
    """Refuse a missing or replaced connector even if its public ID is unchanged."""
    from app.connectors.repository import ACTIVE_CONNECTOR_STATUSES, get_connector
    from app.services.approved_measurement_source import connector_account, measurement_source

    origin = measurement_source(source)
    if (not origin or origin != source or "source_system" in origin
            or origin["record_id"] != receipt["original_args"].get("deal_id")
            or origin["connector_id"] != receipt["original_args"].get("connector_id")):
        return None
    rows = [r for r in _run_receipts(client, str(run["org_id"]), str(run["id"]))
            if r.get("invoke_action") == receipt["invoke_action"] and _committed_in_own_generation(r)]
    if len(rows) != 1:
        return None
    stored = rows[0]
    if (any(stored.get(k) != receipt.get(k) for k in ("connector_id", "original_args", "claim_generation"))
            or _ts(stored.get("dispatch_committed_at")) != _ts(receipt.get("dispatch_committed_at"))):
        return None
    row = get_connector(client, str(run["org_id"]), origin["connector_id"],
                        environment_name=run["environment"]) or {}
    revision = _ts(row.get("updated_at"))
    # Ordinary receipts seal the account and binding time, not a connector
    # version ID. Reject a connector changed since binding and pin the
    # current revision across the read.
    bound = _ts(stored.get("recovery_context_bound_at"))
    if (not revision or not bound or revision > bound
            or row.get("org_id") != str(run["org_id"]) or row.get("id") != origin["connector_id"]
            or row.get("environment") != origin["environment"] or row.get("type") != "hubspot"
            or (row.get("vendor") or "hubspot") != "hubspot"
            or row.get("status") not in ACTIVE_CONNECTOR_STATUSES
            or connector_account(row) != origin["account"]):
        return None
    return revision


def _reconcile_from_recovery_context(run: dict[str, Any], step: dict[str, Any], receipt: dict[str, Any],
                                     client: Any, settings: Any):
    """Provider read-back with the receipt's bound connector and original args (never raises)."""
    from app.services.outcome_reconciliation import (
        ReconciliationResult,
        reconcile_uncertain_write,
    )
    from app.services.tool_service import tool_context_from_step
    from app.workflows.registry import StepContext

    try:
        original = receipt.get("original_args")
        environment = run.get("environment")
        if not environment or not isinstance(original, dict) or not receipt.get("connector_id"):
            return ReconciliationResult("unknown", "persisted_recovery_context_missing")
        if original.get("_gravitre_recovery_environment", environment) != environment:
            return ReconciliationResult("unknown", "connector_environment_mismatch")
        source = original.get(RECEIPT_SOURCE_ARG)
        if source is not None and (not isinstance(source, dict)
                                   or source.get("environment") != environment
                                   or str(source.get("connector_id")) != str(receipt["connector_id"])):
            return ReconciliationResult("unknown", "approved_source_mismatch")
        from app.services.write_recovery_service import _contains_redaction
        if _contains_redaction(original):
            return ReconciliationResult("unknown", "redacted_recovery_context")
        step_ctx = StepContext(
            settings=settings,
            org_id=str(run["org_id"]),
            user_id=str(run.get("triggered_by") or "system:stale_run_recovery"),
            run_id=str(run["id"]),
            environment_name=str(environment),
            step_id="stale_run_reconcile",
            step_type=str(step.get("step_type") or ""),
            step_index=0,
            config={"connector_id": str(receipt["connector_id"])},
            parameters={},
            step_outputs={},
            client=client,
            is_dry_run=False,
        )
        ctx = tool_context_from_step(step_ctx)
        next_step = (receipt.get("invoke_action") == "hubspot.deals.update"
                     and isinstance(original.get("properties"), dict)
                     and "hs_next_step" in original["properties"])
        if next_step:
            revision = _deal_read_revision(client, run, receipt, source)
            if revision is None:
                return ReconciliationResult("unknown", "approved_source_mismatch")
            ctx = replace(ctx, expected_measurement_source=source)
        sealed = {k: v for k, v in safe_normalize_stored_dict(receipt, key="original_args").items()
                  if k not in (RECEIPT_SOURCE_ARG, "_gravitre_recovery_environment")}
        result = reconcile_uncertain_write(
            ctx=ctx,
            invoke_action=str(receipt.get("invoke_action") or ""),
            # The approved measurement source is receipt provenance, never a provider argument: it is not a
            # sealed value to read back (A9, #638 7683610046).
            args=sealed,
            confirm_sealed_values=True,
            # A create found by natural key must have been made at or after this write's dispatch commit.
            created_not_before=receipt.get("dispatch_committed_at"),
        )
        if next_step and _deal_read_revision(client, run, receipt, source) != revision:
            return ReconciliationResult("unknown", "approved_source_changed")
        return result
    except Exception as exc:  # noqa: BLE001
        logger.info("stale_run_reconcile_failed run_id=%s err=%s", run.get("id"), exc)
        return ReconciliationResult("unknown", f"reconcile_error:{type(exc).__name__}")


RECONCILIATION_METHOD = "stale_sweep_sealed_readback"


def _sealed_readback_evidence(recon: Any, invoke_action: str) -> dict[str, Any]:
    """The settlement evidence in the accepted shape (Nexus 7682489967): ``record_id``, ``read_action``,
    ``invoke_action``, ``method``, ``fields`` ([{name, sealed, observed, match}]) and ``matched``; the
    read-back's own keys are kept alongside (its method as ``verification_method``)."""
    raw = dict(recon.evidence or {})
    fields = [{"name": c.get("field"), "sealed": c.get("sealed"), "observed": c.get("observed"),
               "match": c.get("match") is True,
               **({"observed_present": c.get("observed_present")} if "observed_present" in c else {})}
              for c in raw.get("compared") or [] if isinstance(c, dict) and c.get("field")]
    return {
        **raw,
        "verification_method": raw.get("method"),
        "resource_id": recon.resource_id,
        "reconciliation": recon.detail,
        "source": "stale_run_recovery",
        "record_id": recon.resource_id,
        "read_action": raw.get("read_action") or getattr(recon, "lookup_action", None),
        "invoke_action": invoke_action,
        "method": RECONCILIATION_METHOD,
        "fields": fields,
        "matched": raw.get("verified") is True and bool(fields) and bool(recon.resource_id) and all(f["match"] for f in fields),
    }


def _valid_settlement_evidence(evidence: dict[str, Any], action: str) -> bool:
    fields = evidence.get("fields")
    sdk = evidence.get("verification_method") == "sdk_field_assert"
    return bool(evidence.get("verified") is True and evidence.get("matched") is True
                and evidence.get("record_id") and evidence.get("record_id") == evidence.get("resource_id")
                and evidence.get("invoke_action") == action and evidence.get("read_action")
                and isinstance(fields, list) and fields
                and all(isinstance(f, dict) and f.get("name") and f.get("match") is True
                        and ((sdk and f.get("observed_present") is True)
                             or (not sdk and f.get("sealed") is not None and f.get("observed") is not None))
                        for f in fields))


def _settle_committed_write(client: Any, run: dict[str, Any], steps: list[dict[str, Any]],
                            now: datetime, settings: Any) -> _Settlement:
    """Settle and continue a run interrupted after its write's dispatch committed.

    Every write is compare-and-set: the claim fences only an expired
    ``in_progress`` receipt, settlement moves only an ``uncertain`` receipt, and
    the step moves only from ``running``. The sweep that wins the step continues
    the run; a late worker or a concurrent sweep that got there first wins.
    """
    from app.services.write_invoke_idempotency import (
        claim_approved_autonomous_write,
        finalize_write_invoke,
        settle_reconciled_run_write,
    )
    org_id, run_id = str(run["org_id"]), str(run["id"])
    running = [s for s in steps if str(s.get("status") or "") == "running"]
    if len(running) != 1:
        return _Settlement("flag", "not_exactly_one_running_step")
    step = running[0]
    node_action = _node_action(client, run, step)
    receipts = [r for r in _run_receipts(client, org_id, run_id)
                if _committed_in_own_generation(r) and _same_action(r.get("invoke_action"), node_action)]
    open_receipts = [r for r in receipts if r.get("status") in ("in_progress", "uncertain")]
    if len(receipts) > 1:
        return _Settlement("flag", "several_committed_writes")
    if not open_receipts:
        settled = [r for r in receipts if _settled_by_reconciliation(r)]
        if len(settled) != 1:
            return _Settlement("flag", "no_committed_write_receipt_for_step")
        receipt = settled[0]
        evidence = safe_normalize_stored_dict(safe_normalize_stored_dict(safe_normalize_stored_dict(receipt, key="result"), key="data"), key="reconciliation")
        return _complete_and_continue(client, run, step, receipt, evidence, now, settings)
    receipt = open_receipts[0]
    if settings is None:
        return _Settlement("flag", "no_settings_to_continue")
    if not (receipt.get("recovery_context_bound_at") and receipt.get("connector_id")
            and isinstance(receipt.get("original_args"), dict)):
        return _Settlement("flag", "no_recovery_context")
    key, action = str(receipt["idempotency_key"]), str(receipt.get("invoke_action") or "")
    if receipt.get("status") == "in_progress":
        lease = _ts(receipt.get("lease_expires_at"))
        if lease is not None and lease > now:
            return _Settlement("skip", "claim_lease_active")
        fence = claim_approved_autonomous_write(
            client, org_id=org_id, run_id=run_id, idempotency_key=key, invoke_action=action,
            logical_action_id_value=receipt.get("logical_action_id"),
        )
        if fence.outcome == "replay":
            return _Settlement("skip", "worker_finalized_write")
        if fence.outcome == "claimed":
            # The row changed between this read and the claim (e.g. it became ``failed``, which the
            # claim reopens): the sweep now holds a fresh claim it must never use. Release it as
            # failed with the returned token and send nothing (Nexus 7682489967, fence guard).
            finalize_write_invoke(client, org_id=org_id, idempotency_key=key,
                                  claim_token=fence.claim_token, status="failed")
            return _Settlement("flag", "fence_reclaimed_released")
        if not (fence.outcome == "blocked" and fence.status == "uncertain"):
            return _Settlement("flag", f"fence_refused:{fence.reason or fence.outcome}")
    recon = _reconcile_from_recovery_context(run, step, receipt, client, settings)
    if recon.state != "applied":
        return _Settlement("flag", f"reconciliation_{recon.state}:{recon.detail}")
    evidence = _sealed_readback_evidence(recon, action)
    if not _valid_settlement_evidence(evidence, action):
        return _Settlement("flag", "sealed_values_not_all_matched")
    verdict = settle_reconciled_run_write(
        client, org_id=org_id, run_id=run_id, invoke_action=action, evidence=evidence, idempotency_key=key,
    )
    if verdict != "settled":
        current = _receipt(client, org_id, run_id, key) or {}
        if not _settled_by_reconciliation(current):
            return _Settlement("flag", f"settlement_{verdict}")
        # A concurrent winner's durable evidence, not this worker's local read,
        # is what may be replayed into the workflow step.
        evidence = safe_normalize_stored_dict(safe_normalize_stored_dict(safe_normalize_stored_dict(current, key="result"), key="data"), key="reconciliation")
        if not _valid_settlement_evidence(evidence, action):
            return _Settlement("flag", "settled_receipt_evidence_incomplete")
    _record_recovered_create(client, org_id, receipt, recon)
    return _complete_and_continue(client, run, step, receipt, evidence, now, settings)


def _record_recovered_create(client: Any, org_id: str, receipt: dict[str, Any], recon: Any) -> None:
    """A settled create: record, once, the record the strict lookup and sealed read-back proved (Core 7686358689)."""
    from app.services.approved_measurement_source import is_create_write
    from app.services.write_invoke_idempotency import record_verified_create

    action = str(receipt.get("invoke_action") or "")
    sealed = {k: v for k, v in safe_normalize_stored_dict(receipt, key="original_args").items()
              if k != RECEIPT_SOURCE_ARG}
    if is_create_write(action, sealed) and recon.resource_id:
        record_verified_create(client, org_id=org_id, idempotency_key=str(receipt.get("idempotency_key") or ""),
                               claim_generation=receipt.get("claim_generation"), record_id=recon.resource_id)


def _continue_run(client: Any, run: dict[str, Any], settings: Any) -> str | None:
    """Continue the run from its next step the way a new run starts: queued, else inline.

    Both go through the queue job's own handler, which executes only the nodes
    without a completed step. Returns ``queued``, ``queued_unconfirmed``, ``inline`` or None.
    """
    import json
    from dataclasses import asdict

    from app.workers.workflow_dispatch import try_enqueue_workflow_run_sync
    from app.workers.workflow_queue import QueueAnswerUnknown, WorkflowRunJob, queue_fails_closed
    from app.workers.workflow_worker import process_workflow_run_job
    from app.workflows.recovery_continuation import recovery_job_key

    org_id, run_id, workflow_id = str(run["org_id"]), str(run["id"]), str(run.get("workflow_id") or "")
    key = recovery_job_key(run_id)
    try:
        if try_enqueue_workflow_run_sync(settings, client, org_id=org_id, workflow_id=workflow_id, run_id=run_id,
                                         idempotency_key=key):
            return "queued"
    except Exception as exc:  # noqa: BLE001
        logger.warning("stale_run_continue_enqueue_failed run_id=%s error=%s", run_id, exc)
        if isinstance(exc, QueueAnswerUnknown) or queue_fails_closed(settings):
            # Redis may have kept the job and only its answer was lost, so it isn't done here too. If it wasn't kept, the run
            # goes idle like any queued one nobody took, and a later sweep closes it.
            return "queued_unconfirmed"
    try:
        job = WorkflowRunJob(run_id=run_id, org_id=org_id, workflow_id=workflow_id, idempotency_key=key)
        # Same handler as the queue worker; a crash here is left for the caller to flag, never failed.
        if process_workflow_run_job(settings, json.dumps(asdict(job)), finalize_crash=False):
            return "inline"
    except Exception as exc:  # noqa: BLE001
        logger.warning("stale_run_continue_inline_failed run_id=%s error=%s", run_id, exc)
    return None


def _complete_and_continue(client: Any, run: dict[str, Any], step: dict[str, Any], receipt: dict[str, Any],
                           evidence: dict[str, Any], now: datetime, settings: Any) -> _Settlement:
    from app.workflows.audit import write_audit_event

    org_id, run_id = str(run["org_id"]), str(run["id"])
    if settings is None:
        return _Settlement("flag", "no_settings_to_continue")
    if not _valid_settlement_evidence(evidence, receipt.get("invoke_action")):
        return _Settlement("flag", "settled_receipt_evidence_incomplete")
    output = {
        "reconciled": True,
        "receipt_settlement": "settled",
        "invoke_action": receipt.get("invoke_action"),
        "resource_id": evidence.get("resource_id"),
        "verification": {**evidence, "method": evidence.get("method") or "reconcile_lookup"},
        "outcome_verified": True,
        "recovered_by": "stale_run_recovery",
        "success": True,
    }
    # Same as the engine's own reconcile path (execution_engine_runtime): keep the request's record ids, from the
    # sealed receipt, so the Play result's source records and outcome recipes re-read the record the write named.
    from app.services.connector_output_refs import _param_record_ids

    sealed = {k: v for k, v in safe_normalize_stored_dict(receipt, key="original_args").items()
              if k not in (RECEIPT_SOURCE_ARG, "connector_id")}
    ids = _param_record_ids(sealed)
    if ids:
        output["params_ids"] = ids
    if evidence.get("resource_id"):
        output["entity_id"] = str(evidence["resource_id"])
    won = (
        client.table("workflow_steps")
        .update({"status": "completed", "output_snapshot": output, "completed_at": now.isoformat(),
                 "error_code": None, "error_message": None})
        .eq("id", step["id"])
        .eq("run_id", run_id)
        .eq("status", "running")
        .execute()
    ).data
    if not won:
        return _Settlement("skip", "step_already_moved")
    queued = _continue_run(client, run, settings)
    write_audit_event(
        client,
        org_id=org_id,
        actor_id="system:stale_run_recovery",
        action="workflow.run.write_reconciled",
        resource_type="workflow_run",
        resource_id=run_id,
        metadata={"step_id": str(step["id"]), "invoke_action": receipt.get("invoke_action"),
                  "settlement": "reconciliation", "continued": queued is not None, "continued_via": queued},
    )
    if queued is not None:
        return _Settlement(CONTINUED, queued)
    # Confirmed and settled, but nothing will continue the run: hand it to a person.
    updated = (
        client.table("workflow_runs")
        .update({"status": "flagged_for_review", "completed_at": now.isoformat(),
                 "error_message": "The interrupted write was confirmed in the connected system and settled, "
                                  "but the run could not be continued. Nothing was re-run."})
        .eq("id", run_id).eq("org_id", org_id).eq("status", "running")
        .execute()
    ).data
    return _Settlement("skip", "settled_continuation_not_queued" if updated else "run_already_moved")


def _candidates(client: Any, cutoff: datetime) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    page = 0
    while True:
        rows = (
            client.table("workflow_runs")
            .select("id,org_id,status,created_at,running_since,triggered_by,workflow_id,environment,parameters")
            .in_("status", ["running", "verifying"])
            .lt("created_at", cutoff.isoformat())
            .order("created_at")
            .range(page * _PAGE, page * _PAGE + _PAGE - 1)
            .execute()
        ).data or []
        out.extend(rows)
        if len(rows) < _PAGE:
            return out
        page += 1


def _apply(client: Any, decision: RecoveryDecision, now: datetime) -> bool:
    from app.workflows.audit import write_audit_event

    if decision.never_started:
        from app.services.interrupted_start_recovery import close_unstarted_run

        outcome = close_unstarted_run(
            client, {"id": decision.run_id, "org_id": decision.org_id, "status": decision.from_status},
            decision.reason, "system:stale_run_recovery", decision.idle_before or now)
        if outcome != "started":  # A step began meanwhile: closed below, and its charge stands.
            return outcome not in {"changed", "already"}
    updated = (
        client.table("workflow_runs")
        .update(
            {
                "status": decision.to_status,
                "completed_at": now.isoformat(),
                "error_message": decision.reason[:1000],
            }
        )
        .eq("id", decision.run_id)
        .eq("org_id", decision.org_id)
        .eq("status", decision.from_status)
        .execute()
    )
    if not (updated.data or []):
        return False  # the worker finished it, or another replica recovered it
    for step_id in decision.interrupted_steps:
        client.table("workflow_steps").update(
            {
                "status": "failed",
                "error_code": INTERRUPTED,
                "error_message": "Interrupted by a worker restart; not re-run",
                "completed_at": now.isoformat(),
                "is_retryable": not decision.write_in_flight,
            }
        ).eq("id", step_id).eq("status", "running").execute()
    try:
        from app.workflows.repository import mirror_legacy_run_to_contract

        mirror_legacy_run_to_contract(client, decision.run_id)
    except Exception as exc:  # noqa: BLE001
        logger.info("stale_run_mirror_skipped run_id=%s error=%s", decision.run_id, exc)
    write_audit_event(
        client,
        org_id=decision.org_id,
        actor_id="system:stale_run_recovery",
        action="workflow.run.recovered",
        resource_type="workflow_run",
        resource_id=decision.run_id,
        metadata=decision.as_dict(),
    )
    return True


def recover_stale_runs(
    client: Any,
    *,
    threshold_minutes: int = 60,
    verifying_threshold_minutes: int = 24 * 60,
    dry_run: bool = True,
    now: datetime | None = None,
    settings: Any = None,
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    if settings is None and not dry_run:
        try:
            from app.config import get_settings

            settings = get_settings()
        except Exception as exc:  # noqa: BLE001  (without settings an interrupted write is flagged)
            logger.info("stale_run_recovery_settings_unavailable error=%s", exc)
    threshold = timedelta(minutes=max(5, threshold_minutes))
    verifying_threshold = timedelta(minutes=max(threshold_minutes, verifying_threshold_minutes))
    decisions: list[tuple[RecoveryDecision, dict[str, Any], list[dict[str, Any]]]] = []
    for run in _candidates(client, now - threshold):
        # A nested workflow journal has its own SQL recovery owner when the
        # optional orphan worker is enabled. Direct provider journals remain
        # with this receipt-aware sweep; never park them via the legacy lease.
        parameters = run.get("parameters")
        journal = parameters.get("_graph_execution") if isinstance(parameters, dict) else None
        if (getattr(settings, "workflow_orphan_recovery_enabled", False) is True
                and isinstance(journal, dict) and journal.get("pause_reason") == "executor_in_flight"
                and journal.get("recovery_owner") == "graph_lease"):
            try:
                if not _run_receipts(client, str(run["org_id"]), str(run["id"])):
                    continue
            except Exception:
                # If ownership cannot be read, do not let this sweep race a lease owner.
                continue
        steps = (
            client.table("workflow_steps")
            .select("id,step_id,step_index,step_type,status,created_at,started_at,completed_at,"
                    "input_snapshot,output_snapshot")
            .eq("run_id", run["id"])
            .execute()
        ).data or []
        decision = decide(run, steps, now=now, threshold=threshold, verifying_threshold=verifying_threshold)
        if decision and decision.from_status == "running" and not decision.write_in_flight \
                and decision.interrupted_steps and _write_hidden_in_flight(client, run, steps, decision):
            decision = _as_write_in_flight(decision)
        if decision:
            decisions.append((decision, run, steps))
    applied = 0
    summary: dict[str, int] = {}
    if not dry_run:
        for decision, run, steps in decisions:
            try:
                if decision.write_in_flight:
                    try:
                        settlement = _settle_committed_write(client, run, steps, now, settings)
                    except Exception as exc:  # noqa: BLE001  (flag as today rather than guess)
                        logger.warning("stale_run_write_settlement_failed run_id=%s error=%s",
                                       decision.run_id, exc)
                        settlement = _Settlement("flag", f"settlement_error:{type(exc).__name__}")
                    if settlement.outcome == CONTINUED:
                        applied += 1
                        summary[CONTINUED] = summary.get(CONTINUED, 0) + 1
                        continue
                    if settlement.outcome == "skip":
                        logger.info("stale_run_write_settlement_skipped run_id=%s detail=%s",
                                    decision.run_id, settlement.detail)
                        continue
                    logger.info("stale_run_write_not_settled run_id=%s detail=%s",
                                decision.run_id, settlement.detail)
                    decision = replace(decision, not_settled=settlement.detail)
                applied += 1 if _apply(client, decision, now) else 0
                summary[decision.to_status] = summary.get(decision.to_status, 0) + 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("stale_run_recovery_failed run_id=%s error=%s", decision.run_id, exc)
    else:
        for decision, _run, _steps in decisions:
            summary[decision.to_status] = summary.get(decision.to_status, 0) + 1
    return {
        "dry_run": dry_run,
        "candidates": len(decisions),
        "applied": applied,
        "by_outcome": summary,
        "runs": [d.as_dict() for d, _run, _steps in decisions],
    }
