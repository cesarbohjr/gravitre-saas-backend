"""S2 G3-5: stale-run recovery settles a write whose dispatch committed, then continues the run.

The worker died after the provider applied the write and before the result was
recorded: the run is ``running``, its write step ``running`` and the receipt
``in_progress`` with dispatch committed. The sweep must fence the receipt,
confirm the sealed values by read-back, settle the receipt, complete the step
and queue the run, never re-dispatching. Anything short of a full sealed-value
confirmation stays ``flagged_for_review``.
"""
from __future__ import annotations

import copy
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from app.services import stale_run_recovery as srr
from app.services.write_invoke_idempotency import WriteClaimResult

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
OLD = (NOW - timedelta(hours=3)).isoformat()
EXPIRED = (NOW - timedelta(hours=2)).isoformat()
BEFORE_COMMIT = (NOW - timedelta(hours=4)).isoformat()
AFTER_COMMIT = (NOW - timedelta(hours=3) + timedelta(seconds=1)).isoformat()
ACTIVE = (NOW + timedelta(minutes=3)).isoformat()
ORG, RUN, KEY = "o1", "r1", "invoke:abc"
ACTION = "hubspot.contacts.update"
SEALED = {"id": "c-9", "lifecyclestage": "customer", "jobtitle": "VP Sales"}


class _Res:
    def __init__(self, data: Any):
        self.data = data


