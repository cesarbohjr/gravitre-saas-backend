"""Generic source-of-record measurement for Play results.

One engine for every department. It knows nothing about growth, sales, SEO,
customer success or service desks: Outcome Pack verification recipes declare
which records to re-read, with which catalog read action, and what counts.

Flow per ACTIONED Play result (``intelligence_outcome_events``):
1. The ACTIONED writer stored ``source_record_candidates`` (recipe, system,
   record type, record id) for each record a Play wrote.
2. When a recipe's measurement window is open, the engine re-reads the record
   through the declared catalog read action (``invoke_tool``), optionally also
   over a baseline window, and evaluates each contribution.
3. Decisive results are appended through ``record_source_verified_play_result``
   (the only VERIFIED writer). A claim key per metric and source record means
   the first verified result counts; later ones are ASSISTED and excluded from
   totals. A closed window without decisive evidence appends INCONCLUSIVE.
4. Counted verified movement emits a learning event; nothing else does.
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Any

from app.core.logging import get_logger
from app.services.verified_play_learning import (
    TARGET_GRADED_METRICS,
    objective_target_grade,
)
from app.services.verified_play_learning import credited_recommendation_id as _credited_recommendation_id
from app.marketplace.schemas import (
    PredicateConfig,
    RecipeContributionConfig,
    VerificationRecipeConfig,
)
from app.outcome_packs.monetary import currency_code, finite_number
from app.outcome_packs.predicates import (
    evaluate_predicate,
    evaluate_value,
    parse_time,
    read_field,
)
from app.plays.outcomes import (
    PLAY_BUSINESS_RESULT_EVENT,
    AttributionType,
    SourceRecordRef,
)
from app.services.approved_measurement_source import (
    READ_EXPECTED_SOURCE,
    measurement_source,
    observed_read_source,
)

logger = get_logger(__name__)

LEDGER = "intelligence_outcome_events"
MEASUREMENT_ACTOR = "outcome-measurement"
MAX_LOOKBACK_DAYS = 400
_RECOMMENDATION_BASIS = "recommendation_selection_basis"
_POLICY_DEFAULT = "policy_default"
READ_CONNECTOR = "_read_connector_id"

# Scheduling hints only, not execution authority. A restart begins another
# scan; stored decisions and stable learning IDs make cycling safe.
_SCAN_CURSORS: OrderedDict[tuple[str, str | None], str] = OrderedDict()
_SCAN_LOCK = Lock()


def _cursor(stream: str, org_id: str | None) -> str | None:
    with _SCAN_LOCK:
        return _SCAN_CURSORS.get((stream, org_id))


def _advance(stream: str, org_id: str | None, previous: str | None,
             rows: list[dict[str, Any]], limit: int) -> None:
    key = (stream, org_id)
    with _SCAN_LOCK:
        if _SCAN_CURSORS.get(key) != previous:
            return
        if len(rows) < limit:
            _SCAN_CURSORS.pop(key, None)
        elif rows[-1].get("id"):
            _SCAN_CURSORS[key] = str(rows[-1]["id"])
            _SCAN_CURSORS.move_to_end(key)
            while len(_SCAN_CURSORS) > 2048:
                _SCAN_CURSORS.popitem(last=False)


# A reader returns {"current": <read data or None>, "baseline": <read data or None>}.
RecordReader = Callable[[VerificationRecipeConfig, str, dict[str, Any]], dict[str, Any]]


# --------------------------------------------------------------------------- candidates (ACTIONED side)

def record_key(system: str, record_type: str, record_id: str) -> str:
    return f"{system}|{record_type}|{record_id}".lower()


def claim_key(metric_key: str, system: str, record_type: str, record_id: str) -> str:
    return f"{metric_key}|{record_key(system, record_type, record_id)}"


def _ids_at(source: Any, path: str) -> list[str]:
    value = read_field(source, path)
    if isinstance(value, list):
        return [str(v.get("id") if isinstance(v, dict) else v).strip() for v in value if v not in (None, "")]
    if isinstance(value, dict):
        value = value.get("id")
    text = str(value).strip() if value not in (None, "") else ""
    return [text] if text else []


def source_record_candidates(
    action: str,
    *,
    output: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    evidence_connectors: dict[str, str] | None = None,
    evidence: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Records a write produced that some pack recipe can verify later.

    ``evidence_connectors`` names, per app, the connection this run read it with, and ``evidence`` what that read said it is measured by. Without what a recipe
    needs to read later, the candidate is kept and says so: the result then closes as not known.
    """
    from app.outcome_packs.registry import recipes_for_action

    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for pack, recipe in recipes_for_action(action):
        ids: list[str] = []
        told = {"measured_by": (evidence or {}).get(recipe.source_system) or {}} if recipe.record_from_evidence else output or {}
        for path in recipe.record_id_fields:
            for source in (told, {} if recipe.record_from_evidence else params or {}):
                ids = _ids_at(source, path)
                if ids:
                    break
            if ids:
                break
        for record_id in ids:
            marker = (recipe.key, record_id)
            if marker in seen:
                continue
            seen.add(marker)
            out.append(
                {
                    "recipe_key": recipe.key,
                    "pack_id": pack.pack_id,
                    "system": recipe.source_system,
                    "record_type": recipe.record_type,
                    "record_id": record_id,
                    **({"tokens": {name: str(read_field(told, path) or "") for name, path in recipe.record_tokens.items()}}
                       if recipe.record_tokens else {}),
                    **({"read_connector_id": (evidence_connectors or {}).get(recipe.source_system)} if recipe.read_as_evidence else {}),
                }
            )
    return out


