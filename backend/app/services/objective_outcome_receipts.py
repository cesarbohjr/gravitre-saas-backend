"""Bind an Objective's measured outcome to the durable receipt of its authorized write.

Chain (GVT-CORE-01 / M1): a separately approved Objective run dispatches one
write; the governed write ledger (``write_invoke_idempotency``) commits a
durable receipt for that run; the ACTIONED Play result for the write carries a
reference to exactly that receipt; an independent re-read of the source record
later appends VERIFIED results that inherit the reference; and Objective
progress credits only VERIFIED results whose receipt belongs to the same run.

Dispatch alone earns nothing: an ACTIONED row is never credited, a receipt
that was claimed but not committed is ignored, and replays add no credit (the outcome ledger counts one result per
metric and source record).
Results with no receipt stay visible as uncredited instead of disappearing.
"""
from __future__ import annotations

from typing import Any

from app.services.approved_measurement_source import (
    RECEIPT_SOURCE_ARG,
    measurement_source,
    sealed_record_id,
)

RECEIPT_LEDGER = "write_invoke_idempotency"
CREDIT_BASIS_RECEIPT = "durable_receipt"


def committed_run_receipt(client: Any, org_id: str, run_id: str, action: str) -> dict[str, Any] | None:
    """The one committed, completed receipt for ``action`` on ``run_id``, else None.

    A receipt is committed when its dispatch was recorded under the claim
    generation that completed it. Zero or several matches are not a binding.
    """
    row = committed_receipt_row(client, org_id, run_id, action)
    if row is None:
        return None
    args = row.get("original_args")
    source = measurement_source(args.get(RECEIPT_SOURCE_ARG)) if isinstance(args, dict) else None
    if source is not None and (
        (source.get("source_system") is not None and source["source_system"] != action.split(".", 1)[0])
        or source["connector_id"] != row.get("connector_id")
        or source["connector_id"] != args.get("connector_id")
        or source["record_id"] != sealed_record_id(action, args)
    ):
        source = None
    if source is None and isinstance(args, dict):
        source = verified_create_source(client, row, action, args)
    return {
        "receiptId": str(row["id"]),
        "runId": str(run_id),
        "action": action,
        "dispatchGeneration": row["dispatch_claim_generation"],
        "committedAt": str(row["dispatch_committed_at"]),
        **({"source": source} if source is not None else {}),
    }


def verified_create_source(client: Any, row: dict[str, Any], action: str,
                            args: dict[str, Any]) -> dict[str, str] | None:
    """A create's source (Core 7686358689): its three pre-bound fields plus the record id recorded once by a
    verified sealed read-back on this same receipt, in the generation that completed it. Else None."""
    from app.services.approved_measurement_source import (
        create_source_fields,
        is_create_write,
    )

    fields = create_source_fields(args.get(RECEIPT_SOURCE_ARG))
    if fields is None or not is_create_write(action, args):
        return None
    # Only the separate provenance read counts, never a value carried on the base row.
    row = {**{k: v for k, v in row.items() if not str(k).startswith("verified_record")}, **_verified_record(client, row)}
    generation = row.get("verified_record_generation")
    if (generation is None or generation != row.get("claim_generation")
            or generation != row.get("dispatch_claim_generation")
            or fields["connector_id"] != row.get("connector_id")
            or fields["connector_id"] != args.get("connector_id")):
        return None
    return measurement_source({**fields, "record_id": row.get("verified_record_id")})


def _verified_record(client: Any, row: dict[str, Any]) -> dict[str, Any]:
    """The create provenance recorded on this receipt, read on its own so the base receipt read never depends on
    the (review-only) verified_record columns. Unreadable or absent is {} (no record, credit 0)."""
    try:
        data = (client.table(RECEIPT_LEDGER).select("id,verified_record_id,verified_record_generation")
                .eq("org_id", row.get("org_id")).eq("id", row.get("id")).execute().data or [])
    except Exception:  # noqa: BLE001
        return {}
    if len(data) != 1 or str(data[0].get("id")) != str(row.get("id")):
        return {}
    return {k: data[0].get(k) for k in ("verified_record_id", "verified_record_generation")}