class _Q:
    def __init__(self, db: _DB, table: str):
        self.db, self.table, self.op, self.payload, self.filters, self.in_filters = db, table, "select", None, {}, {}

    def select(self, *_a, **_k):
        return self

    def order(self, *_a, **_k):
        return self

    def range(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    def lt(self, *_a, **_k):
        return self

    def eq(self, k, v):
        self.filters[k] = v
        return self

    def in_(self, k, values):
        self.in_filters[k] = set(values)
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def _match(self, row):
        return all(str(row.get(k)) == str(v) for k, v in self.filters.items()) and all(
            row.get(k) in vs for k, vs in self.in_filters.items()
        )

    def execute(self):
        rows = self.db.tables.setdefault(self.table, [])
        hit = [r for r in rows if self._match(r)]
        if self.op == "update":
            for r in hit:
                r.update(copy.deepcopy(self.payload))
                self.db.writes.append((self.table, dict(self.filters), dict(self.payload)))
        return _Res([dict(r) for r in hit])


class _DB:
    """Supabase-shaped fake. Updates are compare-and-set on their eq filters."""

    def __init__(self, receipt: dict[str, Any], *, node_action: str = ACTION):
        self.writes: list[tuple] = []
        self.rpc_calls: list[tuple[str, dict]] = []
        self.tables: dict[str, list[dict[str, Any]]] = {
            "workflow_runs": [{
                "id": RUN, "org_id": ORG, "status": "running", "created_at": OLD, "triggered_by": "u1",
                "workflow_id": "wf1", "environment": "default", "approval_status": "approved",
                "definition_snapshot": {"graph": {"nodes": [
                    {"id": "read", "type": "invoke_tool", "config": {"action": "hubspot.contacts.get"}},
                    {"id": "write", "type": "invoke_tool", "config": {"action": node_action}},
                    {"id": "notify", "type": "noop", "config": {}},
                ], "edges": []}},
            }],
            "workflow_steps": [
                {"id": "s-read", "run_id": RUN, "step_id": "read", "step_index": 0, "step_type": "invoke_tool",
                 "status": "completed", "started_at": OLD, "completed_at": OLD,
                 "output_snapshot": {"contact": {"id": "c-9"}}},
                # A running row has no input snapshot yet: it is written at completion.
                {"id": "s-write", "run_id": RUN, "step_id": "write", "step_index": 1, "step_type": "invoke_tool",
                 "status": "running", "started_at": OLD},
            ],
            "write_invoke_idempotency": [receipt],
        }

    def table(self, name):
        return _Q(self, name)

    def rpc(self, name, params):
        self.rpc_calls.append((name, dict(params)))
        assert name == "reconcile_write_invoke_idempotency", name
        row = self.receipt(params["p_key"])
        if row and row["status"] == "uncertain":
            row.update(status="completed", result=params["p_result"])
            return SimpleNamespace(execute=lambda: _Res({"outcome": "reconciled", "status": "completed"}))
        return SimpleNamespace(execute=lambda: _Res({"outcome": "not_uncertain"}))

    def receipt(self, key=KEY):
        return next((r for r in self.tables["write_invoke_idempotency"] if r["idempotency_key"] == key), None)

    def step(self, sid="s-write"):
        return next(r for r in self.tables["workflow_steps"] if r["id"] == sid)

    def run(self):
        return self.tables["workflow_runs"][0]


def _receipt(**over):
    row = {
        "idempotency_key": KEY, "org_id": ORG, "authority_run_id": RUN, "invoke_action": ACTION,
        "logical_action_id": None, "status": "in_progress", "claim_generation": 1,
        "dispatch_claim_generation": 1, "dispatch_committed_at": OLD, "lease_expires_at": EXPIRED,
        "claim_token": "tok-1", "connector_id": "conn-hs", "recovery_context_bound_at": OLD,
        "original_args": dict(SEALED), "result": None,
    }
    row.update(over)
    return row


class _Provider:
    """The connected system. ``writes`` counts every provider write for the run."""

    def __init__(self, record: dict[str, Any] | None, *, writes: int = 1):
        self.record, self.writes, self.reads, self.on_read = record, writes, [], None

    def invoke_compiled_read(self, ctx, action, params):
        self.reads.append((action, dict(params), getattr(ctx, "connector_id", None)))
        if not action.endswith((".get", ".retrieve", ".read", ".search", ".find", ".query", ".list")):
            self.writes += 1  # anything else would be a dispatch
        if self.on_read:
            hook, self.on_read = self.on_read, None
            hook()
        if self.record is None:
            return SimpleNamespace(success=False, data={})
        return SimpleNamespace(success=True, action=action, connector_id=ctx.connector_id, data={"id": self.record.get("id"), "properties": dict(self.record)})


def _fence(db: _DB):
    """The existing claim RPC's semantics for a receipt that already exists."""

    def claim(client, *, org_id, run_id, idempotency_key, invoke_action, logical_action_id_value, lease_seconds=300):
        db.rpc_calls.append(("claim_approved_autonomous_write", {"p_key": idempotency_key}))
        row = db.receipt(idempotency_key)
        if row["status"] == "completed":
            return WriteClaimResult(outcome="replay", status="completed")
        if row["status"] == "uncertain":
            return WriteClaimResult(outcome="blocked", status="uncertain", reason="reconciliation_required")
        if row["status"] == "in_progress" and row["lease_expires_at"] and row["lease_expires_at"] > NOW.isoformat():
            return WriteClaimResult(outcome="blocked", status="in_progress", reason="in_progress")
        row.update(status="uncertain", lease_expires_at=None, claim_token=None)
        return WriteClaimResult(outcome="blocked", status="uncertain", reason="reconciliation_required")

    return claim


def _sweep(db: _DB, provider: _Provider, *, queue_ok: bool = True, inline_ok: bool = False,
           inline: list | None = None, fence=None):
    enqueued: list[dict] = []
    audits: list[dict] = []
    inline = [] if inline is None else inline

    def enqueue(settings, client, **kw):
        if not queue_ok:
            return False
        enqueued.append(kw)
        return True

    def run_job(settings, raw, **kw):
        inline.append(raw)
        return inline_ok

    with ExitStack() as stack:
        stack.enter_context(patch("app.services.write_invoke_idempotency.claim_approved_autonomous_write",
                                  fence or _fence(db)))
        stack.enter_context(patch("app.services.sealed_read_execution.invoke_compiled_read",
                                  provider.invoke_compiled_read))
        stack.enter_context(patch("app.services.outcome_reconciliation._registered",
                                  lambda a: a if a.endswith((".get", ".search")) else None))
        stack.enter_context(patch("app.workers.workflow_worker.process_workflow_run_job", run_job))
        stack.enter_context(patch("app.workers.workflow_dispatch.try_enqueue_workflow_run_sync", enqueue))
        stack.enter_context(patch("app.workflows.audit.write_audit_event",
                                  lambda client, **kw: audits.append(kw)))
        stack.enter_context(patch("app.workflows.repository.mirror_legacy_run_to_contract", lambda *a, **k: None))
        out = srr.recover_stale_runs(db, threshold_minutes=60, dry_run=False, now=NOW, settings=object())
    return out, enqueued, audits


def test_committed_and_present_write_settles_and_continues_with_one_provider_write():
    db, provider = _DB(_receipt()), _Provider(dict(SEALED))
    out, enqueued, audits = _sweep(db, provider)

    assert out["by_outcome"] == {"continued": 1}
    receipt = db.receipt()
    assert receipt["status"] == "completed" and receipt["result"]["settlement"] == "reconciliation"
    evidence = receipt["result"]["data"]["reconciliation"]
    assert evidence["source"] == "stale_run_recovery" and evidence["resource_id"] == "c-9"
    # Every sealed field (identifiers aside) is listed with its sealed and observed value.
    assert sorted(evidence["compared"], key=lambda c: c["field"]) == [
        {"field": "jobtitle", "sealed": "VP Sales", "observed": "VP Sales", "match": True},
        {"field": "lifecyclestage", "sealed": "customer", "observed": "customer", "match": True},
    ]
    step = db.step()
    assert step["status"] == "completed" and step["output_snapshot"]["reconciled"] is True
    assert step["output_snapshot"]["verification"]["detail"] == "follow_up_fields_confirmed"
    # The run stays running and is queued once; the completed read step is untouched.
    assert db.run()["status"] == "running"
    assert enqueued == [{"org_id": ORG, "workflow_id": "wf1", "run_id": RUN, "idempotency_key": f"stale_recovery:{RUN}"}]
    assert db.step("s-read")["status"] == "completed"
    assert not any(t == "workflow_steps" and f.get("id") == "s-read" for t, f, _ in db.writes)
    # Read-back used the receipt's bound connector and sealed record id; nothing was dispatched.
    assert provider.writes == 1
    assert provider.reads and all(r[0] == "hubspot.contacts.get" and r[2] == "conn-hs" for r in provider.reads)
    assert [a["action"] for a in audits] == ["workflow.run.write_reconciled"]


def test_committed_but_absent_write_is_flagged_and_nothing_is_sent():
    db, provider = _DB(_receipt()), _Provider({**SEALED, "lifecyclestage": "lead", "jobtitle": "Analyst"})
    out, enqueued, _ = _sweep(db, provider)

    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert db.run()["status"] == "flagged_for_review"
    assert db.step()["status"] == "failed" and db.step()["error_code"] == "interrupted"
    assert db.receipt()["status"] == "uncertain"  # fenced, never settled
    assert not [c for c in db.rpc_calls if c[0] == "reconcile_write_invoke_idempotency"]
    assert enqueued == [] and provider.writes == 1


def test_create_found_by_natural_key_but_absent_on_lookup_is_flagged():
    args = {"email": "a@example.test", "firstname": "Ada"}
    db = _DB(_receipt(invoke_action="hubspot.contacts.create", original_args=args),
             node_action="hubspot.contacts.create")

    class _Empty(_Provider):
        def invoke_compiled_read(self, ctx, action, params):
            super().invoke_compiled_read(ctx, action, params)
            return SimpleNamespace(success=True, data={"results": []})

    provider = _Empty(None)
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1} and enqueued == []
    assert db.receipt()["status"] == "uncertain" and provider.writes == 1


