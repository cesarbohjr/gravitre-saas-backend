"""BE-11: Write audit events; no PII or query text in metadata."""
from __future__ import annotations

import asyncio
import contextvars
import logging
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from supabase import Client

from app.core.db import is_shared_service_client
from app.core.logging import user_id_ctx
from app.services.compliance_service import redact_metadata
from app.services.siem_export_service import build_siem_event, dispatch_siem_event, siem_should_forward

logger = logging.getLogger(__name__)

# Set while Gravitre is carrying something out by itself: a run's steps, a saved event, a schedule.
_BY_ITSELF: contextvars.ContextVar[bool] = contextvars.ContextVar("acting_by_itself", default=False)


@contextmanager
def by_itself() -> Iterator[None]:
    """Records made inside say Gravitre did it. The person named in them is who it was done for."""
    token = _BY_ITSELF.set(True)
    try:
        yield
    finally:
        _BY_ITSELF.reset(token)


def by_itself_from_here() -> None:
    """For the server's own tasks: what they and the ones they start record is Gravitre's doing. Requests are not among them."""
    _BY_ITSELF.set(True)


def _who_did_it(actor_id: Any) -> dict[str, str]:
    """A person's own request, or Gravitre for a person. Nothing when that isn't known."""
    if _BY_ITSELF.get() or str(actor_id).startswith("system"):
        return {"done_by": "gravitre", **({"done_for": str(actor_id)} if _is_uuid(actor_id) else {})}
    return {"done_by": "person"} if actor_id and user_id_ctx.get() == str(actor_id) else {}


_PII_MODE_CACHE: dict[str, tuple[str, float]] = {}
_PII_MODE_TTL_SECONDS = 300
# Workspaces with no audit export, and until when that is believed. Without it every audit record starts a thread and reads
# the workspace's settings to learn there is nothing to send. Only "no" is kept: an export that is on is read each time.
_NO_EXPORT_UNTIL: dict[str, float] = {}
_NO_EXPORT_SECONDS = 10
_export_changes = 0
_export_lock = threading.Lock()


def forget_audit_export(org_id: str | None) -> None:
    """A workspace's settings may have changed (None: any workspace's); its next record looks again.

    app/core/org_state_cache.py calls this, in every server process, whenever a workspace's saved state changes.
    """
    global _export_changes
    with _export_lock:
        _export_changes += 1  # So a lookup already under way doesn't put the old answer back.
        if org_id is None:
            _NO_EXPORT_UNTIL.clear()
        else:
            _NO_EXPORT_UNTIL.pop(str(org_id), None)


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (TypeError, ValueError):
        return False


def _get_org_pii_mode(client: Client, org_id: str) -> str:
    now = time.time()
    cached = _PII_MODE_CACHE.get(org_id)
    if cached and cached[1] > now:
        return cached[0]
    mode = "standard"
    try:
        row = client.table("organizations").select("settings").eq("id", org_id).limit(1).execute()
        if row.data:
            settings = row.data[0].get("settings") or {}
            if isinstance(settings, dict):
                enterprise = settings.get("enterprise")
                if isinstance(enterprise, dict):
                    compliance = enterprise.get("compliance")
                    if isinstance(compliance, dict):
                        configured = str(compliance.get("piiMode") or compliance.get("pii_mode") or "").strip().lower()
                        if configured in {"strict", "standard"}:
                            mode = configured
    except Exception as exc:  # noqa: BLE001
        logger.debug("audit_pii_mode_lookup_failed org_id=%s error=%s", org_id, exc)
    _PII_MODE_CACHE[org_id] = (mode, now + _PII_MODE_TTL_SECONDS)
    return mode


def _dispatch_siem_event(client: Client, org_id: str, action: str, resource_type: str, resource_id: str, metadata: dict[str, Any]) -> None:
    try:
        from app.config import get_settings
        from app.services.enterprise_secrets_service import resolve_siem_secret

        settings = get_settings()
        changes, asked = _export_changes, time.monotonic()
        row = client.table("organizations").select("settings").eq("id", org_id).limit(1).execute()
        if not row.data:
            return
        org_settings = row.data[0].get("settings") or {}
        if not isinstance(org_settings, dict):
            return
        enterprise = org_settings.get("enterprise")
        siem = enterprise.get("siem") if isinstance(enterprise, dict) else None
        if not isinstance(siem, dict) or not siem.get("enabled"):
            with _export_lock:
                if len(_NO_EXPORT_UNTIL) > 10_000:
                    _NO_EXPORT_UNTIL.clear()
                if changes == _export_changes:
                    _NO_EXPORT_UNTIL[str(org_id)] = asked + _NO_EXPORT_SECONDS
            return
        if not siem_should_forward(siem, action):
            return
        endpoint = str(siem.get("endpoint") or "").strip()
        secret = resolve_siem_secret(siem, settings)
        if not endpoint or not secret:
            return
        event = build_siem_event(
            org_id=org_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            metadata=metadata,
        )
        dispatch_siem_event(endpoint=endpoint, secret=secret, event=event)
    except Exception as exc:  # noqa: BLE001
        logger.warning("audit_siem_dispatch_failed org_id=%s action=%s error=%s", org_id, action, exc)


def _schedule_siem_dispatch(
    client: Client,
    org_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    metadata: dict[str, Any],
) -> None:
    if is_shared_service_client(client) and _NO_EXPORT_UNTIL.get(str(org_id), 0) > time.monotonic():
        return
    thread = threading.Thread(
        target=_dispatch_siem_event,
        args=(client, org_id, action, resource_type, resource_id, metadata),
        daemon=True,
    )
    thread.start()