def committed_receipt_row(client: Any, org_id: str, run_id: str, action: str, key: str | None = None) -> dict[str, Any] | None:
    """The ledger row of the one committed, completed receipt for ``action`` on ``run_id``, else None.

    ``key``: the receipt of that one write, for a run that makes several with the same action."""
    rows = (
        client.table(RECEIPT_LEDGER)
        .select("id,org_id,idempotency_key,invoke_action,status,claim_generation,dispatch_claim_generation,"
                "dispatch_committed_at,authority_run_id,connector_id,original_args")
        .eq("org_id", org_id)
        .eq("authority_run_id", run_id)
        .eq("invoke_action", action)
        .execute()
        .data
        or []
    )
    committed = [
        row for row in rows
        if row.get("status") == "completed"
        and row.get("dispatch_committed_at")
        and row.get("dispatch_claim_generation") is not None
        and row.get("dispatch_claim_generation") == row.get("claim_generation")
        and str(row.get("authority_run_id")) == str(run_id)
        and str(row.get("org_id")) == str(org_id)
        and (key is None or row.get("idempotency_key") == key)
    ]
    return committed[0] if len(committed) == 1 else None


def bound_record_ids(definition: Any, action: str) -> set[str] | None:
    """Record ids a prepared Objective run was sealed to write, or None if it is not prepared."""
    marker = definition.get("_core_objective_binding") if isinstance(definition, dict) else None
    if not isinstance(marker, dict):
        return None
    arguments = marker.get("arguments") if isinstance(marker.get("arguments"), dict) else {}
    if marker.get("action") != action:
        return set()
    # Version 2 seals the record id its capability contract named; version 1 the ticket.
    record = marker.get("recordId") if marker.get("version") == 2 else arguments.get("ticket_id")
    if record in (None, ""):
        return set()
    return {str(record)}


def objective_receipt_metadata(
    client: Any,
    org_id: str,
    run_id: str,
    action: str,
    candidates: list[dict[str, Any]],
    definition: Any,
    parameters: Any = None,
) -> dict[str, Any]:
    """Metadata for one ACTIONED write of an Objective run: its receipt, or why there is none.

    Only a run the Objective path opened (``parameters._core_objective_environment``,
    which callers cannot supply) is governed by Objective review. A Play run that
    merely names an objective keeps its results visible but earns no credit.
    """
    from app.services.objective_review_eligibility import is_objective_run

    if not is_objective_run({"parameters": parameters}):
        return {"governed_receipt": None, "objective_credit_basis": "not_governed_objective_run"}
    bound = bound_record_ids(definition, action)
    if bound is not None and (not candidates or any(str(c.get("record_id")) not in bound for c in candidates)):
        return {"governed_receipt": None, "objective_credit_basis": "bound_record_mismatch"}
    receipt = committed_run_receipt(client, org_id, run_id, action)
    if receipt is None:
        return {"governed_receipt": None, "objective_credit_basis": "no_durable_receipt"}
    # A source is authoritative only for a compiled run that had those exact
    # scope and record identifiers in its reviewed snapshot.
    marker = definition.get("_core_objective_binding") if isinstance(definition, dict) else None
    scope = marker.get("scope") if isinstance(marker, dict) else None
    args = marker.get("arguments") if isinstance(marker, dict) else None
    source = receipt.get("source")
    if source and isinstance(marker, dict):
        if (not isinstance(scope, dict) or not isinstance(args, dict)
                or scope.get("org_id") != org_id or scope.get("environment_name") != source["environment"]
                or args.get("connector_id") != source["connector_id"] or bound != {source["record_id"]}):
            receipt.pop("source")
    elif source and not _gate_sealed_source(client, org_id, action, source, parameters, run_id=run_id,
                                            receipt_id=receipt["receiptId"], candidates=candidates):
        receipt.pop("source")
    return {"governed_receipt": receipt, "objective_credit_basis": CREDIT_BASIS_RECEIPT}


def _environment_name(client: Any, org_id: str, environment_id: str) -> str | None:
    rows = (client.table("environments").select("id,name").eq("id", environment_id).eq("org_id", org_id)
            .limit(2).execute().data or [])
    if len(rows) != 1:
        return None
    return str(rows[0].get("name") or "") or None