def test_sealed_value_that_differs_on_readback_is_flagged_not_settled():
    db, provider = _DB(_receipt()), _Provider({**SEALED, "jobtitle": "Director"})
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert db.receipt()["status"] == "uncertain" and enqueued == []


def test_sealed_value_the_readback_omits_is_flagged_not_settled():
    record = {k: v for k, v in SEALED.items() if k != "jobtitle"}
    db, provider = _DB(_receipt()), _Provider(record)
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert db.receipt()["status"] == "uncertain" and enqueued == []


def test_create_found_by_natural_key_settles_only_when_sealed_values_match_by_id():
    args = {"email": "a@example.test", "firstname": "Ada"}

    class _Found(_Provider):
        def invoke_compiled_read(self, ctx, action, params):
            super().invoke_compiled_read(ctx, action, params)
            node = {"id": "c-77", "email": "a@example.test", "firstname": self.record["firstname"],
                    "createdAt": self.record.get("createdAt", AFTER_COMMIT)}
            nodes = [node] + [{**node, "id": f"c-{78 + i}"} for i in range(self.record.get("extra", 0))]
            if action.endswith(".search"):
                return SimpleNamespace(success=True, action=action, connector_id=ctx.connector_id, data={"results": nodes})
            return SimpleNamespace(success=True, action=action, connector_id=ctx.connector_id, data={"id": "c-77", "properties": node})

    cases = (
        ({"firstname": "Ada"}, {"continued": 1}),
        ({"firstname": "Grace"}, {"flagged_for_review": 1}),          # a sealed value differs by id
        ({"firstname": "Ada", "extra": 1}, {"flagged_for_review": 1}),  # the natural key names two records
        ({"firstname": "Ada", "createdAt": BEFORE_COMMIT}, {"flagged_for_review": 1}),  # older than the dispatch
        ({"firstname": "Ada", "createdAt": None}, {"flagged_for_review": 1}),           # no creation time
    )
    for record, expected in cases:
        db = _DB(_receipt(invoke_action="hubspot.contacts.create", original_args=args),
                 node_action="hubspot.contacts.create")
        provider = _Found(record)
        out, _enq, _ = _sweep(db, provider)
        assert out["by_outcome"] == expected, record
        assert provider.writes == 1  # recovery never resends