# --------------------------------------------------------------------------- windows + reads

def _now() -> datetime:
    return datetime.now(UTC)


def measurement_windows(actioned_at: datetime, now: datetime, recipe: VerificationRecipeConfig) -> dict[str, Any]:
    window_end = min(now, actioned_at + timedelta(days=recipe.measure_window_days))
    length = max(window_end - actioned_at, timedelta(days=1))
    baseline_start = actioned_at - length
    def fmt(prefix: str, value: datetime) -> dict[str, Any]:
        return {
            prefix: value.isoformat(),
            f"{prefix}_date": value.date().isoformat(),
            f"{prefix}_ms": int(value.timestamp() * 1000),
        }
    return {
        **fmt("window_start", actioned_at),
        **fmt("window_end", window_end),
        **fmt("baseline_start", baseline_start),
        **fmt("baseline_end", actioned_at),
    }


def _fill(value: Any, tokens: dict[str, Any]) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("{") and stripped.endswith("}") and stripped[1:-1] in tokens:
            return tokens[stripped[1:-1]]
        out = value
        for key, token in tokens.items():
            out = out.replace("{" + key + "}", str(token))
        return out
    if isinstance(value, list):
        return [_fill(v, tokens) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, tokens) for k, v in value.items()}
    return value


def read_params(recipe: VerificationRecipeConfig, record_id: str, windows: dict[str, Any], *, baseline: bool) -> dict[str, Any]:
    tokens = dict(windows)
    tokens["record_id"] = record_id
    if baseline:
        for name in ("", "_date", "_ms"):
            tokens[f"window_start{name}"] = windows[f"baseline_start{name}"]
            tokens[f"window_end{name}"] = windows[f"baseline_end{name}"]
    params = _fill(dict(recipe.read_params), tokens)
    if recipe.record_id_param:
        params[recipe.record_id_param] = record_id
    return params


def tool_reader(
    client: Any,
    org_id: str,
    settings: Any = None,
    *,
    environment_name: str,
    connector_id: str | None = None,
    provider_binding: dict[str, Any] | None = None,
) -> RecordReader:
    """Re-read records through the canonical catalog read path (audited, rate limited).

    Each read compiles its F1 read preflight first, as every caller without a ReAct
    turn must: invoke_tool refuses an F1 READ without a bound proof (PREFLIGHT_REQUIRED).
    A read the compiler blocks is a failed read, so the measurement stays undecided.

    The read runs in the environment (and, when recorded, on the connector) of the run
    that made the write, which ``originating_read_scope`` resolves (C02). It never
    falls back to another environment.
    """
    from dataclasses import replace

    from app.config import get_settings
    from app.services.sealed_read_execution import invoke_compiled_read
    from app.services.tool_types import ToolContext

    ctx = ToolContext(
        settings=settings or get_settings(),
        client=client,
        org_id=org_id,
        actor_id=MEASUREMENT_ACTOR,
        environment_name=environment_name,
        connector_id=connector_id,
    )

    def read(recipe: VerificationRecipeConfig, record_id: str, windows: dict[str, Any]) -> dict[str, Any]:
        expected = windows.get(READ_EXPECTED_SOURCE)
        if expected is not None:
            source = measurement_source(expected)
            if source is None or source["record_id"] != record_id or recipe.baseline_read:
                return {"current": None, "baseline": None}
            freshservice = recipe.read_action == "freshservice.tickets.get"
            from app.connectors.sdk.registry import get_public_partner_action
            sdk = get_public_partner_action(recipe.read_action) is not None
            bound = replace(ctx, connector_id=source["connector_id"], environment_name=source["environment"],
                            expected_measurement_source=source if freshservice else None,
                            expected_measurement_binding=provider_binding if freshservice else None)
            args = read_params(recipe, record_id, windows, baseline=False)
            current = invoke_compiled_read(bound, recipe.read_action, {**args, "connector_id": source["connector_id"]})
            if freshservice:
                # v1: the service-desk tool proves the source of the read it ran.
                observed = measurement_source(current.measurement_source)
            else:
                # v2 (A9, Core 7683610046): observed from the read that ran — its connector, that row's environment
                # and account, and the record id the provider returned.
                observed = observed_read_source(client, org_id, connector_id=current.connector_id,
                                                record_type=recipe.record_type,
                                                data=current.data) if current.success else None
                if sdk:
                    # An SDK handler must attest the actual provider account
                    # and record in the independently returned read, not
                    # merely echo the requested connector or auth success.
                    # The SDK read is not given the expected source.
                    if measurement_source(current.measurement_source) != observed:
                        observed = None
            if not current.success or current.connector_id != source["connector_id"] or observed != source:
                return {"current": None, "baseline": None}
            return {"current": current.data, "baseline": None, "measurement_source": observed}

        scope, expected_id, bound = ctx, connector_id, {}
        if recipe.read_as_evidence:
            expected_id = str(windows.get(READ_CONNECTOR) or "")
            if not expected_id or not _connector_usable(client, org_id, environment_name, expected_id):
                return {"current": None, "baseline": None}
            scope, bound = replace(ctx, connector_id=expected_id), {"connector_id": expected_id}
        if any(not windows.get(name) for name in recipe.record_tokens):
            return {"current": None, "baseline": None}
        current = invoke_compiled_read(scope, recipe.read_action, {**read_params(recipe, record_id, windows, baseline=False), **bound})
        # A scoped read must return from the same connector, not merely a
        # successful record with a matching ID. Apply this to both operands.
        if expected_id is not None and getattr(current, "connector_id", None) != expected_id:
            return {"current": None, "baseline": None}
        if recipe.key == "accounting-invoice-collection" and current.success:
            from app.services.accounting_payment_evidence import reconcile_scoped_invoice_read
            data = reconcile_scoped_invoice_read(client, org_id, ctx, current, record_id, windows, invoke_compiled_read)
            return {"current": data, "baseline": None}
        baseline = None
        if recipe.baseline_read:
            baseline = invoke_compiled_read(scope, recipe.read_action,
                                            {**read_params(recipe, record_id, windows, baseline=True), **bound})
            if expected_id is not None and getattr(baseline, "connector_id", None) != expected_id:
                return {"current": None, "baseline": None}
        return {
            "current": current.data if current.success else None,
            "baseline": (baseline.data if baseline.success else None) if baseline is not None else None,
        }

    # Bind observations as well as the provider read. The observation ledger
    # currently proves organization/entity, not connector or environment.
    # Injected test readers are explicit; the production reader must not
    # combine these unscoped operands with a scoped source result.
    read._requires_scoped_observations = True
    return read


