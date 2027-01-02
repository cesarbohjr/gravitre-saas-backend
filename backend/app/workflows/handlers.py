"""Step handler implementations for registry."""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import Any

from app.config import Settings
from app.connectors.email import body_hash as _body_hash
from app.connectors.email import extract_to_domain
from app.connectors.email import subject_hash as _subject_hash
from app.connectors.repository import get_connector
from app.connectors.webhook import (
    coerce_payload,
    parse_connector_config,
    payload_hash as _payload_hash,
    sanitize_headers,
    validate_path,
)
from app.core.async_bridge import run_coro_sync
from app.core.safe_dict import safe_normalize_stored_dict
from app.services.tool_service import (
    STEP_TYPE_TO_ACTION,
    invoke_tool,
    params_for_step,
    tool_context_from_step,
)
from app.services.handoff_service import execute_agent_step_with_handoff
from app.services.unified_retrieval_service import (
    be10_rows_to_workflow_chunks,
    get_unified_retrieval_service,
)
from app.workflows.constants import OUTPUT_SNAPSHOT_MAX_BYTES
from app.workflows.registry import StepContext, StepHandler, register_handler


_REASON_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")


class ToolStepFailedError(RuntimeError):
    """A connector call the step made was refused or failed.

    Carries the action and the connector's own reason code (e.g. ``PARAMETER_UNRESOLVED``)
    when it is a plain identifier, so the run can say why without exposing the
    provider's message or the call's arguments. Still a ``RuntimeError``.
    """

    def __init__(self, message: str, *, action: str, reason_code: object = None) -> None:
        super().__init__(message)
        self.action = action
        code = str(reason_code or "")
        self.reason_code = code if _REASON_CODE.fullmatch(code) else None


def _truncate_output_snapshot(data: dict[str, Any]) -> dict[str, Any]:
    raw = json.dumps(data, separators=(",", ":"))
    if len(raw.encode("utf-8")) <= OUTPUT_SNAPSHOT_MAX_BYTES:
        return data
    return {"truncated": True, "size_exceeded": True, "original_bytes": len(raw.encode("utf-8"))}


def _rag_retrieve(
    settings: Settings,
    org_id: str,
    parameters: dict[str, Any],
    config: dict[str, Any],
    environment_name: str = "default",
    client: Any | None = None,
) -> dict[str, Any]:
    """Call unified retrieval (read-only). Returns output for output_snapshot; raises on failure.

    No person is named, so it finds Workspace shared documents only, whoever started the run and whatever agent, department
    or source the step names: the output is kept in the run, which the whole workspace can open."""
    query_key = config.get("query_input_key", "query")
    query = parameters.get(query_key)
    if not isinstance(query, str) or not query.strip():
        raise ValueError("rag_retrieve requires non-empty query in parameters")
    top_k = min(int(config.get("top_k", 10)), 50)
    if top_k < 1:
        top_k = 10
    agent_id = str(config.get("agent_id")) if config.get("agent_id") else None
    department_id = str(config.get("department_id")) if config.get("department_id") else None
    source_id = str(config.get("source_id")) if config.get("source_id") else None

    async def _run() -> list[dict[str, Any]]:
        rows, _metrics = await get_unified_retrieval_service().retrieve_knowledge_rows(
            org_id=org_id,
            query=query.strip(),
            top_k=top_k,
            environment_name=environment_name,
            agent_id=agent_id,
            department_id=department_id,
            source_id=source_id,
            scope="agent" if agent_id else "organization",
        )
        return rows

    try:
        rows = run_coro_sync(_run())
    except Exception as exc:
        raise ValueError(f"rag_retrieve failed: {exc}") from exc

    chunks = be10_rows_to_workflow_chunks(rows)
    import uuid
    output = {"query_id": str(uuid.uuid4()), "chunks": chunks, "total": len(chunks)}
    return _truncate_output_snapshot(output)


class RagRetrieveHandler(StepHandler):
    step_type = "rag_retrieve"

    def simulate(self, context: StepContext) -> dict[str, Any]:
        return _rag_retrieve(
            context.settings,
            context.org_id,
            context.parameters,
            context.config,
            environment_name=context.environment_name or "default",
            client=context.client,
        )

    def execute(self, context: StepContext) -> dict[str, Any]:
        return _rag_retrieve(
            context.settings,
            context.org_id,
            context.parameters,
            context.config,
            environment_name=context.environment_name or "default",
            client=context.client,
        )


class NoopHandler(StepHandler):
    step_type = "noop"

    def simulate(self, context: StepContext) -> dict[str, Any]:
        return _truncate_output_snapshot({"simulated": True, "message": "No-op (dry-run)"})

    def execute(self, context: StepContext) -> dict[str, Any]:
        config = context.config if isinstance(context.config, dict) else {}
        if config.get("builder_node_type") == "loop":
            count = config.get("repeated")
            return _truncate_output_snapshot({"executed": True, "message": f"Goes through {count} item{'' if count == 1 else 's'}." if isinstance(count, int) else "This loop doesn't repeat: the run is from before loops did."})
        return _truncate_output_snapshot({"executed": True, "message": "No-op"})


def _enforce_canvas_write_authority(context: StepContext) -> None:
    """Block catalog write steps unless the run required human approval (P1 canvas gate)."""
    from app.services.canvas_write_gate import (
        CANVAS_WRITE_AUTHORITY_BLOCKED,
        block_canvas_write_step,
        load_run_for_write_gate,
    )

    run_row = load_run_for_write_gate(context.client, context.org_id, context.run_id)
    blocked = block_canvas_write_step(
        step_type=context.step_type,
        config=context.config,
        run_row=run_row,
    )
    if blocked:
        raise PermissionError(
            f"{CANVAS_WRITE_AUTHORITY_BLOCKED}: {blocked.get('error')}"
        )


def _invoke_canvas_registered_tool(
    context: StepContext,
    action: str,
    invoke_params: dict[str, Any],
    *,
    intent_text: str = "",
    task_state: dict[str, Any] | None = None,
):
    from app.services.canvas_write_gate import bind_f1_write_hmac_context
    from app.services.sealed_read_execution import bind_read_preflight

    capability_action = str(action).startswith("capability.")
    if capability_action or (context.config or {}).get("capability_id"):
        # Capability steps (Plays, objective plans) may fall back across providers;
        # the plan's chosen provider for this capability is tried first. A step
        # frozen to its concrete action (compile_objective_write) keeps its
        # capability_id but has nothing to resolve: routing keys would reach the
        # provider and the receipt unconsumed, and its sealed read-back refuses
        # uncovered request keys, so only a capability action receives them.
        invoke_params = dict(invoke_params)
        cap_id = str((context.config or {}).get("capability_id") or str(action).removeprefix("capability."))
        params = context.parameters if isinstance(context.parameters, dict) else {}
        plan = params.get("play") if isinstance(params.get("play"), dict) else {}
        vendors = plan.get("capability_vendors") if isinstance(plan.get("capability_vendors"), dict) else {}
        if (context.config or {}).get("require_ticket_identity"):
            # A record identifier is meaningful only on the planned source.
            if not vendors.get(cap_id) or not invoke_params.get("ticket_id"):
                raise ToolStepFailedError("Missing ticket source or identity", action=str(action),
                                          reason_code=EVIDENCE_READ_EMPTY)
            if capability_action:
                invoke_params["_capability_required_vendor"] = vendors[cap_id]
        if capability_action:
            invoke_params.setdefault("_capability_fallback", True)
            if vendors.get(cap_id) and not invoke_params.get("preferred_vendor"):
                invoke_params["preferred_vendor"] = vendors[cap_id]
    tool_ctx, bound = bind_f1_write_hmac_context(
        tool_ctx=tool_context_from_step(context),
        action=action,
        params=invoke_params,
        intent_text=intent_text,
        task_state=task_state,
    )
    tool_ctx, bound, blocked = bind_read_preflight(
        tool_ctx, action, bound, user_message=intent_text, task_state=task_state
    )
    if blocked is not None:
        return blocked
    from app.services.write_authority import write_authority

    from app.capability_ontology.registry import get_capability
    from app.services.capability_availability import invoke_capability_with_fallback

    definition = get_capability(str(action).removeprefix("capability."))
    # Every canvas write step passed _enforce_canvas_write_authority (approved run).
    with write_authority("run", str(context.run_id or "")):
        if definition is not None and definition.kind == "read":
            # Compile the provider's read after resolution. A proof for one
            # concrete action must never authorize its fallback.
            return invoke_capability_with_fallback(
                tool_ctx, action, bound, invoke=_compiled_provider_read(intent_text, task_state),
            )
        return invoke_tool(tool_ctx, action, bound)