def test_concurrent_sweeps_settle_the_receipt_once_and_queue_the_run_once():
    db, provider = _DB(_receipt()), _Provider(dict(SEALED))
    steps_snapshot = copy.deepcopy(db.tables["workflow_steps"])
    run_snapshot = dict(db.run())
    inner: dict[str, Any] = {}

    def second_sweep_runs_first():
        inner["out"] = srr._settle_committed_write(db, run_snapshot, copy.deepcopy(steps_snapshot), NOW, object())

    provider.on_read = second_sweep_runs_first  # sweep B completes while sweep A is mid read-back
    out, enqueued, audits = _sweep(db, provider)

    assert inner["out"].outcome == "continued"
    assert out["by_outcome"] == {}  # sweep A lost the step compare-and-set and left the run alone
    settles = [c for c in db.rpc_calls if c[0] == "reconcile_write_invoke_idempotency"]
    assert len(settles) == 1
    assert len(enqueued) == 1 and len(audits) == 1
    assert db.receipt()["status"] == "completed" and db.run()["status"] == "running"
    assert provider.writes == 1


def test_late_worker_that_finalized_the_write_wins_over_the_sweep():
    receipt = _receipt(status="completed", result={"success": True, "action": ACTION})
    db, provider = _DB(receipt), _Provider(dict(SEALED))
    out, enqueued, _ = _sweep(db, provider)
    # No committed write is open and none was settled by reconciliation: the old flag applies.
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert db.receipt()["result"] == {"success": True, "action": ACTION}
    assert enqueued == [] and provider.reads == []


def test_late_worker_that_moves_the_step_during_readback_wins():
    db, provider = _DB(_receipt()), _Provider(dict(SEALED))

    def worker_finishes():
        db.step().update(status="completed", output_snapshot={"by": "worker"})

    provider.on_read = worker_finishes
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {}
    assert db.step()["output_snapshot"] == {"by": "worker"}
    assert enqueued == [] and db.run()["status"] == "running"


def test_active_claim_lease_leaves_the_run_alone():
    db, provider = _DB(_receipt(lease_expires_at=ACTIVE)), _Provider(dict(SEALED))
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {}
    assert db.receipt()["status"] == "in_progress" and db.run()["status"] == "running"
    assert provider.reads == [] and enqueued == []


@pytest.mark.parametrize("over", [
    {"recovery_context_bound_at": None},
    {"connector_id": None},
    {"dispatch_committed_at": None},
    {"dispatch_claim_generation": 0},
    {"invoke_action": "hubspot.deals.update"},  # not this step's write
])
def test_without_a_committed_bound_receipt_for_the_step_the_run_is_flagged(over):
    db, provider = _DB(_receipt(**over)), _Provider(dict(SEALED))
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert provider.reads == [] and enqueued == []


def test_without_a_queue_the_run_continues_inline_through_the_queue_job_handler():
    import json

    db, provider = _DB(_receipt()), _Provider(dict(SEALED))
    inline: list = []
    out, enqueued, audits = _sweep(db, provider, queue_ok=False, inline_ok=True, inline=inline)
    assert out["by_outcome"] == {"continued": 1} and enqueued == []
    assert [json.loads(raw)["run_id"] for raw in inline] == [RUN]
    assert audits[0]["metadata"]["continued_via"] == "inline"
    assert provider.writes == 1


