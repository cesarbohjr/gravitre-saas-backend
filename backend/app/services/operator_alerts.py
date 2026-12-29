"""Tell the person who runs the platform, by email and in their notifications, about what only they can settle, so nobody has to be looking at the admin page.

Each problem is emailed once, and again while it stays open. The email holds IDs and counts, never customer content.
If it can't be sent, nothing is marked as told and the next check tries again.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.config import Settings
from app.core.logging import get_logger
from app.workers.workflow_queue import parse_workflow_run_job, waiting_runs

logger = get_logger(__name__)

SLOW_AFTER_SECONDS = 900
_NEVER_AGAIN = 24 * 365
_NEWEST = 1000  # Newest first, so what nobody has seen yet can't be crowded out by what is still open.


@dataclass(frozen=True)
class Problem:
    key: str
    what: str
    again_after_hours: int = 24


def operator_addresses(settings: Settings) -> list[str]:
    return [one.strip() for one in (settings.operator_alert_email or "").split(",") if one.strip()]


def _billing(client: Any) -> list[Problem]:
    rows = (client.table("billing_safety_alerts").select("id,kind,org_id").is_("resolved_at", "null")
            .order("last_seen_at", desc=True).limit(_NEWEST).execute().data or [])
    return [Problem(f"billing:{row['id']}", f"Billing alert: {row['kind'].replace('_', ' ')} (workspace {row['org_id'] or 'unknown'})")
            for row in rows]


def _run_charges(client: Any) -> list[Problem]:
    rows = (client.table("run_charge_reversals").select("run_id,org_id,outcome").in_("outcome", ["refund_due", "held"])
            .is_("settled_at", "null").order("created_at", desc=True).limit(_NEWEST).execute().data or [])
    why = {"refund_due": "may need a refund: it never started", "held": "is held: it isn't clear whether it started"}
    return [Problem(f"run_charge:{row['run_id']}", f"The charge for run {row['run_id']} {why[row['outcome']]} (workspace {row['org_id']})")
            for row in rows]


def _queue(_client: Any) -> list[Problem]:
    queue = asyncio.run(waiting_runs())
    if queue is None:
        return []
    found = []
    if queue["given_up"]:
        job = parse_workflow_run_job(queue["last_given_up"] or "")
        last = job.run_id if job else hashlib.sha256((queue["last_given_up"] or "").encode()).hexdigest()[:16]
        found.append(Problem(f"queue_given_up:{last}",
                             f"{queue['given_up']} queued run(s) were given up after repeated failures, the last one {last}", _NEVER_AGAIN))
    if queue["oldest_seconds"] > SLOW_AFTER_SECONDS:
        found.append(Problem("queue_slow", f"{queue['waiting']} run(s) are waiting, the longest for {queue['oldest_seconds'] // 60} minutes", 1))
    return found


def open_problems(client: Any) -> list[Problem]:
    found: list[Problem] = []
    for name, read in {"billing alerts": _billing, "run charges": _run_charges, "the run queue": _queue}.items():
        try:
            found += read(client)
        except Exception as exc:  # noqa: BLE001 - not being able to look is a problem to report, not a reason to stop
            logger.warning("operator_alerts_unreadable source=%s error=%s", name, type(exc).__name__)
            found.append(Problem(f"unreadable:{name}", f"Couldn't read {name}, so problems there may be going unseen", 1))
    return found


def _note(client: Any, keys: list[str], change: dict[str, str]) -> None:
    for start in range(0, len(keys), 50):  # They go into the address of the request, which can't be too long.
        client.table("operator_notices").update(change).in_("key", keys[start:start + 50]).execute()


def tell_the_operator(client: Any, settings: Settings) -> int:
    """Email what is open and not yet told, then show it in their notifications. Returns how many problems the email covered."""
    looked_at = datetime.now(timezone.utc)
    problems = {problem.key: problem for problem in open_problems(client)}
    try:
        return _email(client, settings, problems)
    finally:
        try:
            from app.services.operator_bell import ring_the_operators

            sources = Counter(key.split(":")[0] for key in problems)
            whole = "unreadable" not in sources and max(sources.values(), default=0) < _NEWEST
            ring_the_operators(client, {key: problem.what for key, problem in problems.items()}, whole, looked_at)
        except Exception as exc:  # noqa: BLE001 - the email is what must not be missed
            logger.warning("operator_bell_failed error=%s", type(exc).__name__)


def _email(client: Any, settings: Settings, problems: dict[str, Problem]) -> int:
    from app.services.notification_email_service import _app_base_url, _send_email

    if not problems:
        return 0
    addresses = operator_addresses(settings)
    if not addresses:
        logger.error("operator_alerts_have_no_address open=%s", len(problems))
        return 0
    claimed = client.rpc("claim_operator_notices", {
        "p_keys": list(problems), "p_again_after_hours": [problem.again_after_hours for problem in problems.values()]}).execute().data or []
    due = [problems[key] for key in claimed]
    if not due:
        return 0
    subject = f"Gravitre: {len(due)} thing{'s' if len(due) > 1 else ''} need{'' if len(due) > 1 else 's'} you"
    body = ("<p>These are open now:</p><ul>" + "".join(f"<li>{html.escape(problem.what)}</li>" for problem in due[:50]) + "</ul>"
            + (f"<p>And {len(due) - 50} more.</p>" if len(due) > 50 else "")
            + f'<p><a href="{html.escape(_app_base_url(settings), quote=True)}/admin/commercial">Open the admin page</a></p>'
            + "<p>You get this again while something stays open. Nothing here has moved money or run anything again.</p>")
    sent = [_send_email(settings, to_addr=address, subject=subject, html_body=body) for address in addresses]
    keys = [problem.key for problem in due]
    if not any(sent):
        logger.error("operator_alert_email_not_sent problems=%s", len(due))
        _note(client, keys, {"claimed_at": "1970-01-01T00:00:00+00:00"})
        return 0
    _note(client, keys, {"told_at": "now()"})
    logger.info("operator_alert_email_sent problems=%s addresses=%s", len(due), sum(sent))
    return len(due)