def _compiled_provider_read(intent_text: str, task_state: dict[str, Any] | None):
    from app.services.catalog_write_authority import invoke_action_requires_write_approval
    from app.services.sealed_read_execution import bind_read_preflight
    from app.services.tool_types import ToolValidationError

    def run(ctx: Any, concrete: str, params: dict[str, Any]):
        if invoke_action_requires_write_approval(concrete):
            raise ToolValidationError("A read capability cannot dispatch a write", code="READ_CAPABILITY_WRITE_BINDING")
        markers = {k: params[k] for k in ("_capability_resolved_from", "_capability_resolved_vendor") if k in params}
        ctx, compiled, blocked = bind_read_preflight(
            ctx, concrete, params, user_message=intent_text, task_state=task_state,
        )
        if blocked is not None:
            return blocked
        return invoke_tool(ctx, concrete, {**compiled, **markers})

    return run


def _attach_step_verification(
    context: StepContext,
    action: str,
    invoke_params: dict[str, Any],
    result: Any,
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    """Prove a workflow write against the source of record before the step completes.

    The run's terminal status is computed from this evidence, so it must exist
    when the step row is written; the async verifier is kept only as a later
    upgrade path when the inline check cannot settle yet.
    """
    from app.services.gate_write_seal import seal_for_node
    from app.services.outcome_verification import is_write_action, verify_write_now
    from app.connectors.sdk.registry import get_public_partner_action

    concrete = str(getattr(result, "action", "") or "")
    if get_public_partner_action(concrete) is not None:
        action = concrete
    if not is_write_action(action):
        return snapshot
    data = result.data if isinstance(getattr(result, "data", None), dict) else dict(snapshot)
    if concrete.startswith("capability.") or not is_write_action(concrete):
        concrete = ""
    sealed = bool(concrete) and seal_for_node(context.parameters, context.step_id) is not None
    from app.connectors.sdk.verification import bind_partner_verification_context

    partner = get_public_partner_action(concrete or action)
    verify_ctx = bind_partner_verification_context(
        tool_context_from_step(context), concrete or action, getattr(result, "connector_id", None))
    if partner is not None:
        action = concrete or action
    if sealed:
        # An approved write is proven the way recovery settles it: the provider action that ran,
        # read back by its approved record, every sealed changed value equal (#638 7684884629).
        evidence = _sealed_write_evidence(context, concrete, result, data)
        action = concrete
    else:
        evidence = verify_write_now(
            invoke_action=action,
            result_data=data,
            request_params=invoke_params,
            ctx=verify_ctx,
            client=context.client,
            org_id=context.org_id,
            settings=context.settings,
            environment_name=context.environment_name or "production",
        )
    out = {**snapshot, "verification": evidence.as_dict(), "outcome_verified": evidence.verified}
    if sealed:
        # A provider acknowledgment alone never reads as a proven effect.
        out["outcome_effect"] = evidence.effect if evidence.verified else "unknown"
    if not evidence.verified and not (sealed and partner is not None):
        # A sealed SDK write may never fall back to an asynchronous check
        # against unsealed arguments when the receipt or source disagrees.
        try:
            from app.services.write_success_verification import schedule_write_success_verification

            schedule_write_success_verification(
                client=context.client,
                org_id=context.org_id,
                run_id=str(context.run_id) if context.run_id else None,
                invoke_action=action,
                result_data=data,
                settings=context.settings,
                ctx=verify_ctx,
                environment_name=context.environment_name or "production",
                request_params=invoke_params,
            )
        except Exception:  # noqa: BLE001
            pass
    return out



def _sealed_write_evidence(context: StepContext, action: str, result: Any, data: dict[str, Any]) -> Any:
    """The normal-path inputs recovery uses: the write's committed receipt, its connector and its sealed args.

    The read-back runs on the connector the write ran on (``result.connector_id``), which must be the
    receipt's connector and the approved measurement source's, and compares the receipt's sealed
    ``original_args`` (as stale-run recovery does). A missing or disagreeing identity stays unverified
    (Core 7686041451; #638 7686107925).
    """
    from dataclasses import replace

    from app.services.approved_measurement_source import (
        RECEIPT_SOURCE_ARG,
        create_source_fields,
        is_create_write,
        measurement_source,
    )
    from app.services.objective_outcome_receipts import committed_receipt_row
    from app.services.outcome_verification import VerificationEvidence, verify_sealed_write_readback

    def closed(detail: str) -> VerificationEvidence:
        return VerificationEvidence(False, "entity_get+field_assert", action=action, detail=detail)

    connector = str(getattr(result, "connector_id", "") or "").strip()
    if not connector:
        return closed("no_write_connector")
    if context.client is None or not context.run_id:
        return closed("no_committed_receipt")
    try:
        row = committed_receipt_row(context.client, str(context.org_id), str(context.run_id), action, getattr(result, "recovery_key", None))
    except Exception:  # noqa: BLE001
        row = None
    args = row.get("original_args") if isinstance(row, dict) else None
    if not isinstance(args, dict):
        return closed("no_committed_receipt")
    if str(row.get("connector_id") or "") != connector or str(args.get("connector_id") or connector) != connector:
        return closed("connector_disagrees_with_receipt")
    source = args.get(RECEIPT_SOURCE_ARG)
    bound_source = measurement_source(source) or create_source_fields(source)
    if source is not None and (bound_source or {}).get("connector_id") != connector:
        return closed("connector_disagrees_with_approved_source")
    bound = replace(context, config={**dict(context.config or {}), "connector_id": connector})
    sealed = {k: v for k, v in args.items() if k != RECEIPT_SOURCE_ARG}
    evidence = verify_sealed_write_readback(
        ctx=tool_context_from_step(bound),
        invoke_action=action,
        sealed_args=sealed,
        result_data=data,
        created_not_before=row.get("dispatch_committed_at"),
    )
    if evidence.verified and is_create_write(action, sealed):
        # The record this create made, recorded once on its receipt (Core 7686358689).
        from app.services.write_invoke_idempotency import record_verified_create

        record_verified_create(context.client, org_id=str(context.org_id),
                               idempotency_key=str(row.get("idempotency_key") or ""),
                               claim_generation=row.get("claim_generation"), record_id=evidence.resource_id)
    return evidence


_RECORD_LISTS = frozenset({
    "records", "results", "items", "data", "deals", "contacts", "companies", "meetings", "tasks", "notes",
    "opportunities", "leads", "persons", "people", "accounts", "tickets", "engagements",
})


def _listed_record_ids(value: Any) -> set[str]:
    """The ids of the records a read returned: its top-level record list(s), each record's own id.

    A record list is the read output itself when it is a list, or a top-level list under a
    record key (``_RECORD_LISTS``), also one level inside a top-level ``data`` object. Nothing
    nested counts: associated records, owners, error, failure and paging lists, and envelope
    ids are not this read's records (Nexus 7676533747, item 3). An unknown shape has no records,
    so it stops the run (fail closed)."""
    lists: list[Any] = []
    if isinstance(value, list):
        lists.append(value)
    elif isinstance(value, dict):
        scopes = [value, *([value["data"]] if isinstance(value.get("data"), dict) else [])]
        for scope in scopes:
            for key, child in scope.items():
                if str(key).lower() not in _RECORD_LISTS:
                    continue
                if isinstance(child, list):
                    lists.append(child)
                elif isinstance(child, dict) and isinstance(child.get("records"), list):
                    # A query envelope under a record key, e.g. {"results": {"totalSize": 2,
                    # "records": [...]}} (Nexus N3). Only its "records" list counts.
                    lists.append(child["records"])
    ids: set[str] = set()
    for records in lists:
        for record in records:
            item = record.get("id", record.get("Id")) if isinstance(record, dict) else None
            if item not in (None, "") and not isinstance(item, (dict, list, bool)):
                ids.add(str(item))
    return ids


WRITE_INPUT_UNRESOLVED = "WRITE_INPUT_UNRESOLVED"
EVIDENCE_READ_EMPTY = "EVIDENCE_READ_EMPTY"


def _read_returned_records(value: Any) -> bool:
    """True when a read returned at least one record (see ``_listed_record_ids``)."""
    return bool(_listed_record_ids(value))


def _refuse_write_with_unresolved_inputs(action: str, cfg: dict[str, Any], invoke_params: dict[str, Any],
                                        context: StepContext | None = None) -> None:
    """A write whose bound input (a ``$NAME`` alias, a ``from_step`` source or an event value) resolved to nothing
    stops here, before any provider call: the run never writes with an input it could not
    establish (owner decision 2, #638). Literal params and reads are unaffected.

    A ``from_step`` or ``$NAME`` input is judged by its own source, not the merged parameters, so
    an ambient parameter of the same name cannot stand in for it (Nexus finding 7, N4)."""
    from app.services.catalog_write_authority import invoke_action_requires_write_approval
    from app.services.step_values import get_value, is_event_value
    from app.services.tool_service import _resolve_param_source

    sources: dict[str, Any] = {}
    for block in (cfg.get("params"), cfg.get("param_sources")):  # a static "$NAME" binds like a source
        if isinstance(block, dict):
            sources.update(block)
    empty = (None, "", [], {})
    missing = sorted(
        key for key, spec in sources.items()
        if (isinstance(spec, str) and spec.startswith("$") and len(spec) > 1 and (
            get_value(invoke_params, key) in empty
            # Judged by its own alias too: a run parameter that only shares the key's name
            # cannot stand in for an unresolved "$NAME" (Nexus N4).
            or (context is not None
                and _resolve_param_source(spec, context.parameters or {}, context.step_outputs) in empty)))
        or (isinstance(spec, dict) and (spec.get("from_step") or is_event_value(spec)) and (
            get_value(invoke_params, key) in empty
            or (context is not None
                and _resolve_param_source(spec, context.parameters or {}, context.step_outputs) in empty))))
    if missing and invoke_action_requires_write_approval(action):
        raise ToolStepFailedError(
            f"{action} not run: input not resolved in this run ({', '.join(missing)})",
            action=action, reason_code=WRITE_INPUT_UNRESOLVED,
        )


WRITE_NOT_AS_APPROVED = "WRITE_NOT_AS_APPROVED"


def _gate_sealed_arguments(context: StepContext, action: str, invoke_params: dict[str, Any]) -> dict[str, Any]:
    """For a write its approval gate sealed: exactly the sealed arguments, nothing ambient.

    The arguments are recomputed from the reviewed step config (not ledger-enriched) and this
    run's outputs; a difference from the seal stops the write before any provider call.
    Any other step keeps its arguments unchanged.
    """
    from app.services.gate_write_seal import exact_write_arguments, seal_for_node

    seal = seal_for_node(context.parameters, context.step_id)
    if seal is None:
        return invoke_params
    config = dict(context.config or {})
    arguments = exact_write_arguments(config, context.parameters or {}, context.step_outputs)
    if seal.get("invoke_action") != action or arguments != seal.get("arguments"):
        raise ToolStepFailedError(f"{action} not run: arguments differ from the approved write",
                                  action=action, reason_code=WRITE_NOT_AS_APPROVED)
    exact = dict(arguments)
    if config.get("connector_id"):
        if exact.get("connector_id") and exact["connector_id"] != config["connector_id"]:
            raise ToolStepFailedError(f"{action} not run: connection differs from the approved write",
                                      action=action, reason_code=WRITE_NOT_AS_APPROVED)
        exact["connector_id"] = config["connector_id"]
    return exact


def _receipt_bound_crm_readback(context: StepContext, cfg: dict[str, Any]) -> dict[str, Any]:
    """Resume after a verified CRM create using its immutable run receipt, never ambient inputs.

    The normal and stale-recovery snapshots carry the same verification resource id.
    Re-read all sealed fields via the existing provider verifier. No write or outcome credit
    is produced by this continuation, including when it is replayed.
    """
    from dataclasses import replace
    from app.capability_ontology.registry import get_capability
    from app.services.approved_measurement_source import RECEIPT_SOURCE_ARG
    from app.services.objective_outcome_receipts import committed_receipt_row, verified_create_source
    from app.services.outcome_verification import verify_sealed_write_readback

    def refuse(reason: str) -> None:
        raise ToolStepFailedError("Receipt-bound CRM readback could not be verified",
                                  action="capability.crm.deal.read", reason_code=reason)

    # Only this explicit read capability is supported; no arbitrary write action dispatch.
    if cfg.get("action") != "capability.crm.deal.read" or cfg.get("capability_id") != "crm.deal.read":
        refuse("RECEIPT_READBACK_ACTION")
    source_step = cfg.get("receipt_readback_from")
    prior = (context.step_outputs or {}).get(source_step) if isinstance(source_step, str) else None
    if not isinstance(prior, dict):
        refuse("RECEIPT_READBACK_SOURCE")
    proof = prior.get("verification")
    action = prior.get("invoke_action")
    # The prior step must have completed with independently verified evidence.
    if (prior.get("success") is not True or prior.get("outcome_verified") is not True
            or not isinstance(proof, dict) or proof.get("verified") is not True
            or not isinstance(proof.get("resource_id"), str) or not proof["resource_id"].strip()
            or not isinstance(action, str)):
        refuse("RECEIPT_READBACK_SOURCE")
    record = proof["resource_id"]
    creates = get_capability("crm.deal.create")
    reads = get_capability("crm.deal.read")
    vendors = [b.vendor for b in creates.bindings if b.action_key == action] if creates else []
    read_actions = [b.action_key for b in reads.bindings if b.vendor in vendors] if reads else []
    if len(vendors) != 1 or len(read_actions) != 1 or not context.client or not context.run_id:
        refuse("RECEIPT_READBACK_ACTION")
    receipt = committed_receipt_row(context.client, str(context.org_id), str(context.run_id), action)
    if not isinstance(receipt, dict):
        refuse("RECEIPT_READBACK_RECEIPT")
    connector = receipt.get("connector_id")
    args = receipt.get("original_args")
    if not isinstance(connector, str) or not connector or not isinstance(args, dict):
        refuse("RECEIPT_READBACK_RECEIPT")
    # Read create provenance independently of the base receipt schema and verify
    # that its generation completed this exact approved dispatch.
    source = verified_create_source(context.client, receipt, action, args)
    if (source is None or source["record_id"] != record
            or source["connector_id"] != connector
            or source["environment"] != context.environment_name):
        refuse("RECEIPT_READBACK_RECEIPT")
    bound = replace(context, config={**cfg, "connector_id": connector})
    sealed = {k: v for k, v in args.items() if k != RECEIPT_SOURCE_ARG}
    evidence = verify_sealed_write_readback(
        ctx=tool_context_from_step(bound), invoke_action=action, sealed_args=sealed,
        result_data={"id": record}, created_not_before=receipt.get("dispatch_committed_at"))
    if evidence.verified is not True or evidence.resource_id != record or evidence.read_action not in read_actions:
        refuse("RECEIPT_READBACK_MISMATCH")
    # Label as a read, not the original mutation: outcome accounting must not count it twice.
    return {"success": True, "invoke_action": evidence.read_action, "receipt_readback": True,
            "receipt_id": str(receipt["id"]), "entity_id": record, "outcome_effect": "read_only",
            "summary": "Re-read the original approved CRM record and confirmed its sealed fields."}


class InvokeToolHandler(StepHandler):
    """STA-39: run a registered connector tool action from workflow config."""

    step_type = "invoke_tool"

    def simulate(self, context: StepContext) -> dict[str, Any]:
        cfg = context.config or {}
        action = cfg.get("action") or ""
        return _truncate_output_snapshot(
            {
                "simulated": True,
                "action": action,
                "message": "Tool invoke simulated (dry-run)",
            }
        )

    def execute(self, context: StepContext) -> dict[str, Any]:
        cfg = dict(context.config or {})
        saved_cfg = dict(cfg)  # the reviewed config, before any run-time enrichment below
        action = cfg.get("action")
        if not action:
            raise ValueError("invoke_tool requires config.action")
        if "receipt_readback_from" in cfg:
            return _receipt_bound_crm_readback(context, cfg)
        # Module B Phase 3 — canvas NL→args via shared ledger/schema path.
        # task_state may be injected on run parameters; otherwise intent_text alone fills.
        params = context.parameters if isinstance(context.parameters, dict) else {}
        task_state = params.get("task_state") if isinstance(params.get("task_state"), dict) else None
        intent_text = str(
            cfg.get("intent_text")
            or cfg.get("prompt")
            or params.get("intent_text")
            or ""
        )
        try:
            from app.services.canvas_write_gate import enrich_canvas_step_config_from_ledger

            if task_state or intent_text:
                cfg = enrich_canvas_step_config_from_ledger(
                    invoke_action=str(action),
                    config=cfg,
                    task_state=task_state,
                    intent_text=intent_text or None,
                )
        except Exception:  # noqa: BLE001
            pass
        _enforce_canvas_write_authority(context)
        invoke_params = params_for_step(
            "invoke_tool",
            cfg,
            context.parameters,
            step_outputs=context.step_outputs,
            declared_config=saved_cfg,
        )
        _refuse_write_with_unresolved_inputs(str(action), cfg, invoke_params, context)
        invoke_params = _gate_sealed_arguments(context, str(action), invoke_params)
        # Part 5 — shared call-time resolve + schema gate (with chat write staging).
        from app.services.action_selection_gate import gate_workflow_invoke

        resolved_action = gate_workflow_invoke(action=str(action), args=invoke_params)
        result = _invoke_canvas_registered_tool(
            context,
            resolved_action,
            invoke_params,
            intent_text=intent_text,
            task_state=task_state,
        )
        if not result.success:
            if str(result.error_code or "") == "outcome_uncertain":
                from app.services.tool_types import ToolOutcomeUncertainError

                # Typed (with the request) so the runtime reconciles against the
                # source of record instead of blindly replaying the write.
                raise ToolOutcomeUncertainError(
                    str(result.error_message or "provider did not confirm the change"),
                    details={
                        "action": str(getattr(result, "action", None) or resolved_action),
                        "idempotency_key": getattr(result, "recovery_key", None),
                        "params": dict(invoke_params or {}),
                        "requires_reconciliation": True,
                    },
                )
            detail = str(result.error_message or result.error_code or "tool invoke failed")
            raise ToolStepFailedError(f"{resolved_action} failed: {detail}", action=str(resolved_action),
                                      reason_code=result.error_code)

        from app.services.connector_output_refs import enrich_invoke_tool_snapshot

        concrete_action = str(getattr(result, "action", "") or "")
        data = result.to_step_output()
        if cfg.get("require_records") and not _read_returned_records(data):
            # A Play's evidence read that found nothing ends the run here, before the analysis,
            # the approval and any write (owner decision 2, #638).
            raise ToolStepFailedError(f"{resolved_action} returned no records; the run stops before any write",
                                      action=str(resolved_action), reason_code=EVIDENCE_READ_EMPTY)
        snapshot = enrich_invoke_tool_snapshot(
            action=concrete_action if concrete_action and not concrete_action.startswith("capability.") else resolved_action,
            data=data,
            success=True,
            params=invoke_params,
        )
        # The connection it ran with, as the run knows it and not as the app says: a result is checked with that one later.
        snapshot.pop("connector_used", None)
        if getattr(result, "connector_id", None):
            snapshot["connector_used"] = str(result.connector_id)
        if cfg.get("require_ticket_identity"):
            from app.capability_ontology.registry import get_capability

            ticket = data.get("ticket")
            actual = ticket.get("id") if isinstance(ticket, dict) else None
            expected = invoke_params.get("ticket_id")
            connector = getattr(result, "connector_id", None)
            definition = get_capability("support.ticket.read")
            if (not connector or not definition or not any(b.action_key == concrete_action for b in definition.bindings)
                    or type(actual) not in (str, int) or not str(actual).strip()
                    or type(expected) not in (str, int) or str(actual) != str(expected)):
                raise ToolStepFailedError("Source did not return the requested ticket", action=str(resolved_action),
                                          reason_code=EVIDENCE_READ_EMPTY)
            snapshot["record_read_source"] = {"connector_id": str(connector), "ticket_id": str(actual)}
        if cfg.get("require_records"):
            from app.services.objective_baseline import run_read_evidence

            # The run's own read is its baseline evidence: which records it found, no number.
            # Source identity comes from execution metadata, never the provider payload.
            snapshot.pop("record_read_source", None)
            if getattr(result, "connector_id", None) and concrete_action and not concrete_action.startswith("capability."):
                snapshot["record_read_source"] = {"connector_id": str(result.connector_id)}
            snapshot["baseline_evidence"] = run_read_evidence(
                str(context.step_id), concrete_action or str(resolved_action), _listed_record_ids(data))
        return _truncate_output_snapshot(
            _attach_step_verification(context, str(resolved_action), invoke_params, result, snapshot)
        )


class SlackPostMessageHandler(StepHandler):
    step_type = "slack_post_message"

    def simulate(self, context: StepContext) -> dict[str, Any]:
        cfg = context.config or {}
        channel = cfg.get("channel") or context.parameters.get("channel", "") or "<channel>"
        msg_key = cfg.get("message_input_key", "message")
        msg = context.parameters.get(msg_key, "") or ""
        return _truncate_output_snapshot({
            "simulated": True,
            "message": "Slack post simulated (dry-run)",
            "predicted_channel": str(channel)[:80],
            "predicted_message_preview": str(msg)[:100] if msg else "(empty)",
        })

    def execute(self, context: StepContext) -> dict[str, Any]:
        _enforce_canvas_write_authority(context)
        action = STEP_TYPE_TO_ACTION[self.step_type]
        step_params = params_for_step(
            self.step_type,
            context.config or {},
            context.parameters,
            step_outputs=context.step_outputs,
        )
        result = _invoke_canvas_registered_tool(context, action, step_params)
        output = {**result.to_step_output(), "invoke_action": action}
        return _truncate_output_snapshot(_attach_step_verification(context, action, step_params, result, output))


class EmailSendHandler(StepHandler):
    step_type = "email_send"

    def simulate(self, context: StepContext) -> dict[str, Any]:
        cfg = context.config or {}
        params = context.parameters or {}
        environment = context.environment_name or "default"
        to_key = cfg.get("to_input_key", "to")
        subj_key = cfg.get("subject_input_key", "subject")
        body_key = cfg.get("body_input_key", "body")
        to_addr = str(params.get(to_key, ""))
        subject = str(params.get(subj_key, ""))
        body = str(params.get(body_key, ""))
        if not to_addr.strip():
            raise ValueError(f"email_send requires parameters.{to_key}")
        if not subject:
            raise ValueError(f"email_send requires parameters.{subj_key}")
        if not body:
            raise ValueError(f"email_send requires parameters.{body_key}")
        connector_id = cfg.get("connector_id")
        if not connector_id:
            raise ValueError("email_send requires config.connector_id")
        if context.client and context.org_id:
            conn = get_connector(context.client, context.org_id, str(connector_id), environment_name=environment)
            if not conn:
                raise ValueError(f"Connector {connector_id} not found")
            if conn.get("type") != "email":
                raise ValueError("Connector must be type email")
            if conn.get("status") != "active":
                raise ValueError("Connector must be active")
        content_type = cfg.get("content_type", "text/plain") or "text/plain"
        if content_type not in ("text/plain", "text/html"):
            content_type = "text/plain"
        return _truncate_output_snapshot({
            "simulated": True,
            "to_domain": extract_to_domain(to_addr),
            "subject_hash": _subject_hash(subject),
            "body_hash": _body_hash(body),
            "content_type": content_type,
        })

    def execute(self, context: StepContext) -> dict[str, Any]:
        _enforce_canvas_write_authority(context)
        action = STEP_TYPE_TO_ACTION[self.step_type]
        step_params = params_for_step(self.step_type, context.config or {}, context.parameters)
        result = _invoke_canvas_registered_tool(context, action, step_params)
        output = {**result.to_step_output(), "invoke_action": action}
        return _truncate_output_snapshot(_attach_step_verification(context, action, step_params, result, output))


class WebhookPostHandler(StepHandler):
    step_type = "webhook_post"

    def simulate(self, context: StepContext) -> dict[str, Any]:
        cfg = context.config or {}
        params = context.parameters or {}
        environment = context.environment_name or "default"
        connector_id = cfg.get("connector_id")
        if not connector_id:
            raise ValueError("webhook_post requires config.connector_id")
        if not context.client or not context.org_id:
            raise ValueError("webhook_post requires org context")
        conn = get_connector(context.client, context.org_id, str(connector_id), environment_name=environment)
        if not conn:
            raise ValueError("Connector not found")
        if conn.get("type") != "webhook":
            raise ValueError("Connector must be type webhook")
        if conn.get("status") != "active":
            raise ValueError("Connector must be active")
        conn_cfg = parse_connector_config(conn.get("config") or {})
        allowed_hosts = conn_cfg["allowed_hosts"]
        target_host = allowed_hosts[0]
        path = cfg.get("path") or conn_cfg.get("default_path") or "/"
        path = validate_path(path)
        payload_key = cfg.get("payload_input_key", "payload")
        if payload_key not in params:
            raise ValueError(f"webhook_post requires parameters.{payload_key}")
        payload_bytes = coerce_payload(params[payload_key])
        if len(payload_bytes) > conn_cfg["max_payload_bytes"]:
            raise ValueError("webhook_post payload exceeds max_payload_bytes")
        headers = cfg.get("headers") or {}
        sanitized = sanitize_headers(headers)
        return _truncate_output_snapshot({
            "simulated": True,
            "target_host": target_host,
            "path": path,
            "payload_hash": _payload_hash(payload_bytes),
            "payload_bytes": len(payload_bytes),
            "headers_preview": list(sanitized.keys()),
        })

    def execute(self, context: StepContext) -> dict[str, Any]:
        _enforce_canvas_write_authority(context)
        action = STEP_TYPE_TO_ACTION[self.step_type]
        params = context.parameters if isinstance(context.parameters, dict) else {}
        task_state = params.get("task_state") if isinstance(params.get("task_state"), dict) else None
        result = _invoke_canvas_registered_tool(
            context,
            action,
            params_for_step(self.step_type, context.config or {}, context.parameters),
            intent_text=str(params.get("intent_text") or ""),
            task_state=task_state,
        )
        return _truncate_output_snapshot(result.to_step_output())


def _step_def_from_config(config: dict[str, Any]) -> dict[str, Any]:
    metadata = config.get("metadata")
    if isinstance(metadata, dict):
        return {
            "metadata": metadata,
            "config": {k: v for k, v in config.items() if k != "metadata"},
        }
    return {"metadata": config, "config": config}


def _selection_fields(step_def: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    metadata = step_def.get("metadata") if isinstance(step_def.get("metadata"), dict) else {}
    fields = [str(f) for f in (metadata.get("select") or []) if isinstance(f, str) and f]
    members = metadata.get("select_members") if isinstance(metadata.get("select_members"), dict) else {}
    return fields, {str(k): str(v) for k, v in members.items() if k in fields and v}


def _only_json_object(text: str) -> dict[str, Any] | None:
    """The answer's single top-level JSON object, or None when it has none or several.

    Two objects are ambiguous: Core does not guess which one the analysis meant (Nexus)."""
    decoder = json.JSONDecoder()
    found: list[dict[str, Any]] = []
    index = text.find("{")
    while index != -1:
        try:
            value, end = decoder.raw_decode(text, index)
        except ValueError:
            index = text.find("{", index + 1)
            continue
        if isinstance(value, dict):
            found.append(value)
        index = text.find("{", end)
    return found[0] if len(found) == 1 else None


def _stage_guard_spec(step_def: dict[str, Any]) -> dict[str, str] | None:
    """The Play's declared stage guard (``select_stage``): which selected object carries the stage and
    pipeline keys, which read of this run vouches for them, and which write step they are for. A
    ``record`` selection binds a stage-only update to the selected record\'s current pipeline instead.
    None when the step declares none."""
    metadata = step_def.get("metadata") if isinstance(step_def.get("metadata"), dict) else {}
    spec = metadata.get("select_stage")
    if not isinstance(spec, dict):
        return None
    out = {k: str(spec.get(k) or "").strip() for k in ("field", "stage", "pipeline", "read", "write")}
    if not all(out.values()):
        return {**out, "invalid": "1"}
    for key in ("evidence", "record"):
        if key in spec:
            value = str(spec.get(key) or "").strip()
            if not value:
                return {**out, "invalid": "1"}
            out[key] = value
    return out


def _stage_guard_verdict(
    spec: dict[str, str],
    selection: dict[str, Any],
    step_outputs: dict[str, Any] | None,
    write_for: Callable[[str], dict[str, Any]] | None,
) -> dict[str, Any]:
    """Whether the selected stage is one this run's stage read returned as open, in the selected
    pipeline, on the connection the write resolves to (owner, #638 7686605693).

    The write is the step the guard names, resolved through the existing capability resolver
    (``write_for``, Core 7687239565): it must resolve to one vendor, every provider it may fall back to
    must be that vendor, the vendor must be the stage read's, and its connection the read's. A write that
    is missing, unresolved or ambiguous, or that may run on another vendor or connection, refuses.

    Reads only the read's vendor-neutral ``stage_catalog``. Nothing is inferred: a stage whose closed
    state is unknown is not open, no pipeline is defaulted, and an absent or failed read, another
    connection, a missing pipeline, an unknown pipeline, a stage outside it or a closed stage all
    refuse. The verdict is evidence only; the caller drops the field so the write's unresolved-input
    refusal stops the run before the approval and any write.
    """
    def verdict(reason: str, **detail: Any) -> dict[str, Any]:
        return {"field": spec.get("field"), "read": spec.get("read"), "verdict": reason, **detail}

    if spec.get("invalid"):
        return verdict("guard_misdeclared")
    read = (step_outputs or {}).get(spec["read"])
    chosen = selection.get(spec["field"])
    record_pipeline = None
    record_stage = None
    if "record" in spec:
        # Existing-record updates use the record's own pipeline, not a model-
        # supplied pipeline. Non-stage payloads retain their existing contracts.
        if not isinstance(chosen, dict):
            return verdict("selection_missing")
        if spec["stage"] not in chosen and spec["pipeline"] not in chosen:
            return verdict("not_applicable")
        if (set(chosen) != {spec["stage"]} or not isinstance(chosen[spec["stage"]], str)
                or not chosen[spec["stage"]] or chosen[spec["stage"]] != chosen[spec["stage"]].strip()):
            return verdict("stage_update_payload_unqualified")
        if (not isinstance(read, dict) or read.get("truncated") is not False
                or not isinstance(read.get("coverage"), dict) or read["coverage"].get("complete") is not True):
            return verdict("stage_read_incomplete")
        record_id = selection.get(spec["record"])
        rows = read.get("results")
        records = ([row for row in rows if isinstance(row, dict) and str(row.get("id")) == str(record_id)]
                   if isinstance(rows, list) and record_id else [])
        if len(records) != 1:
            return verdict("stage_record_not_unique")
        props = records[0].get("properties")
        if not isinstance(props, dict):
            return verdict("stage_record_missing")
        record_pipeline = props.get(spec["pipeline"])
        record_stage = props.get(spec["stage"])
        if (not isinstance(record_pipeline, str) or not record_pipeline
                or not isinstance(record_stage, str) or not record_stage):
            return verdict("stage_record_missing")
    catalog = read.get("stage_catalog") if isinstance(read, dict) else None
    if not isinstance(catalog, dict) or not isinstance(catalog.get("pipelines"), list):
        return verdict("stage_read_missing")
    connector = str(catalog.get("connector_id") or "").strip()
    vendor = str(catalog.get("vendor") or "").strip()
    if not connector or not vendor:
        return verdict("stage_read_connection_unknown")
    write = write_for(spec["write"]) if write_for else {"reason": "write_unresolved"}
    if not isinstance(write, dict) or write.get("reason") or not write.get("vendor"):
        return verdict(str((write or {}).get("reason") or "write_unresolved"), connector_id=connector,
                       write_step=spec["write"])
    write_vendors = sorted({str(v) for v in write.get("vendors") or [write["vendor"]]})
    if str(write["vendor"]) != vendor or write_vendors != [vendor]:
        return verdict("write_other_vendor", connector_id=connector, write_step=spec["write"],
                       write_vendor=write["vendor"], write_vendors=write_vendors)
    write_connector = write.get("connector_id")
    if not write_connector or str(write_connector) != connector:
        return verdict("stage_read_other_connection", connector_id=connector, write_step=spec["write"])
    pipelines = [p for p in catalog["pipelines"] if isinstance(p, dict) and str(p.get("id") or "").strip()]
    if not pipelines:
        return verdict("no_pipelines", connector_id=connector)
    if not isinstance(chosen, dict):
        return verdict("selection_missing", connector_id=connector)
    stage = str(chosen.get(spec["stage"]) or "").strip()
    pipeline = record_pipeline if record_pipeline is not None else str(chosen.get(spec["pipeline"]) or "").strip()
    if not pipeline:
        return verdict("pipeline_ambiguous" if len(pipelines) > 1 else "pipeline_missing", connector_id=connector)
    if not stage:
        return verdict("stage_missing", connector_id=connector, pipeline=pipeline)
    match = next((p for p in pipelines if str(p["id"]).strip() == pipeline), None)
    if match is None:
        return verdict("pipeline_not_read", connector_id=connector, pipeline=pipeline, stage=stage)
    found = next((st for st in match.get("stages") or []
                  if isinstance(st, dict) and str(st.get("id") or "").strip() == stage), None)
    if found is None:
        return verdict("stage_not_in_pipeline", connector_id=connector, pipeline=pipeline, stage=stage)
    if found.get("is_closed") is True:
        return verdict("stage_closed", connector_id=connector, pipeline=pipeline, stage=stage)
    if found.get("is_closed") is not False:
        return verdict("stage_open_state_unknown", connector_id=connector, pipeline=pipeline, stage=stage)
    if "record" in spec:
        source = read.get("record_read_source")
        if not isinstance(source, dict) or source.get("connector_id") != connector:
            return verdict("stage_record_other_connection", connector_id=connector)
        matched_pipelines = [p for p in pipelines if str(p["id"]).strip() == pipeline]
        if len(matched_pipelines) != 1:
            return verdict("pipeline_ambiguous", connector_id=connector, pipeline=pipeline)
        stages = match.get("stages") or []
        old = [st for st in stages if isinstance(st, dict) and st.get("id") == record_stage]
        new = [st for st in stages if isinstance(st, dict) and st.get("id") == stage]
        if (len(old) != 1 or len(new) != 1 or old[0].get("is_closed") is not False
                or type(old[0].get("order")) is not int or type(new[0].get("order")) is not int
                or new[0]["order"] <= old[0]["order"]):
            return verdict("stage_progression_unqualified", connector_id=connector, pipeline=pipeline, stage=stage)
    if "evidence" in spec:
        prior = (step_outputs or {}).get(spec["evidence"])
        candidate = prior.get("opportunity_candidate") if isinstance(prior, dict) else None
        if (not isinstance(candidate, dict) or candidate.get("vendor") != vendor
                or candidate.get("connector_id") != connector or not candidate.get("contact_id")
                or type(candidate.get("baseline_deals")) is not int or candidate["baseline_deals"] != 0):
            return verdict("opportunity_evidence_unqualified")
        if (set(chosen) != {spec["pipeline"], spec["stage"], "dealname"}
                or not candidate.get("title") or chosen.get("dealname") != candidate["title"]):
            return verdict("opportunity_payload_differs_from_evidence")
    return verdict("accepted", connector_id=connector, pipeline=pipeline, stage=stage)


def _analysis_selection(
    step_def: dict[str, Any],
    output: Any,
    step_outputs: dict[str, Any] | None,
    write_for: Callable[[str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The declared fields the analysis selected, from the one JSON object in its answer.

    A field bound to a read (``select_members``) is kept only when its value is a record id that
    read returned in this run, so a write can target only a record the run itself read. A field
    under a declared stage guard (``select_stage``) is kept only when the guard accepts it. Anything
    missing, not a member or refused is left out; the write's unresolved-input refusal then stops the run.
    """
    return _analysis_selection_and_guard(step_def, output, step_outputs, write_for)[0]


def _analysis_selection_and_guard(
    step_def: dict[str, Any],
    output: Any,
    step_outputs: dict[str, Any] | None,
    write_for: Callable[[str], dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    selection = _member_selection(step_def, output, step_outputs)
    spec = _stage_guard_spec(step_def)
    if spec is None:
        return selection, None
    guard = _stage_guard_verdict(spec, selection, step_outputs, write_for)
    if guard["verdict"] not in {"accepted", "not_applicable"}:
        selection.pop(spec.get("field") or "", None)
    return selection, guard


def _member_selection(step_def: dict[str, Any], output: Any, step_outputs: dict[str, Any] | None) -> dict[str, Any]:
    fields, members = _selection_fields(step_def)
    source = output if isinstance(output, dict) else {}
    texts = [source.get("receiver_output"), source.get("source_output"), source]
    parsed: dict[str, Any] | None = None
    for item in texts:
        if isinstance(item, dict):
            for key in ("answer", "summary"):
                if isinstance(item.get(key), str) and (parsed := _only_json_object(item[key])) is not None:
                    break
        if parsed is not None:
            break
    selection = {f: parsed[f] for f in fields if parsed and parsed.get(f) not in (None, "", [], {})}
    for field, read_step in members.items():
        if field in selection and str(selection[field]) not in _listed_record_ids((step_outputs or {}).get(read_step)):
            selection.pop(field)
    from app.workflows.binding_validation import is_record_id_field

    # C04 a6: a record id no read vouches for is never selected (definitions saved before the
    # save-time check may still carry one); the write's unresolved-input refusal stops the run.
    for field in [f for f in selection if is_record_id_field(f) and f not in members]:
        selection.pop(field)
    return selection


def _run_connector_for(context: StepContext) -> Callable[[str], str | None]:
    """The connection a capability step of this run resolves to for a vendor: the environment's active
    connector of that type, as the provider executors resolve it when a step pins none (Play steps pin none)."""
    def resolve(vendor: str) -> str | None:
        if context.client is None:
            return None
        from app.connectors.repository import get_connector_by_type

        try:
            row = get_connector_by_type(context.client, context.org_id, vendor,
                                        environment_name=context.environment_name)
        except Exception:  # noqa: BLE001
            return None
        return str(row["id"]) if isinstance(row, dict) and row.get("id") else None

    return resolve


def _write_resolution(
    config: dict[str, Any],
    *,
    connected: list[str],
    blocks: list[Any],
    plan_vendors: dict[str, Any],
    connector_for: Callable[[str], str | None] | None,
) -> dict[str, Any]:
    """Where a write step resolves, the way its dispatch resolves it: a concrete action names its vendor;
    a capability goes through ``resolve_capability`` with the step's or the plan's preferred vendor (as
    ``_invoke_canvas_registered_tool`` sets it), and since capability steps may fall back, every provider
    ``ordered_alternatives`` would try counts. Ambiguous or unresolved is a refusal, never a guess."""
    from app.capability_ontology.resolver import resolve_capability
    from app.services.capability_availability import ordered_alternatives

    action = str(config.get("action") or config.get("tool_action") or "").strip()
    cap_id = str(config.get("capability_id") or (action.removeprefix("capability.")
                                                  if action.startswith("capability.") else "")).strip().lower()
    params = config.get("params") if isinstance(config.get("params"), dict) else {}
    if not cap_id:
        vendor = action.split(".", 1)[0].strip().lower() if "." in action else ""
        if not vendor:
            return {"reason": "write_unresolved"}
        vendors = [vendor]
    else:
        preferred = str(params.get("preferred_vendor") or plan_vendors.get(cap_id) or "").strip().lower()
        blocked = {getattr(b, "vendor", None) for b in blocks if getattr(b, "action", None) == "*"}
        resolution = resolve_capability(cap_id, connected_integrations=[c for c in connected if c not in blocked]
                                        or None, args={"preferred_vendor": preferred} if preferred else {})
        if resolution.ambiguous or not resolution.resolved_vendor:
            return {"reason": "write_unresolved", "detail": resolution.reason}
        vendor = str(resolution.resolved_vendor)
        alternatives, _skipped = ordered_alternatives(cap_id, connected=connected, blocks=blocks,
                                                      preferred_vendor=vendor)
        vendors = sorted({str(v) for v, _a in alternatives} | {vendor})
    pinned = str(params.get("connector_id") or "").strip()
    connector = pinned or (connector_for(vendor) if connector_for else None)
    return {"vendor": vendor, "vendors": vendors, "connector_id": connector}


def _definition_step_config(definition: Any, step_id: str) -> dict[str, Any] | None:
    """The config of the step ``step_id`` in a run's definition snapshot: the first graph node or step
    with that id whose config names an action; a step with that id but no action gives ``{}``."""
    if not isinstance(definition, dict):
        return None
    graph = definition.get("graph") if isinstance(definition.get("graph"), dict) else {}
    found: dict[str, Any] | None = None
    for rows in (graph.get("nodes"), definition.get("nodes"), definition.get("steps")):
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and str(row.get("id") or row.get("step_id") or "") == step_id:
                config = row.get("config") if isinstance(row.get("config"), dict) else {}
                action = str(row.get("invoke_action") or row.get("action") or "").strip()
                config = {**({"action": action} if action else {}), **config}
                if config.get("action") or config.get("tool_action") or config.get("capability_id"):
                    return config
                found = {} if found is None else found
    return found


def _run_write_resolver(context: StepContext) -> Callable[[str], dict[str, Any]]:
    """Resolve the write step a stage guard names, from this run's definition snapshot."""
    connector_for = _run_connector_for(context)

    def resolve(write_step_id: str) -> dict[str, Any]:
        if context.client is None:
            return {"reason": "write_unresolved"}
        try:
            from app.services.canvas_write_gate import load_run_for_write_gate
            from app.services.capability_availability import load_blocks
            from app.services.tool_registry import get_tool_registry

            run_row = load_run_for_write_gate(context.client, context.org_id, context.run_id)
            config = _definition_step_config((run_row or {}).get("definition_snapshot"), write_step_id)
            if config is None:
                return {"reason": "write_step_missing"}
            connected = get_tool_registry().list_connected_integrations(
                context.client, context.org_id, environment_name=context.environment_name)
            blocks = load_blocks(context.client, context.org_id, strict=True)
        except Exception:  # noqa: BLE001
            return {"reason": "write_unresolved"}
        params = context.parameters if isinstance(context.parameters, dict) else {}
        plan = params.get("play") if isinstance(params.get("play"), dict) else {}
        vendors = plan.get("capability_vendors") if isinstance(plan.get("capability_vendors"), dict) else {}
        return _write_resolution(config, connected=[str(c).strip().lower() for c in connected or []],
                                 blocks=blocks, plan_vendors=vendors, connector_for=connector_for)

    return resolve


def _with_selection_instruction(step_def: dict[str, Any]) -> dict[str, Any]:
    fields, members = _selection_fields(step_def)
    if not fields:
        return step_def
    metadata = safe_normalize_stored_dict(step_def, key="metadata")
    note = (f"\n\nEnd your answer with one JSON object with exactly these keys: {', '.join(fields)}.")
    if members:
        note += " Use only record ids that appear in the records read earlier in this run."
    guard = _stage_guard_spec(step_def)
    if guard and not guard.get("invalid") and "record" in guard:
        note += (f" For a stage change, include only {guard['stage']} in {guard['field']}, using an open "
                 "stage later in the selected record's own pipeline as read in this run.")
    elif guard and not guard.get("invalid"):
        note += (f" In {guard['field']}, set {guard['pipeline']} to a pipeline id and {guard['stage']} to the id "
                 "of a stage the pipeline stages read earlier in this run lists as open (is_closed false) in "
                 "that pipeline.")
    metadata["task"] = f"{metadata.get('task') or ''}{note}"
    return {**step_def, "metadata": metadata}


class AgentStepHandler(StepHandler):
    """STA-17/18: agent step with optional next_agent_id handoff routing."""

    step_type = "agent"

    def simulate(self, context: StepContext) -> dict[str, Any]:
        from app.services.handoff_service import resolve_step_agent_metadata

        step_def = _step_def_from_config(context.config or {})
        agent_id, next_agent_id, task = resolve_step_agent_metadata(step_def)
        return _truncate_output_snapshot(
            {
                "simulated": True,
                "agent_id": agent_id,
                "next_agent_id": next_agent_id,
                "task": task,
                "message": "Agent step simulated (dry-run)",
            }
        )

    def execute(self, context: StepContext) -> dict[str, Any]:
        if not context.client:
            raise ValueError("agent step requires database client")
        actor_id = context.user_id or context.org_id
        step_def = _with_selection_instruction(_step_def_from_config(context.config or {}))
        from app.services.agent_activity_notifications import (
            notify_agent_completed,
            notify_agent_started,
        )
        from app.services.handoff_service import resolve_step_agent_metadata

        agent_id, _next_agent_id, task = resolve_step_agent_metadata(step_def)
        run_id = str(context.run_id or context.org_id)
        user_id = str(actor_id)
        try:
            notify_agent_started(
                context.client,
                org_id=context.org_id,
                user_id=user_id,
                agent_id=agent_id,
                run_id=run_id,
                title=f"Agent started: {task or 'step'}"[:200],
                body=f"Agent step {context.step_id} is running."[:2000],
                result_url=f"/runs/{run_id}",
            )
        except Exception:  # noqa: BLE001
            pass
        output = run_coro_sync(
            execute_agent_step_with_handoff(
                context.settings,
                org_id=context.org_id,
                user_id=user_id,
                run_id=run_id,
                step_id=context.step_id,
                step_def=step_def,
                parameters=context.parameters,
                step_outputs=context.step_outputs,
                client=context.client,
                environment_name=context.environment_name,
            )
        )
        for part in ("source_output", "receiver_output"):
            record = output.get(part) if isinstance(output, dict) else None
            if isinstance(record, dict) and str(record.get("status")).lower() == "error":
                from app.workflows.agent_dependency import AgentAnalysisFailed

                raise AgentAnalysisFailed(_truncate_output_snapshot(output))
        summary = ""
        if isinstance(output, dict):
            summary = str(
                output.get("summary")
                or output.get("message")
                or output.get("result")
                or "Agent step completed."
            )[:2000]
        try:
            notify_agent_completed(
                context.client,
                org_id=context.org_id,
                user_id=user_id,
                agent_id=agent_id,
                run_id=run_id,
                title=f"Agent task completed: {task or context.step_id}"[:200],
                body=summary or "Agent step completed.",
                result_url=f"/runs/{run_id}",
            )
        except Exception:  # noqa: BLE001
            pass
        if _selection_fields(step_def)[0] and isinstance(output, dict):
            selection, guard = _analysis_selection_and_guard(
                step_def, output, context.step_outputs, _run_write_resolver(context))
            output = {**output, "selection": selection}
            if guard is not None:
                output["selection_guard"] = guard
        return _truncate_output_snapshot(output)


class CouncilStepHandler(StepHandler):
    """STA-48: convene agent council and select a workflow branch."""

    step_type = "council"

    def simulate(self, context: StepContext) -> dict[str, Any]:
        cfg = context.config or {}
        options = cfg.get("options") or ["enroll", "nurture"]
        return _truncate_output_snapshot(
            {
                "simulated": True,
                "branch": str(options[0]),
                "escalated": True,
                "message": "Council step simulated (dry-run)",
            }
        )

    def execute(self, context: StepContext) -> dict[str, Any]:
        from app.services.council_workflow_service import execute_council_step

        if not context.client:
            raise ValueError("council step requires database client")
        workflow_id = str((context.parameters or {}).get("workflow_id") or context.run_id or "")
        output = run_coro_sync(
            execute_council_step(
                context.settings,
                org_id=context.org_id,
                user_id=str(context.user_id or context.org_id),
                run_id=str(context.run_id or context.org_id),
                workflow_id=workflow_id,
                step_id=context.step_id,
                config=context.config or {},
                parameters=context.parameters,
                step_outputs=context.step_outputs,
                client=context.client,
            )
        )
        return _truncate_output_snapshot(output)


def _eval_simple_condition(expression: Any, parameters: dict[str, Any] | None) -> tuple[bool, str]:
    """Evaluate a condition against run parameters; returns (ok, "true"|"false"|"default")."""
    from app.workflows.branching import ConditionContext, evaluate_condition

    if not str(expression or "").strip():
        return True, "default"
    ok = evaluate_condition(expression, ConditionContext(parameters=dict(parameters or {})))
    return ok, "true" if ok else "false"


class ConditionHandler(StepHandler):
    """IF / Switch / Decision: pick one branch; the graph engine skips the others."""

    step_type = "condition"
    supports_execute = True

    def simulate(self, context: StepContext) -> dict[str, Any]:
        out = self._decide(context, allow_ai=False)
        out["simulated"] = True
        return _truncate_output_snapshot(out)

    def execute(self, context: StepContext) -> dict[str, Any]:
        return _truncate_output_snapshot(self._decide(context, allow_ai=True))

    def _decide(self, context: StepContext, *, allow_ai: bool) -> dict[str, Any]:
        from app.workflows.branching import ConditionContext, evaluate_condition, select_rule_branch

        cfg = context.config or {}
        params = {
            k: v
            for k, v in (context.parameters or {}).items()
            if k not in {"upstream_outputs", "skipped_nodes"}
        }
        upstream = (context.parameters or {}).get("upstream_outputs") or {}
        ctx = ConditionContext(
            parameters=params,
            step_outputs=dict(context.step_outputs or {}),
            node_names=safe_normalize_stored_dict(cfg, key="node_aliases"),
            upstream=upstream if isinstance(upstream, dict) else {},
        )
        node_type = str(cfg.get("builder_node_type") or "")
        strategy = str(cfg.get("strategy") or "rule-based")
        paths = cfg.get("paths") if isinstance(cfg.get("paths"), list) else []
        expression = cfg.get("expression") or cfg.get("condition")
        base = {
            "builder_node_type": node_type,
            "strategy": strategy,
            "expression": expression,
        }

        def chosen(branch: str, *, matched: bool, method: str, **extra: Any) -> dict[str, Any]:
            label = next((p.get("label") for p in paths if p.get("id") == branch), branch)
            return {
                **base,
                "branch": branch,
                "when_branch": branch,
                "branch_label": label,
                "matched": matched,
                "method": method,
                **extra,
            }

        # IF without explicit paths: the expression picks "true" / "false".
        if not paths:
            ok = evaluate_condition(expression, ctx) if str(expression or "").strip() else True
            return chosen("true" if ok else "false", matched=ok, method="rule")

        rule_hit: str | None = None
        default_id: str | None = None
        if strategy in {"rule-based", "hybrid"}:
            rule_hit, default_id = select_rule_branch(paths, ctx)
            if rule_hit:
                return chosen(rule_hit, matched=True, method="rule")
        else:
            _, default_id = select_rule_branch([p for p in paths if p.get("is_default")], ctx)

        if strategy in {"ai-assisted", "hybrid"}:
            if not allow_ai:
                fallback = default_id or str(paths[0]["id"])
                return chosen(fallback, matched=False, method="ai_not_run_in_preview")
            ai = _ai_choose_branch(context, cfg, paths, ctx)
            return chosen(ai["branch"], matched=True, method="ai", reasoning=ai.get("reasoning"), confidence=ai.get("confidence"))

        if default_id:
            return chosen(default_id, matched=False, method="default")
        return chosen(str(cfg.get("default_branch") or "default"), matched=False, method="no_match")


def _ai_choose_branch(
    context: StepContext,
    cfg: dict[str, Any],
    paths: list[dict[str, Any]],
    ctx: Any,
) -> dict[str, Any]:
    """Ask the model to pick one branch by label. Raises if it can't, so the run fails visibly."""
    from pydantic import BaseModel

    from app.services.model_router import TaskType, get_model_router

    class _BranchChoice(BaseModel):
        branch: str
        reasoning: str = ""
        confidence: float = 0.0

    options = [{"id": p["id"], "label": p["label"], "when": p.get("condition") or ""} for p in paths]
    evidence = {
        "previous_step_outputs": ctx.upstream,
        "run_inputs": ctx.parameters,
    }
    prompt = (
        f"Decision: {cfg.get('objective') or 'Choose the next branch for this workflow.'}\n"
        f"Instructions: {cfg.get('instructions') or 'Pick the branch that best fits the evidence.'}\n"
        f"Branches (answer with one id): {json.dumps(options)}\n"
        f"Evidence: {json.dumps(evidence, default=str)[:12000]}"
    )
    response = run_coro_sync(
        get_model_router().complete(
            task_type=TaskType.DECISION_REASONING,
            prompt=prompt,
            system_prompt=(
                "You route a business workflow. Choose exactly one branch id from the list. "
                'Respond as JSON: {"branch": "<id>", "reasoning": "<one sentence>", "confidence": 0-1}.'
            ),
            temperature=0.0,
            max_tokens=300,
            response_format=_BranchChoice,
            org_id=context.org_id,
        )
    )
    parsed = response.parsed if isinstance(getattr(response, "parsed", None), dict) else None
    if not parsed:
        try:
            parsed = json.loads(getattr(response, "content", "") or "{}")
        except json.JSONDecodeError:
            parsed = {}
    pick = str((parsed or {}).get("branch") or "").strip()
    by_id = {str(p["id"]): p for p in paths}
    by_label = {str(p["label"]).strip().lower(): p for p in paths}
    match = by_id.get(pick) or by_label.get(pick.lower())
    if not match:
        raise ValueError(f"AI decision returned an unknown branch {pick!r}")
    return {
        "branch": str(match["id"]),
        "reasoning": str((parsed or {}).get("reasoning") or "")[:500],
        "confidence": (parsed or {}).get("confidence"),
    }


class TransformHandler(StepHandler):
    step_type = "transform"
    supports_execute = False

    def simulate(self, context: StepContext) -> dict[str, Any]:
        template = (context.config or {}).get("template") or ""
        out: dict[str, Any] = {"simulated": True, "message": "Transform applied (dry-run)"}
        if template and "{{steps." in template and ".output}}" in template:
            for sid, prev in context.step_outputs.items():
                template = template.replace(f"{{{{steps.{sid}.output}}}}", json.dumps(prev)[:200])
            out["evaluated_template_preview"] = template[:500]
        return _truncate_output_snapshot(out)

    def execute(self, context: StepContext) -> dict[str, Any]:
        raise ValueError(f"Invalid step type for execute: {context.step_type}")


class ApprovalStepHandler(StepHandler):
    """Linear-path Quality Gate — pauses the run (graph path uses execution_engine)."""

    step_type = "approval"

    def simulate(self, context: StepContext) -> dict[str, Any]:
        return _truncate_output_snapshot(
            {"simulated": True, "message": "Approval gate (dry-run)", "pending_approval": True}
        )

    def execute(self, context: StepContext) -> dict[str, Any]:
        # Linear execute cannot mid-pause the same way as the graph engine; fail closed
        # so a human_approval that only exists as a step cannot be skipped as a noop.
        raise PermissionError(
            "approval step requires graph execution pause (awaiting_approval); "
            "refusing to skip Quality Gate on linear path"
        )


def register_handlers() -> None:
    register_handler(RagRetrieveHandler())
    register_handler(AgentStepHandler())
    register_handler(NoopHandler())
    register_handler(InvokeToolHandler())
    register_handler(CouncilStepHandler())
    register_handler(SlackPostMessageHandler())
    register_handler(EmailSendHandler())
    register_handler(WebhookPostHandler())
    register_handler(ConditionHandler())
    register_handler(TransformHandler())
    register_handler(ApprovalStepHandler())


register_handlers()