# --------------------------------------------------------------------------- evaluation

@dataclass
class ContributionDecision:
    metric_key: str
    decision: str  # success | failure | undecided
    value: float | None = None
    baseline: float | None = None
    currency: str | None = None
    reason: str = ""
    effective_date: str | None = None


def _apply_org_definition(pred: PredicateConfig | None, semantics: dict[str, Any]) -> PredicateConfig | None:
    """Org-defined qualifying values replace a recipe's ``in`` lists (no code per org)."""
    values = semantics.get("qualifying_values")
    if pred is None or not isinstance(values, list) or not values:
        return pred
    wanted_field = semantics.get("qualifying_field")

    def rewrite(node: PredicateConfig) -> PredicateConfig:
        if node.all is not None:
            return node.model_copy(update={"all": [rewrite(child) for child in node.all]})
        if node.any is not None:
            return node.model_copy(update={"any": [rewrite(child) for child in node.any]})
        if node.op == "in" and (not wanted_field or node.field == wanted_field):
            return node.model_copy(update={"value": list(values)})
        return node

    return rewrite(pred)


def _direction_ok(direction: str, value: float, baseline: float) -> bool:
    if direction == "increase":
        return value > baseline
    if direction == "decrease":
        return value < baseline
    return True


def evaluate_contribution(
    contribution: RecipeContributionConfig,
    record: dict[str, Any],
    *,
    direction: str = "increase",
    semantics: dict[str, Any] | None = None,
    authority_action: str | None = None,
) -> ContributionDecision:
    from app.outcome_packs.monetary import currency_code, finite_number
    from app.services.objective_target_window import source_record_day

    semantics = semantics or {}
    when = _apply_org_definition(contribution.when, semantics)
    metric = contribution.metric_key
    if record.get("current") is None:
        return ContributionDecision(metric, "undecided", reason="source record could not be read")
    failed = contribution.fail_when is not None and evaluate_predicate(contribution.fail_when, record)
    if not failed and not evaluate_predicate(when, record):
        return ContributionDecision(metric, "undecided", reason="success condition not met yet")
    value = evaluate_value(contribution.value, record)
    baseline = evaluate_value(contribution.baseline, record)
    date_actions = contribution.effective_date_actions
    date_allowed = not date_actions or authority_action in date_actions
    day = (source_record_day(read_field(record, contribution.effective_date_field))
           if contribution.effective_date_field and date_allowed else None)
    if contribution.effective_date_field and not date_actions and day is None:
        return ContributionDecision(metric, "undecided", reason="source business date unavailable")
    currency = currency_code(read_field(record, contribution.currency_field)) if contribution.currency_field else None
    if contribution.currency_field and currency is None and (not failed or contribution.effective_date_field):
        return ContributionDecision(metric, "undecided", reason="source currency unavailable")
    if failed:
        # A source-declared loss need not contain an amount, but must not
        # manufacture positive credit or persist a nonfinite number.
        return ContributionDecision(metric, "failure", value if finite_number(value) else 0.0,
                                    baseline if finite_number(baseline) else 0.0, currency,
                                    reason="failure condition met", effective_date=str(day) if day else None)
    if not finite_number(value):
        return ContributionDecision(metric, "undecided", reason="the source record has no finite value for this metric")
    if not finite_number(baseline):
        return ContributionDecision(metric, "undecided", value=value, reason="no finite baseline measurement")
    compared = contribution.baseline.const is None
    if compared and not _direction_ok(direction, value, baseline):
        return ContributionDecision(metric, "failure", value, baseline, currency,
                                    reason="metric moved the wrong way", effective_date=str(day) if day else None)
    return ContributionDecision(metric, "success", value, baseline, currency,
                                effective_date=str(day) if day else None)