def test_settled_but_not_continued_is_flagged_with_the_settlement_kept():
    db, provider = _DB(_receipt()), _Provider(dict(SEALED))
    _sweep(db, provider, queue_ok=False, inline_ok=False)
    assert db.receipt()["status"] == "completed" and db.step()["status"] == "completed"
    assert db.run()["status"] == "flagged_for_review"
    assert "confirmed" in db.run()["error_message"]


def test_crash_after_settlement_is_completed_by_the_next_sweep_without_a_readback():
    original_db, original_provider = _DB(_receipt()), _Provider(dict(SEALED))
    _sweep(original_db, original_provider)
    receipt = dict(original_db.receipt())
    db, provider = _DB(receipt), _Provider(dict(SEALED))
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"continued": 1} and len(enqueued) == 1
    assert db.step()["status"] == "completed" and provider.reads == []



def test_malformed_settlement_evidence_cannot_complete_the_step():
    receipt = _receipt(status="completed", result={
        "success": True, "action": ACTION, "settlement": "reconciliation",
        "data": {"reconciliation": ["invalid"]}})
    db, provider = _DB(receipt), _Provider(dict(SEALED))
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert db.step()["status"] != "completed" and enqueued == []
    assert provider.reads == []


def test_without_settings_an_interrupted_write_is_flagged_as_today():
    db, provider = _DB(_receipt()), _Provider(dict(SEALED))
    with patch("app.config.get_settings", side_effect=RuntimeError("no env")), \
            patch("app.workflows.audit.write_audit_event", lambda client, **kw: None), \
            patch("app.workflows.repository.mirror_legacy_run_to_contract", lambda *a, **k: None):
        out = srr.recover_stale_runs(db, threshold_minutes=60, dry_run=False, now=NOW)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert db.receipt()["status"] == "in_progress" and provider.reads == []


def test_dry_run_reports_the_write_in_flight_without_fencing():
    db = _DB(_receipt())
    with patch("app.services.write_invoke_idempotency.claim_approved_autonomous_write", _fence(db)):
        out = srr.recover_stale_runs(db, threshold_minutes=60, dry_run=True, now=NOW)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert out["runs"][0]["write_in_flight"] is True
    assert db.receipt()["status"] == "in_progress" and db.rpc_calls == []


def test_two_nodes_with_the_same_action_make_the_receipt_ambiguous_and_the_run_flagged():
    db, provider = _DB(_receipt()), _Provider(dict(SEALED))
    db.run()["definition_snapshot"]["graph"]["nodes"].append(
        {"id": "write-again", "type": "invoke_tool", "config": {"action": ACTION}})
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert provider.reads == [] and enqueued == [] and db.receipt()["status"] == "in_progress"


def test_a_committed_receipt_is_never_marked_failed():
    """Nexus 7682104654: a run whose write dispatch committed is reconciled or flagged, never ``failed``.

    The running step row shows no action yet (its input snapshot is written at
    completion), so only the committed receipt reveals the write in flight.
    """
    db = _DB(_receipt(recovery_context_bound_at=None))
    out = srr.recover_stale_runs(db, threshold_minutes=60, dry_run=True, now=NOW)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert out["runs"][0]["write_in_flight"] is True


def test_settlement_evidence_has_the_accepted_shape():
    """Nexus 7682489967: {record_id, read_action, invoke_action, method, fields[{name, sealed, observed, match}],
    matched}, on the sealed record id, listing every compared sealed field."""
    db, provider = _DB(_receipt()), _Provider(dict(SEALED))
    _sweep(db, provider)

    evidence = db.receipt()["result"]["data"]["reconciliation"]
    assert evidence["method"] == "stale_sweep_sealed_readback"
    assert evidence["record_id"] == "c-9" and evidence["invoke_action"] == ACTION
    assert evidence["read_action"] == "hubspot.contacts.get" and evidence["matched"] is True
    assert sorted(evidence["fields"], key=lambda f: f["name"]) == [
        {"name": "jobtitle", "sealed": "VP Sales", "observed": "VP Sales", "match": True},
        {"name": "lifecyclestage", "sealed": "customer", "observed": "customer", "match": True},
    ]
    assert db.step()["output_snapshot"]["verification"]["method"] == "stale_sweep_sealed_readback"


