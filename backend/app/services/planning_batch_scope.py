"""Server-owned request for bounded source verification inside an admitted CRM read."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite
import re
import time
from typing import Any

_DEAL_ID = re.compile(r"[1-9][0-9]{0,29}")


@dataclass(frozen=True)
class PlanningBatchScope:
    organization: str
    actor: str
    environment: str
    workspace: str
    deadline: float

    def matches(self, ctx: Any) -> bool:
        return (
            bool(self.organization and self.actor and self.environment and self.workspace)
            and ctx.org_id == self.organization
            and ctx.actor_id == self.actor
            and ctx.environment_name == self.environment
            and ctx.planning_environment_id == self.workspace
            and isfinite(self.deadline) and time.monotonic() < self.deadline
        )


def collect_deal_planning_batch(
    *, ctx: Any, page: Any, limit: int, resolved_connector: str,
    requested_connector: str | None,
    active_workspace: Callable[[], str | None],
    fetch: Callable[[tuple[str, ...]], dict[str, Any] | None],
) -> dict[str, Any] | None:
    """Only verify exact IDs from this same admitted, complete source list."""
    scope = getattr(ctx, "planning_batch_scope", None)
    if (not isinstance(scope, PlanningBatchScope) or not scope.matches(ctx)
            or not resolved_connector or requested_connector not in (None, resolved_connector)
            or type(limit) is not int or not 1 <= limit <= 100 or not isinstance(page, dict)):
        return None
    info, rows = page.get("coverage"), page.get("results")
    # Do not reinterpret incomplete, capped or ambiguous pages.
    if (not isinstance(rows,list) or not 0 < len(rows) < limit or not isinstance(info,dict)
            or info.get("complete") is not True or type(info.get("returned")) is not int
            or info.get("returned") != len(rows) or page.get("paging") not in (None,{})
            or any(page.get(key) not in (None,False,"")
                   for key in ("next","nextCursor","next_cursor","has_more","hasMore","truncated"))):
        return None
    ids = tuple(row.get("id") if isinstance(row,dict) else None for row in rows)
    if not all(isinstance(key,str) and _DEAL_ID.fullmatch(key) for key in ids) or len(set(ids)) != len(ids):
        return None
    if active_workspace() != scope.workspace or not scope.matches(ctx):
        return None
    result = fetch(ids)
    if not scope.matches(ctx) or active_workspace() != scope.workspace:
        return None
    if (not isinstance(result,dict) or result.keys() != set(ids)
            or any(not isinstance(row,dict) or row.get("record_id") != key
                   or row.get("record_type") != "deal" for key, row in result.items())):
        return None
    return {key:result[key] for key in ids}


def admit_planning_request(
    scope: PlanningBatchScope, ctx: Any, *, active_workspace: Callable[[], str | None],
    debit: Callable[[], None], rate_denied: type[Exception], retry_interval: float,
) -> float:
    """Debit immediately before one request, waiting only for existing refill."""
    # Retries here concern local admission only; no provider request is retried.
    for attempt in range(3):
        if not scope.matches(ctx) or active_workspace() != scope.workspace or not scope.matches(ctx):
            return 0.0
        try:
            debit()
        except rate_denied:
            remaining = scope.deadline - time.monotonic()
            if attempt == 2 or not 0 < retry_interval < remaining:
                return 0.0
            time.sleep(retry_interval)
        else:
            return max(0.0,scope.deadline-time.monotonic()) if scope.matches(ctx) else 0.0
    return 0.0