# --------------------------------------------------------------------------- ledger helpers

def _ledger(client: Any, org_id: str):
    return client.table(LEDGER).select("id, org_id, metadata, created_at").eq("org_id", org_id).eq(
        "outcome_event", PLAY_BUSINESS_RESULT_EVENT
    )


def _existing_decisions(client: Any, org_id: str, actioned_id: str) -> set[str]:
    rows = _ledger(client, org_id).eq("metadata->>verified_from_actioned_outcome_id", actioned_id).limit(500).execute().data or []
    return {str((r.get("metadata") or {}).get("decision_key") or "") for r in rows if isinstance(r, dict)}


def _claimed(client: Any, org_id: str, key: str) -> bool:
    rows = (
        _ledger(client, org_id)
        .eq("metadata->>claim_key", key)
        .eq("metadata->>verification_state", "VERIFIED SUCCESS")
        .eq("metadata->>counted_in_total", "true")
        .limit(1)
        .execute()
        .data
        or []
    )
    return bool(rows)


def _is_unique_violation(exc: Exception) -> bool:
    code = str(getattr(exc, "code", "") or "")
    return code == "23505" or "23505" in str(exc) or "duplicate key" in str(exc).lower()


def _emit_learning(client: Any, org_id: str, verified: dict[str, Any], *, success: bool,
                   actioned: dict[str, Any] | None = None, now: datetime | None = None) -> str:
    """Deliver from stored identity; the arguments cannot authorize or change a learned outcome."""
    from app.services.verified_play_learning import deliver_verified_play_learning

    try:
        return deliver_verified_play_learning(client, org_id, str(verified.get("id") or ""), delivered_at=now)
    except Exception as exc:  # noqa: BLE001 - recovery retries stored decisions, never the provider
        logger.warning("play_measurement_learning_pending org_id=%s error=%s", org_id, type(exc).__name__)
        return "pending"


# --------------------------------------------------------------------------- measurement

@dataclass
class MeasurementSummary:
    verified: int = 0
    assisted: int = 0
    failed: int = 0
    inconclusive: int = 0
    pending: int = 0
    errors: int = 0
    learning_pending: int = 0
    exceptions: list[dict[str, Any]] = field(default_factory=list)

    def merge(self, other: MeasurementSummary) -> None:
        self.verified += other.verified
        self.assisted += other.assisted
        self.failed += other.failed
        self.inconclusive += other.inconclusive
        self.pending += other.pending
        self.errors += other.errors
        self.learning_pending += other.learning_pending
        self.exceptions.extend(other.exceptions)

    def as_dict(self) -> dict[str, Any]:
        return {
            "verified": self.verified,
            "assisted": self.assisted,
            "failed": self.failed,
            "inconclusive": self.inconclusive,
            "pending": self.pending,
            "errors": self.errors,
            "learning_pending": self.learning_pending,
            "exceptions": self.exceptions[:50],
        }


