"""DB-backed token bucket rate limiting for connectors (beta-scope)."""
from __future__ import annotations

from contextvars import ContextVar

from app.connectors.dispatch import connector_capacity

# A token the dispatch boundary already took for exactly one request (see
# ``admit_connector_request``). Consumed once by the matching enforce call.
_admitted: ContextVar[tuple[str, str, str, str] | None] = ContextVar("connector_admission", default=None)

class RateLimitError(Exception):
    """Raised when a connector is rate limited."""


def enforce_rate_limit(
    client,
    org_id: str,
    step_type: str,
    connector_type: str,
    connector_id: str,
) -> None:
    key = (str(org_id), step_type, connector_type, str(connector_id))
    if _admitted.get() == key:
        # Admitted before dispatch: this request's token is already spent.
        _admitted.set(None)
        return
    _consume(client, org_id, step_type, connector_type, connector_id)


def note_connector_admitted(org_id: str, step_type: str, connector_type: str, connector_id: str) -> None:
    """Record that the caller just took one request's token with ``enforce_rate_limit``.

    The dispatch boundary takes a write's token before its dispatch commits, so
    a decline is an ordinary refusal while nothing is committed or sent. The
    next matching ``enforce_rate_limit`` call (the executor's own) uses that
    token instead of taking a second: one token per provider request.
    """
    _admitted.set((str(org_id), step_type, connector_type, str(connector_id)))


# A governed clay.crm.sync admitted before its dispatch committed: (crm, crm connector id, count).
_crm_sync_admitted: ContextVar[tuple[str, str, int] | None] = ContextVar("crm_sync_admission", default=None)


def clear_connector_admission() -> None:
    """Drop an admission no request used (for example, the dispatch commit was refused)."""
    _admitted.set(None)
    _crm_sync_admitted.set(None)


def note_crm_sync_admitted(crm: str, crm_connector_id: str, count: int) -> None:
    _crm_sync_admitted.set((str(crm), str(crm_connector_id), int(count)))


def crm_sync_admission() -> tuple[str, str, int] | None:
    return _crm_sync_admitted.get()


def clear_crm_sync_admission() -> None:
    _crm_sync_admitted.set(None)


def _consume(client, org_id: str, step_type: str, connector_type: str, connector_id: str) -> None:
    capacity, refill = connector_capacity(connector_type)
    r = client.rpc(
        "consume_connector_token",
        {
            "p_org_id": org_id,
            "p_step_type": step_type,
            "p_connector_type": connector_type,
            "p_connector_id": connector_id,
            "p_capacity": capacity,
            "p_refill_per_sec": refill,
        },
    ).execute()
    allowed = r.data
    if isinstance(allowed, list) and allowed:
        allowed = allowed[0]
    if isinstance(allowed, dict) and allowed:
        allowed = next(iter(allowed.values()))
    if not bool(allowed):
        raise RateLimitError("Rate limit exceeded")


def enforce_mcp_rate_limit(client, org_id: str, server_id: str) -> None:
    """Atomic, server-scoped token bucket; never use connector IDs for MCP servers.

    Fail closed for missing RPC, schema mismatch, and database faults.
    """
    capacity, refill = connector_capacity("mcp")
    result = client.rpc(
        "consume_mcp_server_token",
        {
            "p_org_id": org_id,
            "p_server_id": server_id,
            "p_step_type": "mcp",
            "p_capacity": capacity,
            "p_refill_per_sec": refill,
        },
    ).execute()
    allowed = result.data
    if isinstance(allowed, list) and allowed:
        allowed = allowed[0]
    if isinstance(allowed, dict) and allowed:
        allowed = next(iter(allowed.values()))
    if not bool(allowed):
        raise RateLimitError("MCP server rate limit exceeded")
