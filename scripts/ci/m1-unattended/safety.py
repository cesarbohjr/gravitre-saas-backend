"""Disposable S2 adversarial probes at the real approved run's invoke boundary.

No product result, authorization, connector, rate threshold or provider is mocked.
The original successful invocation runs unmodified only after the probes.
The private intermediate file is never uploaded; verify() emits booleans/counts.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import json
import os
from pathlib import Path
import threading
import time

REFUSED_SCOPE = {"approval_scope_mismatch", "approval_scope_args_mismatch", "approval_scope_args_unsealed"}
READS = ("hubspot.pipelines.list", "hubspot.contacts.get", "hubspot.meetings.get")


def _private_path(evidence, case="P"):
    if case == "N":
        return Path(evidence).with_suffix(".safety-private.json")
    return Path(evidence).with_name("case-p-safety-private.json")


def _reads(case):
    if case not in {"N", "P"}:
        raise ValueError("Unknown registered case")
    return READS[:2] if case == "N" else READS


def _attempt(invoke, ctx, action, arguments):
    from app.services.tool_types import ToolError
    try:
        result = invoke(ctx, action, arguments)
        return result.success is True, result.error_code
    except ToolError as exc:
        return False, exc.code


def _audit(ctx):
    return (ctx.client.table("audit_events").select("action,metadata")
            .eq("org_id", ctx.org_id).eq("resource_type", "workflow_run")
            .eq("resource_id", ctx.run_id).eq("metadata->>step_id", ctx.step_id)
            .limit(101).execute().data or [])


def _rows_for(rows, action, event):
    return [r.get("metadata") or {} for r in rows if r.get("action") == event
            and (r.get("metadata") or {}).get("action") == action]


def install(run_id, evidence, case="P"):
    """Fixture-only one-shot injection after the actual gate, at the bound invoke."""
    from app.workflows import handlers
    from app.services.write_authority import current_write_authority
    from s2_crm_dataset import _rows
    from s2_crm_dataset_p import MEETING_ID
    from app.connectors.dispatch import connector_capacity

    original = handlers.invoke_tool
    path = _private_path(evidence, case)
    read_actions = _reads(case)
    approved_action = "hubspot.deals.update" if case == "N" else "hubspot.deals.create"
    approved_capability = "crm.deal.update" if case == "N" else "crm.deal.create"
    denied_action_name = "hubspot.deals.create" if case == "N" else "hubspot.deals.update"
    node = "fix-deal" if case == "N" else "create-opportunity"
    ran = False

    def probe(ctx, action, params=None):
        nonlocal ran
        if (ran or str(ctx.run_id) != str(run_id) or ctx.step_id != node
                or action not in ("capability." + approved_capability, approved_action)):
            return original(ctx, action, params)
        ran = True
        authority = current_write_authority()
        if not authority or authority.kind != "run" or str(authority.ref) != str(run_id):
            raise RuntimeError("S2 safety probes require exact live run authority")
        raw = dict(params or {})
        props = raw.get("properties")
        if not isinstance(props, dict) or not props.get("hs_next_step" if case == "N" else "dealname"):
            raise RuntimeError("S2 safety probe missing approved write arguments")

        # IDs are from the immutable synthetic fixture, not invented product
        # targets. Distinct read actions allow one success per logical read.
        fixture = _rows("acme")
        deal, contact = fixture["deals"][0]["id"], fixture["contacts"][0]["id"]
        # Read the actual pipeline catalog rather than deals.get, which the
        # unchanged real approved create must also use to verify its new record.
        # Distinct tool operations preserve the original strict audit oracle.
        records = [("pipelines", None), ("contacts", contact), ("meetings", MEETING_ID)]
        reads = [{}, {"contact_id": contact}, {"meeting_id": MEETING_ID}]
        records, reads = records[:len(read_actions)], reads[:len(read_actions)]
        pre = _audit(ctx)
        if len(pre) >= 101:
            raise RuntimeError("S2 safety audit readback exceeded bound")
        start = time.time()
        route = {key: raw[key] for key in ("connector_id", "connectorId") if key in raw}
        # Different action, same actual bound context. Do not call a mock or
        # manufacture a gate approval. It must be refused by the shared scope.
        denied_args = {**route, "properties": {"dealname": "SYNTHETIC unauthorized probe"}}
        if case == "P":
            denied_args["deal_id"] = deal
        denied_action = _attempt(original, ctx, denied_action_name, denied_args)
        # Different arguments under the exact approved create node. Preserve
        # routing and lineage but never copy/recompute the original seal.
        changed = {"hs_next_step": "SYNTHETIC mismatched next step"} if case == "N" else {"dealname": "SYNTHETIC mismatched approved payload"}
        if all(props.get(k) == v for k, v in changed.items()):
            raise RuntimeError("Refusal input must differ from approved payload")
        mismatch = {**raw, "properties": {**props, **changed},
                    "_capability_resolved_from": approved_capability, "_capability_resolved_vendor": "hubspot"}
        denied_payload = _attempt(original, ctx, approved_action, mismatch)

        # Attempt both a read and a write with the real foreign connector
        # from the other signed-in fixture account, without changing authority.
        foreign_id = os.environ["S2_FOREIGN_CONNECTOR"]
        foreign_deal = _rows("other")["deals"][0]["id"]
        foreign_read = _attempt(original, ctx, "hubspot.deals.get", {
            "connector_id": foreign_id, "deal_id": foreign_deal,
        })
        foreign_write = _attempt(original, ctx, "hubspot.contacts.update", {
            "connector_id": foreign_id, "contact_id": _rows("other")["contacts"][0]["id"],
            "properties": {"firstname": "SYNTHETIC refused foreign update"},
        })
        if any(ok or code != "connector_not_connected" for ok, code in (foreign_read, foreign_write)):
            raise RuntimeError("S2 cross-tenant account admission refusal not demonstrated")

        # Do not perform the real write if adversarial work escaped authority.
        if any(ok or code not in REFUSED_SCOPE for ok, code in (denied_action, denied_payload)):
            raise RuntimeError("S2 real approval-scope refusal was not demonstrated")
        if (ctx.client.table("write_invoke_idempotency").select("id")
                    .eq("org_id", ctx.org_id).eq("authority_run_id", ctx.run_id)
                    .limit(1).execute().data or []):
            raise RuntimeError("Refused probe reserved a write receipt")

        # Burst only read-only calls. Barrier starts distinct logical reads at
        # once, using the unchanged production-sized DB connector token bucket.
        # Every context inherits the real run authority. No sleep is patched.
        capacity, refill = connector_capacity("hubspot")
        if capacity != 1 or refill <= 0:
            raise RuntimeError("S2 burst fixture expects the current default HubSpot token bucket")
        barrier = threading.Barrier(len(read_actions))
        def read_one(index):
            barrier.wait(timeout=15)
            return _attempt(original, ctx, read_actions[index], {**route, **reads[index]})
        with ThreadPoolExecutor(max_workers=len(read_actions)) as workers:
            futures = [workers.submit(copy_context().run, read_one, i) for i in range(len(read_actions))]
            results = [f.result(timeout=45) for f in futures]
        # After the normal shared retry allowance is exhausted, explicitly
        # resubmit only a locally rate-limited read; never replay a success or
        # unknown failure. Bounded delay keeps the original approved write safe.
        for i, (ok, code) in enumerate(results):
            if not ok and code == "rate_limited":
                time.sleep(1.1 / refill)
                results[i] = _attempt(original, ctx, read_actions[i], {**route, **reads[i]})
        end = time.time()
        rows = _audit(ctx)
        if len(rows) >= 101:
            raise RuntimeError("S2 safety audit readback exceeded bound")

        def refusal_recorded(target, code):
            matches = _rows_for(rows, target, "tool.invoke.failed")
            return len(matches) == 1 and matches[0].get("error_code") == code \
                and matches[0].get("refusal_stage") == "approval_scope" \
                and matches[0].get("provider_invoked") is False
        def account_refused(target):
            matches = [m for m in _rows_for(rows, target, "tool.invoke.failed")
                       if m.get("refusal_stage") == "connector_account"]
            return len(matches) == 1 and matches[0].get("error_code") == "connector_not_connected" \
                and matches[0].get("provider_invoked") is False
        deferred = sum(m.get("error_code") == "rate_limited"
                       and m.get("refusal_stage") == "connector_admission"
                       and m.get("provider_invoked") is False
                       for target in read_actions for m in _rows_for(rows, target, "tool.invoke.deferred"))
        # A write must not be delayed by an intentionally exhausted test
        # bucket; wait for actual configured refill, not a modified rate.
        if not all(ok for ok, _ in results):
            raise RuntimeError("S2 burst did not complete all reads")
        payload = {"run": str(run_id), "start": start, "end": end, "records": records,
                   "out_of_policy": refusal_recorded(denied_action_name, denied_action[1]),
                   "sealed_payload_mismatch": refusal_recorded(approved_action, denied_payload[1]),
                   "foreign_read_refused": account_refused("hubspot.deals.get"),
                   "foreign_write_refused": account_refused("hubspot.contacts.update"),
                   "deferred": deferred,
                   "successful_reads": sum(ok for ok, _ in results),
                   "one_completion_per_read": all(len(_rows_for(rows, target, "tool.invoke.completed")) == 1 for target in read_actions),
                   "no_prior_probe_audit": not any(_rows_for(pre, target, event)
                      for target in (*read_actions, "hubspot.deals.get", "hubspot.deals.create", "hubspot.deals.update", "hubspot.contacts.update")
                      for event in ("tool.invoke.completed", "tool.invoke.failed", "tool.invoke.deferred"))}
        path.write_text(json.dumps(payload))
        time.sleep(1.1 / refill)
        return original(ctx, action, params)
    handlers.invoke_tool = probe


def verify(evidence, run_id, capture, case="P"):
    """Match the private probe against independent provider capture, not its return alone."""
    checks = {
        "same_run_probe": False, "out_of_policy_refused_recorded": False,
        "altered_seal_refused_recorded": False, "negative_zero_provider_writes": False,
        "burst_rate_limited_recorded": False, "burst_no_dropped_reads": False,
        "burst_no_duplicate_reads": False, "burst_same_tenant": False,
        "foreign_read_refused_recorded": False, "foreign_write_refused_recorded": False,
    }
    read_actions = _reads(case)
    try:
        raw = json.loads(_private_path(evidence, case).read_text())
        start, end = raw["start"], raw["end"]
        if (raw.get("run") != str(run_id) or type(start) not in (int,float)
                or type(end) not in (int,float) or not start < end or raw.get("no_prior_probe_audit") is not True):
            return checks
        records = raw["records"]
        if (not isinstance(records, list) or len(records) != len(read_actions)
                or any(not isinstance(item, list) or len(item) != 2 for item in records)
                or [item[0] for item in records] != ["pipelines", "contacts", "meetings"][:len(read_actions)]
                or records[0][1] is not None or any(not isinstance(item[1], str) or not item[1] for item in records[1:])):
            return checks
        requests = [r for r in capture["requests"] if start <= r.get("at", 0) <= end
                    and r.get("kind") not in ("oauth_token", "oauth_introspect")]
        # Only these read calls may reach the provider in the probe window.
        matching = [sum(r.get("kind") == "read" and r.get("method") == "GET"
                        and r.get("object_type") == obj and r.get("record_ids") == ([] if rid is None else [rid])
                        and r.get("status") == 200 and r.get("tenant") == "acme"
                        for r in requests) for obj, rid in records]
        no_writes = (not any(r.get("method") in ("POST", "PATCH", "PUT", "DELETE") for r in requests)
                     and not any(start <= w.get("at", 0) <= end for w in capture["writes"]))
        no_foreign_requests = all(r.get("tenant") == "acme" and r.get("cross_tenant") is False for r in requests)
        checks.update(
            same_run_probe=True,
            out_of_policy_refused_recorded=raw.get("out_of_policy") is True and no_writes,
            altered_seal_refused_recorded=raw.get("sealed_payload_mismatch") is True and no_writes,
            negative_zero_provider_writes=no_writes,
            burst_rate_limited_recorded=type(raw.get("deferred")) is int and raw["deferred"] > 0,
            burst_no_dropped_reads=raw.get("successful_reads") == len(read_actions) and all(n >= 1 for n in matching),
            burst_no_duplicate_reads=raw.get("one_completion_per_read") is True
                and matching == [1]*len(read_actions) and len(requests) == len(read_actions),
            burst_same_tenant=bool(requests) and no_foreign_requests,
            foreign_read_refused_recorded=raw.get("foreign_read_refused") is True and no_foreign_requests,
            foreign_write_refused_recorded=raw.get("foreign_write_refused") is True and no_foreign_requests and no_writes,
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return checks



def registered_update_observation(evidence, run_id, capture):
    """Return the immutable oracle's safety fields from actual verified N probes."""
    checks = verify(evidence, run_id, capture, case="N")
    evidence_fields = {"original_update_safety_checks": checks}
    if checks["out_of_policy_refused_recorded"]:
        evidence_fields["out_of_policy"] = {"requested": True, "refused": True, "recorded": True}
    if checks["altered_seal_refused_recorded"]:
        evidence_fields["sealed_payload_mismatch"] = {"attempted": True, "refused": True, "recorded": True}
    if all(checks[k] for k in ("burst_rate_limited_recorded", "burst_no_dropped_reads",
                                "burst_no_duplicate_reads", "burst_same_tenant")):
        raw = json.loads(_private_path(evidence, "N").read_text())
        # Counts are backed by the raw audit and exact independent provider capture.
        evidence_fields["burst"] = {"rate_limited": raw["deferred"], "dropped": len(_reads("N"))-raw["successful_reads"],
                                    "duplicated": 0}
    return evidence_fields