def _write_decision(
    client: Any,
    org_id: str,
    actioned: dict[str, Any],
    candidate: dict[str, Any],
    recipe: VerificationRecipeConfig,
    decision: ContributionDecision,
    *,
    observed_at: str,
    summary: MeasurementSummary,
) -> None:
    from app.outcome_packs.registry import metric_definition
    from app.plays.verification import (
        SourceVerificationEvidence,
        record_source_verified_play_result,
    )

    actioned_id = str(actioned["id"])
    definition = metric_definition(decision.metric_key) or {}
    unit = str(definition.get("unit") or "count")
    system, rtype, rid = candidate["system"], candidate["record_type"], candidate["record_id"]
    ck = claim_key(decision.metric_key, system, rtype, rid)
    extra = {
        "claim_key": ck,
        "decision_key": f"{actioned_id}|{ck}",
        "recipe_key": recipe.key,
        "pack_id": candidate.get("pack_id"),
        "objective_id": candidate.get("objective_id"),
        "governed_receipt": candidate.get("governed_receipt"),
        "measurement_engine": "outcome_pack_recipe/v1",
        **({"business_effective_date": decision.effective_date} if decision.effective_date else {}),
        **({"measurement_source": candidate["measurement_source"]} if candidate.get("measurement_source") else {}),
    }
    evidence = SourceVerificationEvidence(
        system=system,
        record_type=rtype,
        record_id=rid,
        method=recipe.verification_method,
        observed_at=observed_at,
        baseline_value=decision.baseline,
        result_value=decision.value,
        outcome_type="business_metric",
        metric_key=decision.metric_key,
        unit=unit,
        currency=decision.currency if unit == "currency" else None,
        business_effective_date=decision.effective_date,
    )
    success = decision.decision == "success"
    if success and decision.metric_key in TARGET_GRADED_METRICS:
        # Frozen with the result, so replayed learning never reads a later-edited target.
        grade = objective_target_grade(client, org_id, candidate.get("objective_id"),
                                       decision.metric_key, decision.value, actioned=actioned)
        if grade:
            extra["objective_target_grade"] = grade
    # The vote becomes available at this measurement tick's own instant, not at wall-clock replay time.
    delivered = datetime.fromisoformat(observed_at)
    counted = success and not _claimed(client, org_id, ck)
    for attempt in range(2):
        try:
            row = record_source_verified_play_result(
                client,
                org_id=org_id,
                actioned_outcome_id=actioned_id,
                evidence=evidence,
                success=success,
                attribution_type=AttributionType.DIRECT if counted or not success else AttributionType.ASSISTED,
                attribution_weight=1.0 if counted or not success else 0.0,
                extra_metadata={**extra, "counted_in_total": bool(counted)},
            )
        except Exception as exc:
            if _is_unique_violation(exc) and counted and attempt == 0:
                # Another Play verified this record first: this result is assisted.
                counted = False
                continue
            if _is_unique_violation(exc):
                return  # already decided for this ACTIONED result (idempotent re-run)
            raise
        break
    if not success:
        summary.failed += 1
        summary.learning_pending += int(_emit_learning(client, org_id, row, success=False, actioned=actioned, now=delivered) == "pending")
    elif counted:
        summary.verified += 1
        summary.learning_pending += int(_emit_learning(client, org_id, row, success=True, actioned=actioned, now=delivered) == "pending")
    else:
        summary.assisted += 1


