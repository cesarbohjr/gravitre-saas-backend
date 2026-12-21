"""Server-sourced ticket warnings. No provider dispatch or suggestion persistence."""
from __future__ import annotations

import hashlib
import json
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict, dataclass
from datetime import datetime
from math import isfinite
from typing import Any, Protocol

from app.config import Settings
from app.ml.intelligence_training import CATALOG_MODEL_NAMES
from app.ml.model_catalog import infer_catalog_capability
from app.ml.predictive_ops_models import SLA_FEATURE_KEYS
from app.ml.training_consent import training_disclosure, training_is_approved
from app.services.predictive_operations_engine import get_predictive_operations_engine

MODEL = "sla_breach_predictor"


@dataclass(frozen=True)
class TicketWindow:
    """Immutable source identity plus one as-of snapshot. History is oldest first."""

    org_id: str
    environment: str
    workspace_id: str
    ticket_id: str
    source_ref: str
    original_deadline_at: str
    decision_at: str
    model_id: str
    version: int
    snapshot: dict[str, Any]
    # Scoped queue, observation and resolution times from the bound training partition.
    history: tuple[tuple[int, str, str], ...]


class TicketSlot(Protocol):
    async def current(self) -> TicketWindow | None: ...
    async def saved(self) -> dict | None: ...
    async def save(self, decision: dict) -> None: ...


class TicketStore(Protocol):
    """Opt-in only. Serialize per original ticket across workers, commit before returning.

    Resolve active workspace, source, original deadline and current decision clock
    independently of snapshot data. An unbound or withdrawn ticket returns None.
    """

    def locked(self, org: str, environment: str, ticket: str) -> AbstractAsyncContextManager[TicketSlot]: ...


def warning_reason(remaining: float, high: bool, queue: int, peers: list[tuple[int, float]]) -> str | None:
    if remaining <= 0:
        return None
    if remaining <= 60:
        return "deadline"
    if high and len(peers) >= 10:
        nearest = sorted(peers, key=lambda p: abs(p[0] - queue))[:10]
        if min(duration for _, duration in nearest) > remaining + 10:
            return "early"
    return None


def _time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("missing timezone")
    return stamp


def _validate(w: TicketWindow, org: str, environment: str, ticket: str):
    row = w.snapshot
    if (w.org_id, w.environment, w.ticket_id) != (org, environment, ticket) or not w.workspace_id:
        return "workspace"
    if (not w.source_ref or not w.source_ref.strip() or row.get("source_ref") != w.source_ref
            or row.get("entity_id") != ticket or row.get("org_id") != org
            or row.get("workspace_id") != w.workspace_id or row.get("original_deadline_at") != w.original_deadline_at):
        return "source"
    if set(row) != {"org_id", "workspace_id", "entity_id", "source_ref", "observed_at", "original_deadline_at",
                    "synthetic", "features", "available_at"} or type(row["synthetic"]) is not bool:
        return "unexpected_field"
    now, at, deadline = map(_time, (w.decision_at, row["observed_at"], w.original_deadline_at))
    if deadline <= now:
        return "expired"
    if now != at:
        return "stale"
    features, times = row["features"], row["available_at"]
    if (not isinstance(features, dict) or not isinstance(times, dict) or set(features) != set(SLA_FEATURE_KEYS)
            or set(times) != set(features) or type(features["open_tickets"]) is not int
            or any(type(v) not in (int, float) or not isfinite(v) or v < 0 for v in features.values())):
        return "feature_schema"
    if any(_time(t) > at for t in times.values()):
        return "late_feature"
    peers = []
    previous = None
    for queue, opened, resolved in w.history:
        start, end = _time(opened), _time(resolved)
        if (type(queue) is not int or queue < 0 or not start < end < at
                or (previous is not None and start < previous)):
            return "history"
        peers.append((queue, (end - start).total_seconds() / 60))
        previous = start
    return (deadline - at).total_seconds() / 60, peers


async def _current_model(org: str, w: TicketWindow) -> bool:
    from app.ml.registry import get_model_registry

    models = await get_model_registry().list_models(org_id=org)
    current = [(str(m.id), m.deployed_version) for m in models
               if m.name == CATALOG_MODEL_NAMES[MODEL] and m.deployed_version]
    if any(m.org_id != org or m.status.value != "deployed" for m in models
           if m.name == CATALOG_MODEL_NAMES[MODEL] and m.deployed_version):
        return False
    return type(w.version) is int and w.version > 0 and current == [(w.model_id, w.version)]


async def evaluate_ticket(store: TicketStore, settings: Settings, org: str, environment: str, ticket: str) -> dict:
    if not await training_is_approved(org, MODEL, settings):
        return {"abstain": "consent"}
    async with store.locked(org, environment, ticket) as slot:
        w = await slot.current()
        if w is None:
            return {"abstain": "source"}
        try:
            checked = _validate(w, org, environment, ticket)
            if isinstance(checked, str):
                return {"abstain": checked}
            remaining, peers = checked
            consent = training_disclosure(MODEL)["scope_digest"]
            seal = hashlib.sha256(json.dumps([MODEL, consent, asdict(w)], allow_nan=False,
                                             sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        except (TypeError, ValueError, AttributeError, KeyError, OverflowError):
            return {"abstain": "invalid_source"}
        if not await _current_model(org, w):
            return {"abstain": "model_version"}
        saved = await slot.saved()
        if saved is not None and saved.get("seal") != seal:
            return {"abstain": "changed"}
        if saved is None:
            ref = {"model_id": w.model_id, "version": w.version}
            result = await infer_catalog_capability(org, MODEL, {"inputs": [w.snapshot["features"]]},
                                                    settings=settings, source="predictive_operations")
            predictions = result.get("predictions")
            trace = result.get("execution_evidence") or {}
            if (result.get("status") != "ok" or result.get("used_fallback") is not False
                    or result.get("registry_ref") != ref or result.get("advisory_only") is not True
                    or not trace.get("recorded") or not trace.get("trace_id")
                    or not isinstance(predictions, list) or len(predictions) != 1):
                return {"abstain": "inference"}
            card = predictions[0]
            risk = card.get("risk_score") if isinstance(card, dict) else None
            if (type(risk) not in (int, float) or not 0 <= risk <= 1 or card.get("status") != "ok"
                    or card.get("model") != MODEL or card.get("advisory_only") is not True):
                return {"abstain": "inference"}
            alerts = await get_predictive_operations_engine(settings).generate_early_warning_alerts(
                org, domains=["support"], persist_suggestions=False,
                precomputed={"support": {"predictions": {MODEL: card}}})
            reason = warning_reason(remaining, bool(alerts), w.snapshot["features"]["open_tickets"], peers)
            decision = {k: v for k, v in w.snapshot.items() if k not in {"features", "available_at"}}
            decision.update(seal=seal, consent=consent, registry=ref, model=MODEL, trace_id=trace["trace_id"],
                            advisory_only=True, risk=risk, model_warning=bool(alerts), reason=reason,
                            warning=reason is not None)
        else:
            decision = saved
        if await slot.current() != w or not await _current_model(org, w):
            return {"abstain": "changed"}
        if not await training_is_approved(org, MODEL, settings):
            return {"abstain": "consent"}
        if saved is None:
            await slot.save(decision)
        return {"decision": decision, "replay": saved is not None}