def _gate_sealed_source(client: Any, org_id: str, action: str, source: dict[str, str], parameters: Any,
                        *, run_id: str = "", receipt_id: str = "",
                        candidates: list[dict[str, Any]] | None = None) -> bool:
    """A9 for a run without a sealed Objective binding (an Objective's Play run, S2): the source is
    authoritative only when the run's in-run approval sealed exactly one write of this action whose record is
    the source's record, in the Objective's own environment. The connector was resolved before the claim and
    bound on the receipt (``committed_run_receipt`` ties it to the receipt's connector)."""
    from app.services.stale_run_recovery import _same_action
    from app.services.workflow_approval_scope import APPROVAL_SCOPE_KEY

    params = parameters if isinstance(parameters, dict) else {}
    scope = params.get(APPROVAL_SCOPE_KEY) if isinstance(params.get(APPROVAL_SCOPE_KEY), dict) else {}
    seals = [w for w in scope.get("gate_sealed_writes") or [] if isinstance(w, dict)
             and _same_action(str(w.get("invoke_action") or ""), action)]
    if len(seals) != 1:
        return False
    environment_id = params.get("_core_objective_environment")
    if not environment_id or _environment_name(client, org_id, str(environment_id)) != source["environment"]:
        return False
    seal = seals[0]
    args = seal.get("arguments")
    record = sealed_record_id(action, args)
    if record is not None:
        # Existing record IDs can repeat across accounts. Older seals may
        # omit the connection, but an explicit one must match the receipt.
        return (record == source["record_id"] and isinstance(args, dict)
                and ("connector_id" not in args or args["connector_id"] == source["connector_id"]))
    # A create cannot name an id the provider has not assigned. In that case, bind the
    # immutable, readback-verified id on the original receipt to the exact sealed create.
    from app.services.approved_measurement_source import is_create_write
    from app.services.gate_write_seal import ROUTING_KEYS, _fingerprint, _sealed_actions

    if (not run_id or not receipt_id or not isinstance(args, dict) or not is_create_write(action, args)
            or {str(c.get("record_id")) for c in (candidates or [])} != {source["record_id"]}):
        return False
    row = committed_receipt_row(client, org_id, run_id, action)
    if row is None or str(row.get("id")) != receipt_id:
        return False
    original = row.get("original_args")
    if not isinstance(original, dict) or verified_create_source(client, row, action, original) != source:
        return False
    original = {k: v for k, v in original.items() if k != RECEIPT_SOURCE_ARG}
    seal_action = str(seal.get("invoke_action") or "")
    if not seal.get("node_id") or seal_action not in _sealed_actions(action, original):
        return False
    if args.get("connector_id") not in (None, source["connector_id"]):
        return False
    sealed_payload = {k: v for k, v in args.items() if k not in ROUTING_KEYS}
    receipt_payload = {k: v for k, v in original.items() if k not in ROUTING_KEYS}
    fingerprint = _fingerprint(seal_action, args)
    return bool(sealed_payload and sealed_payload == receipt_payload and fingerprint
                and fingerprint == seal.get("fingerprint"))


def receipt_lineage(definition: Any, parameters: Any) -> dict[str, str]:
    """Objective, plan revision and decision ids the run was opened with, for its receipt.

    They come from the server-built ``play`` parameters of an Objective run. A plan
    revision that disagrees with the revision a prepared run was sealed for is
    dropped rather than recorded.
    """
    play = parameters.get("play") if isinstance(parameters, dict) and isinstance(parameters.get("play"), dict) else {}
    lineage = {
        "objectiveId": str(play.get("objective_id") or ""),
        "planRevisionId": str(play.get("plan_revision_id") or ""),
        "decisionId": str(play.get("decision_id") or ""),
    }
    marker = definition.get("_core_objective_binding") if isinstance(definition, dict) else None
    scope = marker.get("scope") if isinstance(marker, dict) else None
    if isinstance(scope, dict):
        if lineage["objectiveId"] and lineage["objectiveId"] != str(scope.get("objective_id") or ""):
            return {}
        if lineage["planRevisionId"] and lineage["planRevisionId"] != str(scope.get("revision_id") or ""):
            lineage["planRevisionId"] = ""
    return {key: value for key, value in lineage.items() if value}