def test_a_fence_that_reclaims_the_receipt_is_released_as_failed_and_nothing_is_sent():
    """The claim RPC reopens a ``failed`` row. If the receipt changed between the sweep's read and its claim and
    the claim comes back ``claimed``, the sweep releases that claim as failed with the returned token, reads
    nothing back, settles nothing, sends nothing, and flags the run (Nexus 7682489967, fence guard)."""
    db, provider = _DB(_receipt()), _Provider(dict(SEALED))
    finalized: list[dict] = []

    def reclaim(client, **kw):
        db.rpc_calls.append(("claim_approved_autonomous_write", {"p_key": kw["idempotency_key"]}))
        db.receipt().update(status="in_progress", claim_token="tok-new", claim_generation=2)
        return WriteClaimResult(outcome="claimed", status="in_progress", claim_token="tok-new", claim_generation=2)

    def finalize(client, **kw):
        finalized.append(kw)
        db.receipt().update(status=kw["status"], claim_token=None)
        return SimpleNamespace(outcome="finalized")

    with patch("app.services.write_invoke_idempotency.finalize_write_invoke", finalize):
        out, enqueued, _ = _sweep(db, provider, fence=reclaim)

    assert finalized == [{"org_id": ORG, "idempotency_key": KEY, "claim_token": "tok-new", "status": "failed"}]
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert db.run()["status"] == "flagged_for_review"
    assert db.receipt()["status"] == "failed"
    assert provider.reads == [] and provider.writes == 1
    assert not [c for c in db.rpc_calls if c[0] == "reconcile_write_invoke_idempotency"]
    assert enqueued == []


def test_a_write_whose_sealed_args_are_only_identifiers_is_flagged_never_settled():
    """Core 7682746615: with no comparable sealed field, ``matched`` is false and the run is flagged."""
    args = {"id": "c-9", "connector_id": "conn-hs", "_gravitre_idempotency_key": "k"}
    db, provider = _DB(_receipt(original_args=args)), _Provider({"id": "c-9"})
    out, enqueued, _ = _sweep(db, provider)

    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert db.receipt()["status"] == "uncertain"  # fenced, never settled
    assert not [c for c in db.rpc_calls if c[0] == "reconcile_write_invoke_idempotency"]
    assert enqueued == [] and provider.writes == 1


def test_a_reclaimed_fence_whose_release_raises_still_flags_and_sends_nothing():
    """Core 7682746615: if releasing the reclaimed claim raises, the run is flagged and nothing is sent; the
    claim then lapses through its lease into ``uncertain`` for a later sweep."""
    db, provider = _DB(_receipt()), _Provider(dict(SEALED))

    def reclaim(client, **kw):
        db.receipt().update(status="in_progress", claim_token="tok-new", claim_generation=2)
        return WriteClaimResult(outcome="claimed", status="in_progress", claim_token="tok-new", claim_generation=2)

    def finalize(client, **kw):
        raise ConnectionError("ledger down")

    with patch("app.services.write_invoke_idempotency.finalize_write_invoke", finalize):
        out, enqueued, _ = _sweep(db, provider, fence=reclaim)

    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert db.run()["status"] == "flagged_for_review"
    assert provider.reads == [] and provider.writes == 1
    assert enqueued == []


def test_a_capability_node_settles_against_the_provider_action_its_receipt_records():
    """S2 DIAGNOSTIC on ea4841955: the Play's write node is ``capability.crm.deal.update`` while the
    receipt records the provider action it resolved to (``hubspot.deals.update``). The sweep must
    tie the receipt to the step through the capability's catalog bindings, then settle as usual."""
    db, provider = _DB(_receipt(), node_action="capability.crm.contact.update"), _Provider(dict(SEALED))
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"continued": 1}
    assert db.receipt()["status"] == "completed" and db.receipt()["result"]["settlement"] == "reconciliation"
    assert db.step()["status"] == "completed" and provider.writes == 1 and len(enqueued) == 1


def test_a_capability_node_does_not_claim_a_receipt_of_another_capability():
    db, provider = _DB(_receipt(), node_action="capability.crm.deal.update"), _Provider(dict(SEALED))
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert provider.reads == [] and enqueued == [] and db.receipt()["status"] == "in_progress"


def test_a_capability_node_and_its_provider_action_node_make_the_receipt_ambiguous():
    db, provider = _DB(_receipt(), node_action="capability.crm.contact.update"), _Provider(dict(SEALED))
    db.run()["definition_snapshot"]["graph"]["nodes"].append(
        {"id": "write-again", "type": "invoke_tool", "config": {"action": ACTION}})
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert provider.reads == [] and enqueued == [] and db.receipt()["status"] == "in_progress"