def write_audit_event(
    client: Client,
    org_id: str,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: UUID | str,
    metadata: dict[str, Any] | None = None,
    *, delivery_id: str | None = None,
) -> bool:
    """Insert audit rows; acknowledge durable audit storage without raising."""
    metadata = {**_who_did_it(actor_id), **(metadata or {})}
    from app.services.speculative_execution import defer_if_speculative

    if defer_if_speculative(
        "audit.write_audit_event",
        write_audit_event,
        client,
        org_id,
        actor_id,
        action,
        resource_type,
        resource_id,
        metadata,
        **({"delivery_id": delivery_id} if delivery_id else {}),
    ):
        # Speculative (unconfirmed) voice run: the row lands only if adopted.
        return False
    resource_id_str = str(resource_id)
    pii_mode = _get_org_pii_mode(client, org_id)
    meta = redact_metadata(metadata or {}, mode=pii_mode)

    # audit_events.actor_id and resource_id are uuid NOT NULL (and actor_id FKs
    # auth.users). Never insert without both — omitting actor_id caused
    # dual_write_gap via null-constraint failures on oauth smoke / system actors.
    actor_uuid = str(actor_id).strip() if actor_id is not None and _is_uuid(actor_id) else None
    resource_uuid = resource_id_str if _is_uuid(resource_id_str) else None

    events_ok = False
    events_attempted = False
    logs_ok = False
    logs_created = False
    from app.core.durable_insert import insert_once
    if actor_uuid and resource_uuid:
        events_attempted = True
        events_row: dict[str, Any] = {
            "org_id": org_id,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_uuid,
            "actor_id": actor_uuid,
            "metadata": meta,
        }
        try:
            if delivery_id:
                events_row["id"] = delivery_id
                events_ok, _ = insert_once(client, "audit_events", events_row,
                    identity=("org_id", "action", "resource_type", "resource_id", "actor_id"))
            else:
                client.table("audit_events").insert(events_row).execute()
                events_ok = True
        except Exception as exc:  # noqa: BLE001
            logger.warning("audit_events insert failed action=%s: %s", action, exc)
    else:
        logger.warning(
            "audit_events skipped action=%s reason=non_uuid_actor_or_resource actor=%r resource=%r",
            action,
            actor_id,
            resource_id_str,
        )

    label = action.replace(".", " ").replace("_", " ").title()
    contract_row: dict[str, Any] = {
        "org_id": org_id,
        "action": action,
        "resource_type": resource_type,
        "details": meta,
    }
    if actor_uuid:
        contract_row["actor_id"] = actor_uuid
    if resource_uuid:
        contract_row["resource_id"] = resource_uuid

    legacy_row: dict[str, Any] = {
        "org_id": org_id,
        "action": action,
        "action_label": label,
        "actor": str(actor_id) if actor_id is not None else "",
        "resource": resource_id_str,
        "resource_type": resource_type,
        "details": meta,
    }

    for row in (contract_row, legacy_row):
        try:
            if delivery_id:
                row["id"] = delivery_id
                keys = tuple(key for key in ("org_id", "action", "resource_type", "actor_id", "resource_id", "actor", "resource") if key in row)
                logs_ok, logs_created = insert_once(client, "audit_logs", row, identity=keys)
                # An ambiguous acknowledgement or identity conflict is not a schema
                # mismatch. Retry this delivery, not a different row representation.
                if not logs_ok:
                    break
            else:
                client.table("audit_logs").insert(row).execute()
                logs_ok = logs_created = True
            break
        except Exception as exc:  # noqa: BLE001
            logger.debug("audit_logs insert attempt failed action=%s: %s", action, exc)

    if events_ok and not logs_ok:
        logger.warning(
            "audit_dual_write_gap org_id=%s action=%s events=ok logs=failed",
            org_id,
            action,
        )
    elif events_attempted and not events_ok and logs_ok:
        logger.warning(
            "audit_dual_write_gap org_id=%s action=%s events=failed logs=ok",
            org_id,
            action,
        )

    # Export only on the newly created canonical row for durable deliveries.
    # For legacy callers retain the existing best-effort export contract.
    if (logs_created if delivery_id else (events_ok or logs_ok)):
        try:
            _schedule_siem_dispatch(client, org_id, action, resource_type, resource_id_str, meta)
        except Exception as exc:  # noqa: BLE001 — optional export cannot undo durable audit storage
            logger.warning("audit_siem_schedule_failed action=%s error=%s", action, type(exc).__name__)
    # A persisted run may retry a partial dual-write; never checkpoint it
    # complete while an eligible audit_events row is still missing.
    return logs_ok and (not delivery_id or not events_attempted or events_ok)


_OFF_LOOP_WRITES: set["asyncio.Future[Any]"] = set()


def submit_audit_off_loop(write: Any, /, *args: Any, **kwargs: Any) -> None:
    """Run an audit write without blocking the event loop.

    ``write`` is ``write_audit_event`` (passed in so callers' module-level name,
    and any test patch of it, is the one used). On the event loop the blocking
    inserts run on the default executor and the caller does not wait for them;
    anywhere else this is a plain call. Like ``write_audit_event`` it never raises.
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is None:
        try:
            write(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            logger.debug("audit_write_failed error=%s", exc)
        return

    def _run() -> None:
        try:
            write(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            logger.debug("audit_write_failed error=%s", exc)

    # Same context as the caller (like asyncio.to_thread), so a speculative
    # voice run's scope still defers this write in the worker thread.
    ctx = contextvars.copy_context()
    future = loop.run_in_executor(None, ctx.run, _run)
    _OFF_LOOP_WRITES.add(future)
    future.add_done_callback(_OFF_LOOP_WRITES.discard)