def _required_decisions(actioned_id: str, meta: dict[str, Any]) -> set[str] | None:
    """Decision keys the measurement engine owes this ACTIONED result, or None if unknown.

    One per (source record candidate x recipe contribution), the same key the
    engine writes on every decision (``{actioned_id}|{claim_key}``).
    """
    from app.outcome_packs.registry import get_recipe
    from app.services.play_outcome_measurement import claim_key

    candidates = [c for c in (meta.get("source_record_candidates") or []) if isinstance(c, dict)]
    if not candidates:
        return None
    keys: set[str] = set()
    for candidate in candidates:
        found = get_recipe(str(candidate.get("recipe_key") or ""))
        if found is None:
            return None
        for contribution in found[1].contributions:
            keys.add(f"{actioned_id}|{claim_key(contribution.metric_key, str(candidate.get('system')), str(candidate.get('record_type')), str(candidate.get('record_id')))}")
    return keys or None


def source_verified_action_receipt(
    verified: dict[str, Any], actioned: dict[str, Any],
) -> dict[str, Any] | None:
    """Shared provenance gate for objective credit and planner evidence."""
    meta = verified.get("metadata") or {}
    owner = actioned.get("metadata") or {}
    receipt = meta.get("governed_receipt")
    run_id = str(verified.get("workflow_run_id") or "")
    action_id = str(actioned.get("id") or "")
    if (not isinstance(receipt, dict) or not receipt.get("receiptId")
            or not action_id or str(meta.get("verified_from_actioned_outcome_id") or "") != action_id
            or owner.get("verification_state") != "ACTIONED" or not run_id
            or str(receipt.get("runId") or "") != run_id
            or str(actioned.get("workflow_run_id") or "") != run_id
            or not owner.get("objective_id")
            or (meta.get("objective_id") and meta.get("objective_id") != owner.get("objective_id"))
            or (owner.get("play_key") and meta.get("play_key") != owner.get("play_key"))
            or (verified.get("org_id") and actioned.get("org_id") and verified["org_id"] != actioned["org_id"])
            or receipt != owner.get("governed_receipt")):
        return None
    approved_source = measurement_source(receipt.get("source"))
    if approved_source is None or measurement_source(meta.get("measurement_source")) != approved_source:
        return None
    return receipt