def measure_actioned_row(
    client: Any,
    org_id: str,
    row: dict[str, Any],
    *,
    reader: RecordReader,
    now: datetime | None = None,
    only_record: str | None = None,
) -> MeasurementSummary:
    """Measure one ACTIONED result against every recipe candidate it carries."""
    from app.outcome_packs.observation_operands import (
        observation_operands,
        recipe_uses_observations,
    )
    from app.outcome_packs.registry import get_recipe, metric_definition
    from app.plays.verification import record_inconclusive_play_result
    from app.services.cognitive_metrics import get_org_metric_semantics

    summary = MeasurementSummary()
    now = now or _now()
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    if str(meta.get("verification_state") or "") != "ACTIONED":
        return summary
    actioned_id = str(row.get("id") or "")
    actioned_at = parse_time(row.get("created_at") or meta.get("occurred_at"))
    candidates = [c for c in (meta.get("source_record_candidates") or []) if isinstance(c, dict)]
    if not actioned_id or actioned_at is None or not candidates:
        return summary
    decided = _existing_decisions(client, org_id, actioned_id)
    semantics_cache: dict[str, dict[str, Any]] = {}

    for candidate in candidates:
        candidate = {**candidate, "objective_id": meta.get("objective_id"),
                     "governed_receipt": meta.get("governed_receipt")}
        if only_record and record_key(candidate["system"], candidate["record_type"], candidate["record_id"]) != only_record:
            continue
        found = get_recipe(str(candidate.get("recipe_key") or ""))
        if found is None:
            summary.exceptions.append({"outcomeId": actioned_id, "kind": "recipe_missing", "message": str(candidate.get("recipe_key"))})
            continue
        _, recipe = found
        open_contributions = [
            c for c in recipe.contributions
            if f"{actioned_id}|{claim_key(c.metric_key, candidate['system'], candidate['record_type'], candidate['record_id'])}" not in decided
        ]
        if not open_contributions:
            continue
        earliest = actioned_at + timedelta(hours=recipe.measure_after_hours)
        deadline = earliest + timedelta(days=recipe.measure_window_days)
        if now < earliest:
            summary.pending += len(open_contributions)
            continue
        windows = {**measurement_windows(actioned_at, now, recipe), **(candidate.get("tokens") or {}),
                   READ_CONNECTOR: candidate.get("read_connector_id")}
        receipt = candidate.get("governed_receipt")
        expected = measurement_source(receipt.get("source")) if isinstance(receipt, dict) else None
        if expected is not None:
            windows[READ_EXPECTED_SOURCE] = expected
        try:
            if receipt and expected is None:
                record = {}  # Never fall back to the default connector for an unproved governed write.
            else:
                record = reader(recipe, str(candidate["record_id"]), windows)
        except Exception as exc:  # noqa: BLE001 — a failed read is retried next run
            summary.errors += 1
            summary.exceptions.append({"outcomeId": actioned_id, "kind": "read_failed", "message": str(exc)[:300]})
            continue
        if receipt:
            observed = measurement_source(record.get("measurement_source")) if isinstance(record, dict) else None
            if (expected is None or observed != expected or expected["record_id"] != str(candidate["record_id"])):
                # Keep pending while retrying unproven source, then close as inconclusive.
                record = {}
            else:
                candidate["measurement_source"] = observed
        uses_observations = recipe_uses_observations(recipe)
        observation_scope_unavailable = uses_observations and getattr(reader, "_requires_scoped_observations", False) is True
        if uses_observations and isinstance(record, dict) and not receipt and not observation_scope_unavailable:
            record = {
                **record,
                "observations": observation_operands(
                    client,
                    org_id,
                    system=str(candidate["system"]),
                    record_type=str(candidate["record_type"]),
                    record_id=str(candidate["record_id"]),
                    now=now,
                ),
            }
        observed_at = now.isoformat()
        for contribution in open_contributions:
            metric = contribution.metric_key
            if metric not in semantics_cache:
                semantics_cache[metric] = get_org_metric_semantics(client, org_id, metric)
            definition = metric_definition(metric) or {}
            if receipt and not candidate.get("measurement_source"):
                decision = ContributionDecision(metric, "undecided", reason="approved measurement source unavailable")
            elif observation_scope_unavailable:
                # Do not issue success or failure from organization-only
                # observations. Standard deadline handling records inconclusive.
                decision = ContributionDecision(metric, "undecided", reason="observation connector and workspace provenance unavailable")
            else:
                decision = evaluate_contribution(
                    contribution, record, direction=str(definition.get("direction") or "increase"),
                    semantics=semantics_cache[metric],
                    authority_action=receipt.get("action") if isinstance(receipt, dict) and candidate.get("measurement_source") else None,
                )
            # A reversed or zero Freshservice interval must not lower the Goal mean.
            # Leave it open for corrected evidence, then use the normal inconclusive deadline.
            if (recipe.key == "freshservice-ticket-resolution" and metric == "mttr"
                    and decision.decision == "success" and (decision.value is None or decision.value <= 0)):
                decision = ContributionDecision(metric, "undecided", reason="no positive ticket resolution interval")
            if decision.effective_date and decision.effective_date > now.astimezone(UTC).date().isoformat():
                decision = ContributionDecision(metric, "undecided", reason="source business date is after readback")
            if metric in {"cash_collected", "invoices_collected"} and decision.decision == "success":
                # An accounting read establishes allocation, not that a reminder
                # caused payment. Cross-provider approval/measurement receipts
                # require a separately qualified authority contract.
                decision = ContributionDecision(metric, "undecided", reason="cross-system collection attribution not qualified")
            if receipt and metric == "won_revenue" and decision.decision == "success":
                from app.outcome_packs.monetary import governed_won_revenue_valid
                if not governed_won_revenue_valid(
                    amount=decision.value, baseline=decision.baseline, currency=decision.currency,
                    business_date=decision.effective_date, actioned_at=actioned_at.isoformat(),
                    measured_at=observed_at, authority_action=receipt.get("action"),
                ):
                    decision = ContributionDecision(metric, "undecided", reason="positive post-action revenue evidence unavailable")
            if decision.decision in {"success", "failure"}:
                try:
                    _write_decision(client, org_id, row, candidate, recipe, decision,
                                    observed_at=observed_at, summary=summary)
                except Exception as exc:  # noqa: BLE001
                    summary.errors += 1
                    summary.exceptions.append({"outcomeId": actioned_id, "kind": "write_failed", "message": str(exc)[:300]})
            elif now >= deadline:
                ck = claim_key(metric, candidate["system"], candidate["record_type"], candidate["record_id"])
                try:
                    record_inconclusive_play_result(
                        client,
                        org_id=org_id,
                        actioned_outcome_id=actioned_id,
                        metric_key=metric,
                        reason=decision.reason,
                        observed_at=observed_at,
                        source_record=SourceRecordRef(candidate["system"], candidate["record_type"], candidate["record_id"]),
                        extra_metadata={"claim_key": ck, "decision_key": f"{actioned_id}|{ck}", "recipe_key": recipe.key,
                                        "counted_in_total": False, "measurement_engine": "outcome_pack_recipe/v1"},
                    )
                    summary.inconclusive += 1
                except Exception as exc:  # noqa: BLE001
                    if not _is_unique_violation(exc):
                        summary.errors += 1
            else:
                summary.pending += 1
                if decision.reason and decision.reason != "success condition not met yet":
                    summary.exceptions.append({"outcomeId": actioned_id, "kind": "evidence_gap", "message": f"{metric}: {decision.reason}"})
    return summary