@pytest.mark.parametrize(("left", "right", "same"), [
    ("capability.crm.deal.update", "hubspot.deals.update", True),
    ("hubspot.deals.update", "capability.crm.deal.update", True),
    ("capability.crm.deal.update", "hubspot.contacts.update", False),
    ("capability.crm.deal.update", "capability.crm.contact.update", False),
    ("capability.email.send", "capability.cs.customer.message", True),
    ("hubspot.deals.update", "hubspot.contacts.update", False),
    ("capability.not.a.capability", "hubspot.deals.update", False),
])
def test_same_action_ties_a_capability_only_to_its_own_bindings(left, right, same):
    from app.services.stale_run_recovery import _same_action
    assert _same_action(left, right) is same


def test_two_capabilities_that_share_a_provider_binding_make_the_receipt_ambiguous():
    """Nexus 7683289088: email.send and cs.customer.message both bind gmail.messages.send, so a
    gmail.messages.send receipt cannot be tied to either node: the run is flagged, nothing settles."""
    receipt = _receipt(invoke_action="gmail.messages.send")
    db, provider = _DB(receipt, node_action="capability.email.send"), _Provider(dict(SEALED))
    db.run()["definition_snapshot"]["graph"]["nodes"].append(
        {"id": "write-again", "type": "invoke_tool", "config": {"action": "capability.cs.customer.message"}})
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert provider.reads == [] and enqueued == [] and db.receipt()["status"] == "in_progress"


def test_two_capabilities_without_a_shared_binding_stay_distinct():
    from app.services.stale_run_recovery import _same_action
    assert _same_action("capability.email.send", "capability.cs.customer.message") is True
    assert _same_action("capability.crm.deal.update", "capability.crm.contact.update") is False


def test_a_settled_write_keeps_the_record_its_play_result_is_measured_by():
    """S2 DIAGNOSTIC on 85e115fae: the recovered step output lost the record id, so the run's ACTIONED Play result
    had no source records and was never measured. Like the engine's own reconcile path, the settled output keeps the
    sealed request's record ids (never the bound source or the connector) and the readback-confirmed entity id."""
    from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG
    from app.services.connector_output_refs import extract_step_output_ref
    from app.services.play_outcome_measurement import source_record_candidates

    sealed = {**SEALED, "contact_id": "c-9", "connector_id": "conn-hs", RECEIPT_SOURCE_ARG: {"record_id": "c-9", "connector_id": "conn-hs", "environment": "default", "account": "account-1"}}
    db, provider = _DB(_receipt(original_args=sealed)), _Provider(dict(SEALED))
    out, _enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"continued": 1}
    snap = db.step()["output_snapshot"]
    assert snap["success"] is True and snap["entity_id"] == "c-9"
    assert snap["params_ids"] == {"id": "c-9", "contact_id": "c-9"}
    ref = extract_step_output_ref(db.step())
    candidates = source_record_candidates(ACTION, output=ref, params=ref["params_ids"])
    assert candidates and {c["record_id"] for c in candidates} == {"c-9"}


def test_incomplete_settled_receipt_cannot_continue():
    receipt = _receipt(status="completed", result={
        "success": True, "action": ACTION, "settlement": "reconciliation",
        "data": {"reconciliation": {"detail": "follow_up_fields_confirmed"}}})
    db, provider = _DB(receipt), _Provider(dict(SEALED))
    out, enqueued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert not enqueued and provider.reads == []
    assert db.step()["status"] != "completed"


@pytest.mark.parametrize("source", [
    {"connector_id": "wrong", "environment": "default", "account": "a", "record_id": "c-9"},
    {"connector_id": "conn-hs", "environment": "staging", "account": "a", "record_id": "c-9"},
])
def test_mismatched_approved_source_never_reads_or_continues(source):
    from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG
    db = _DB(_receipt(original_args={**SEALED, RECEIPT_SOURCE_ARG: source}))
    provider = _Provider(dict(SEALED))
    out, queued, _ = _sweep(db, provider)
    assert out["by_outcome"] == {"flagged_for_review": 1}
    assert not queued and not provider.reads
    assert db.receipt()["status"] == "uncertain"