def credit_objective_results(rows: list[dict[str, Any]], objective_id: str) -> dict[str, Any]:
    """Objective progress states, decided per original action and per required measurement.

    The outcome ledger is append-only: an ACTIONED row stays after its decisions
    are written. So pending is not "ACTIONED rows" but "required measurements of
    this Objective's actions that have no decision yet". Every decision is tied to
    its action by ``verified_from_actioned_outcome_id``, never by a copied field:

    * credited: a counted VERIFIED SUCCESS whose receipt is the action's own
      receipt and belongs to the same run;
    * ``verifiedWithoutReceipt``: a counted VERIFIED SUCCESS without that receipt;
    * closed without credit: VERIFIED FAILURE, INCONCLUSIVE, or a success already
      claimed by another action (assisted). Terminal, never pending;
    * awaiting: a required measurement with no decision. One measurement being
      decided never clears another; an action with unknown requirements
      (no candidates or recipe) stays awaiting.

    Decisions for actions outside this Objective are ignored.
    """
    from app.plays.impact import counts_in_total
    from app.outcome_packs.monetary import currency_code, finite_number
    from app.outcome_packs.registry import metric_definition

    actions: dict[str, dict[str, Any]] = {}
    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        if str(meta.get("verification_state") or "") == "ACTIONED" and str(meta.get("objective_id") or "") == objective_id:
            actions[str(row.get("id") or "")] = row
    actions.pop("", None)

    attributed: dict[str, float] = {}
    monetary: dict[str, set[str | None]] = {}
    unavailable: dict[str, str] = {}
    credited: set[tuple[str, str]] = set()
    decided: dict[str, set[str]] = {}
    uncredited = closed = 0
    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        state = str(meta.get("verification_state") or "")
        action = actions.get(str(meta.get("verified_from_actioned_outcome_id") or ""))
        if action is None or state not in {"VERIFIED SUCCESS", "VERIFIED FAILURE", "INCONCLUSIVE"}:
            continue
        if (not action.get("workflow_run_id") or row.get("workflow_run_id") != action.get("workflow_run_id")
                or (meta.get("objective_id") and meta["objective_id"] != objective_id)
                or (row.get("org_id") and action.get("org_id") and row["org_id"] != action["org_id"])):
            # Ambiguous/cross-run decisions cannot clear pending measurements.
            # Preserve visibility of uncredited successes rather than pretending
            # the copied result was never present.
            if (state == "VERIFIED SUCCESS" and counts_in_total(meta)
                    and isinstance(meta.get("delta_value"), (int, float))):
                uncredited += 1
            continue
        decision = str(meta.get("decision_key") or row.get("id") or "")
        if not decision:
            continue
        action_decisions = decided.setdefault(str(action["id"]), set())
        if decision in action_decisions:
            continue
        action_decisions.add(decision)
        if state != "VERIFIED SUCCESS" or not counts_in_total(meta):
            closed += 1
            continue
        receipt = source_verified_action_receipt(row, action)
        if receipt is None:
            uncredited += 1
            continue
        key = str(meta.get("metric_key") or "")
        if key in {"cash_collected", "invoices_collected"}:
            # A cross-provider collection receipt is not yet qualified.
            uncredited += 1
            continue
        if key == "won_revenue":
            from app.outcome_packs.monetary import governed_won_revenue_basis_valid, governed_won_revenue_timing_valid
            import math
            delta = meta.get("delta_value")
            timing = {"business_date": meta.get("business_effective_date"), "actioned_at": action.get("created_at"),
                      "measured_at": row.get("measured_at"), "authority_action": receipt.get("action")}
            if not governed_won_revenue_timing_valid(**timing):
                # Historical or temporally unqualified rows never contribute.
                uncredited += 1
                continue
            if (not governed_won_revenue_basis_valid(amount=row.get("after_value"), baseline=row.get("before_value"),
                                                    **timing)
                    or not finite_number(delta)
                    or not math.isclose(delta, row["after_value"]-row["before_value"], rel_tol=1e-9, abs_tol=1e-9)):
                # An otherwise in-scope counted decision with invalid money
                # makes the attribution incomplete; never report a partial sum.
                unavailable[key] = "missing_or_nonfinite_value"
                uncredited += 1
                continue
            if currency_code(meta.get("currency")) is None:
                # A financially eligible but untyped outcome makes the total
                # incomplete. Do not imply the remaining currency subtotal is
                # the entire objective's attributable revenue.
                unavailable[key] = "missing_or_mixed_currency"
                uncredited += 1
                continue
        # The outcome ledger's claim index already allows one counted result
        # per metric and source record, so a replay cannot add credit here.
        identity = (str(receipt["receiptId"]), key)
        if meta.get("unit") == "currency" or (metric_definition(key) or {}).get("unit") == "currency":
            monetary.setdefault(key, set()).add(currency_code(meta.get("currency")))
        if not finite_number(meta.get("delta_value")):
            unavailable[key] = "missing_or_nonfinite_value"
            continue
        if identity in credited:
            continue
        credited.add(identity)
        attributed[key] = attributed.get(key, 0.0) + float(meta["delta_value"])

    currencies = {}
    for key, codes in monetary.items():
        if len(codes) != 1 or None in codes:
            unavailable[key] = "missing_or_mixed_currency"
        else:
            currencies[key] = next(iter(codes))
    for key, amount in attributed.items():
        if not finite_number(amount):
            unavailable[key] = "missing_or_nonfinite_value"
    for key in unavailable:
        attributed.pop(key, None)
        currencies.pop(key, None)
    credited = {entry for entry in credited if entry[1] not in unavailable}

    awaiting_actions = awaiting_measurements = 0
    for action_id, row in actions.items():
        required = _required_decisions(action_id, row.get("metadata") or {})
        due = 1 if required is None else len(required - decided.get(action_id, set()))
        if due:
            awaiting_actions += 1
            awaiting_measurements += due
    return {
        "attributedToObjective": attributed,
        **({"attributedCurrencies": currencies} if currencies else {}),
        **({"attributionUnavailable": unavailable} if unavailable else {}),
        "actionsAwaitingVerification": awaiting_actions,
        "measurementsAwaitingVerification": awaiting_measurements,
        "measurementsClosedWithoutCredit": closed,
        "verifiedWithoutReceipt": uncredited,
        "creditedReceipts": len({receipt for receipt, _ in credited}),
    }