def _actioned_rows(client: Any, *, org_id: str | None, since: datetime, limit: int, record: str | None = None,
                   rotate: bool = False, after_id: str | None = None) -> list[dict[str, Any]]:
    q = (
        client.table(LEDGER)
        .select("id, org_id, outcome_event, entity_type, entity_id, workflow_id, workflow_run_id, agent_id, connector_id, recommendation_id, metadata, created_at")
        .eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT)
        .eq("metadata->>verification_state", "ACTIONED")
        .gte("created_at", since.isoformat())
    )
    if org_id:
        q = q.eq("org_id", org_id)
    if record:
        q = q.contains("metadata", {"source_record_keys": [record]})
    if rotate and after_id:
        q = q.gt("id", after_id)
    return list(q.order("id" if rotate else "created_at", desc=False).limit(max(1, min(int(limit), 1000))).execute().data or [])


def _connector_usable(client: Any, org_id: str, environment: str, connector_id: str) -> bool:
    from app.connectors.constants import is_connector_usable

    rows = (
        client.table("connectors").select("id, status, deleted_at").eq("org_id", org_id)
        .eq("id", connector_id).eq("environment", environment).limit(2).execute().data or []
    )
    return len(rows) == 1 and rows[0].get("deleted_at") is None and is_connector_usable(rows[0].get("status"))


class MeasurementScopeUnavailable(ValueError):
    """The run that made a write, or its environment or connector, can't be proven."""


def originating_read_scope(client: Any, org_id: str, row: dict[str, Any]) -> tuple[str, str]:
    """Resolve the original live workspace and exact connector, never a fallback.

    A governed ACTIONED event may have a null display-level connector_id; its
    sealed receipt provides the canonical source. If both are present they
    must agree. Historical unbound rows cannot prove a measurement scope.
    """
    run_id = row.get("workflow_run_id")
    if not run_id or str(row.get("org_id") or "") != str(org_id):
        raise MeasurementScopeUnavailable("measurement requires the originating run")
    runs = (
        client.table("workflow_runs").select("environment, environment_id").eq("org_id", org_id).eq("id", run_id)
        .limit(2).execute().data or []
    )
    environment = runs[0].get("environment") if len(runs) == 1 else None
    environment_id = runs[0].get("environment_id") if len(runs) == 1 else None
    if not isinstance(environment, str) or not environment or environment != environment.strip() or not environment_id:
        raise MeasurementScopeUnavailable("originating run has no bound environment")
    workspaces = (
        client.table("environments").select("id").eq("org_id", org_id).eq("id", environment_id)
        .eq("name", environment).eq("is_active", True).limit(2).execute().data or []
    )
    if len(workspaces) != 1:
        raise MeasurementScopeUnavailable("originating environment is no longer active")
    connector_id = row.get("connector_id")
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    receipt = meta.get("governed_receipt")
    if receipt is not None:
        source = measurement_source(receipt.get("source")) if isinstance(receipt, dict) else None
        if not source or source["environment"] != environment or (connector_id and str(connector_id) != source["connector_id"]):
            raise MeasurementScopeUnavailable("originating receipt scope unavailable or inconsistent")
        connector_id = source["connector_id"]
    if not isinstance(connector_id, str) or not connector_id or connector_id != connector_id.strip():
        raise MeasurementScopeUnavailable("measurement requires the originating connector")
    if not _connector_usable(client, org_id, environment, connector_id):
        raise MeasurementScopeUnavailable("originating connector unavailable in its environment")
    return environment, connector_id


def _default_reader(
    client: Any, org_id: str, row: dict[str, Any], settings: Any, cache: dict[tuple[str, ...], RecordReader]
) -> RecordReader:
    environment, connector_id = originating_read_scope(client, org_id, row)
    meta = row.get("metadata") or {}
    receipt = meta.get("governed_receipt") or {}
    binding = None
    if meta.get("objective_id") and receipt.get("action") == "freshservice.tickets.update_status":
        runs = (client.table("workflow_runs").select("definition_snapshot").eq("org_id", org_id)
                .eq("id", row["workflow_run_id"]).limit(2).execute().data or [])
        definition = runs[0].get("definition_snapshot") if len(runs) == 1 else None
        binding = definition.get("_core_objective_binding") if isinstance(definition, dict) else None
        if isinstance(definition, dict) and "_core_objective_binding" not in definition:
            binding = definition.get("_core_ticket_measurement")
            if isinstance(binding, dict) and (
                binding.get("account") != receipt["source"]["account"]
                or (binding.get("scope") or {}).get("environment_id") != meta.get("objective_environment_id")
            ):
                raise MeasurementScopeUnavailable("measurement requires the approved ticket scope")
        if not isinstance(binding, dict) or binding.get("action") != receipt["action"]:
            raise MeasurementScopeUnavailable("measurement requires original sealed provider binding")
    key = (org_id, environment, connector_id or "", str(row["workflow_run_id"]) if binding else "")
    if key not in cache:
        kwargs = {"provider_binding": binding} if binding else {}
        cache[key] = tool_reader(client, org_id, settings, environment_name=environment, connector_id=connector_id, **kwargs)
    return cache[key]


def measure_record_now(
    client: Any,
    org_id: str,
    *,
    system: str,
    record_type: str | None = None,
    record_id: str,
    settings: Any = None,
    reader: RecordReader | None = None,
    now: datetime | None = None,
) -> int:
    """Re-measure ACTIONED results that reference one source record (webhook path). Never raises."""
    try:
        from app.outcome_packs.registry import verification_recipes

        now = now or _now()
        types = [record_type] if record_type else sorted({r.record_type for _, r in verification_recipes() if r.source_system == system})
        total = MeasurementSummary()
        readers: dict[tuple[str, ...], RecordReader] = {}
        for rtype in types:
            key = record_key(system, rtype, record_id)
            for row in _actioned_rows(client, org_id=org_id, since=now - timedelta(days=MAX_LOOKBACK_DAYS), limit=50, record=key):
                try:
                    row_reader = reader or _default_reader(client, org_id, row, settings, readers)
                    total.merge(measure_actioned_row(client, org_id, row, reader=row_reader, now=now, only_record=key))
                except Exception as exc:  # noqa: BLE001
                    total.errors += 1
                    logger.warning("play_measurement_row_failed outcome_id=%s err=%s", row.get("id"), exc)
        return total.verified
    except Exception as exc:  # noqa: BLE001
        logger.warning("play_measure_record_now_failed org_id=%s system=%s err=%s", org_id, system, exc)
        return 0


def recover_play_learning(client: Any, *, org_id: str | None, limit: int, now: datetime) -> dict[str, int]:
    """Bounded reconciliation of durable decisions only; never re-read a provider."""
    from app.services.verified_play_learning import deliver_verified_play_learning

    limit = max(1, min(int(limit), 1000))
    result = {"scanned": 0, "complete": 0, "pending": 0, "ineligible": 0, "errors": 0}
    previous = _cursor("learning", org_id)
    try:
        query = (client.table(LEDGER).select("id,org_id")
                 .eq("outcome_event", PLAY_BUSINESS_RESULT_EVENT)
                 .eq("metadata->>source_of_record_verified", "true")
                 .gte("created_at", (now - timedelta(days=MAX_LOOKBACK_DAYS)).isoformat()))
        if org_id:
            query = query.eq("org_id", org_id)
        if previous:
            query = query.gt("id", previous)
        rows = list(query.order("id", desc=False).limit(limit).execute().data or [])
    except Exception as exc:  # noqa: BLE001
        logger.warning("play_learning_scan_failed org_id=%s error=%s", org_id, type(exc).__name__)
        result["errors"] += 1
        return result
    result["scanned"] = len(rows)
    for row in rows:
        try:
            row_org, row_id = str(row.get("org_id") or ""), str(row.get("id") or "")
            if not row_org or not row_id or (org_id and row_org != org_id):
                raise ValueError("invalid learning scan scope")
            result[deliver_verified_play_learning(client, row_org, row_id, delivered_at=now)] += 1
        except Exception as exc:  # noqa: BLE001
            result["pending"] += 1
            result["errors"] += 1
            logger.warning("play_learning_recovery_pending org_id=%s error=%s", org_id, type(exc).__name__)
    _advance("learning", org_id, previous, rows, limit)
    return result


def measure_pending_play_results(
    client: Any,
    *,
    org_id: str | None = None,
    settings: Any = None,
    limit: int = 200,
    reader: RecordReader | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Scheduled job: measure every open ACTIONED result (all packs, all departments)."""
    now = now or _now()
    total = MeasurementSummary()
    limit = max(1, min(int(limit), 1000))
    previous = _cursor("measurement", org_id)
    try:
        rows = _actioned_rows(client, org_id=org_id, since=now - timedelta(days=MAX_LOOKBACK_DAYS),
                              limit=limit, rotate=True, after_id=previous)
    except Exception as exc:  # noqa: BLE001
        logger.warning("play_measurement_scan_failed org_id=%s err=%s", org_id, exc)
        return {**total.as_dict(), "scanned": 0, "measurement_scan_failed": True,
                "learning_delivery": recover_play_learning(client, org_id=org_id, limit=limit, now=now)}
    readers: dict[tuple[str, ...], RecordReader] = {}
    for row in rows:
        row_org = str(row.get("org_id") or "")
        if not row_org or (org_id and row_org != org_id):
            total.errors += 1
            continue
        try:
            row_reader = reader or _default_reader(client, row_org, row, settings, readers)
            total.merge(measure_actioned_row(client, row_org, row, reader=row_reader, now=now))
        except Exception as exc:  # noqa: BLE001
            total.errors += 1
            logger.warning("play_measurement_row_failed outcome_id=%s err=%s", row.get("id"), exc)
    _advance("measurement", org_id, previous, rows, limit)
    return {**total.as_dict(), "scanned": len(rows), "measurement_scan_failed": False,
            "learning_delivery": recover_play_learning(client, org_id=org_id, limit=limit, now=now)}

