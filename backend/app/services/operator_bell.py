"""What only the platform's own people can settle, in their notifications, besides the email (operator_alerts.py).

The same path as every other notification, so it shows, is read and is dismissed the same on all their devices. One notice per
problem and person each time it opens, under an ID made from those. It becomes read when settled, and is deleted with the person's role.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.core.logging import get_logger

logger = get_logger(__name__)
KIND, SETTLED = "operator_problem", "operator_problem_settled"
_MOST = 50  # More than this is no use in a list; the admin page has them all.
_FIRST = ("unreadable:", "queue", "run_charge:")  # So that many billing alerts can't crowd these out.
_NOT_YET = timedelta(minutes=1)  # Another server may have rung for what this one didn't see yet.


def _problem(key: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"gravitre:operator:{key}"))


def _listed(problems: Mapping[str, str]) -> dict[str, str]:
    order = sorted(problems, key=lambda key: next((n for n, start in enumerate(_FIRST) if key.startswith(start)), len(_FIRST)))
    more = {"more_than_listed": f"More than {_MOST} things are open. The admin page has them all."} if len(order) > _MOST else {}
    return {**more, **{key: problems[key] for key in order[:_MOST]}}


def _tell(rows: list[dict[str, Any]], what: str) -> None:
    from app.services.notification_live_bus import tell

    for row in rows:
        tell(str(row["org_id"]), str(row["user_id"]), str(row["id"]), what)


def _former(client: Any, admins: set[str]) -> None:
    asking = client.table("notifications").select("id,org_id,user_id").in_("entity_type", [KIND, SETTLED])
    if admins:
        asking = asking.not_.in_("user_id", sorted(admins))
    rows = asking.limit(500).execute().data or []
    for start in range(0, len(rows), 50):
        some = rows[start:start + 50]
        client.table("notifications").delete().in_("id", [row["id"] for row in some]).execute()
        _tell(some, "deleted")


def _one_person(client: Any, person: str, problems: Mapping[str, str], whole: bool, looked_at: datetime) -> int:
    from app.services.notification_emitter import emit_notification
    from app.services.org_membership import list_member_org_ids, load_user_primary_org_id, pick_default_org_id

    def mine(kind: str) -> Any:
        return client.table("notifications").select("id,org_id,user_id,entity_id,is_read,created_at").eq("user_id", person).eq("entity_type", kind)

    asking = mine(KIND).order("created_at", desc=True).limit(1000).execute().data or []
    wanted = {_problem(key): what for key, what in _listed(problems).items()}
    if whole:
        still = {_problem(key) for key in (*problems, *_listed(problems))}
        over = [row for row in asking if str(row["entity_id"]) not in still
                and datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00")) < looked_at - _NOT_YET]
        for start in range(0, len(over), 50):
            some = over[start:start + 50]  # Also those read or dismissed: if it opens again, it is news again.
            client.table("notifications").update({"entity_type": SETTLED, "is_read": True}).in_("id", [row["id"] for row in some]).execute()
            _tell([row for row in some if not row["is_read"]], "read")
    missing = {one: what for one, what in wanted.items() if one not in {str(row["entity_id"]) for row in asking}}
    if not missing:
        return 0
    # Their own workspace, where their bell is. The notice is theirs alone.
    org = pick_default_org_id(list_member_org_ids(client, person), primary_org_id=load_user_primary_org_id(client, person))
    if not org:
        return 0
    new = 0
    for one, what in missing.items():
        # Named after the last time it was settled, so two servers make the same ID, and a deleted older one changes nothing.
        last = mine(SETTLED).eq("entity_id", one).order("created_at", desc=True).limit(1).execute().data or []
        rung = emit_notification(client, org_id=org, user_id=person, event_type="system", title="Something needs you", body=what,
                                 entity_ref={"entity_type": KIND, "entity_id": one, "result_url": "/admin/commercial"},
                                 channel_hints={"bell": True, "email": False, "slack": False},
                                 delivery_id=str(uuid5(NAMESPACE_URL, f"gravitre:operator:{one}:{person}:{last[0]['id'] if last else 'first'}")))
        if not rung:
            logger.warning("operator_notice_not_saved problem=%s", one)
        new += bool(rung)
    return new


def ring_the_operators(client: Any, problems: Mapping[str, str], whole: bool, looked_at: datetime) -> int:
    """``problems`` is what was open at ``looked_at``, by key. Unless that is the ``whole`` of it, nothing is taken for settled.
    Returns how many are new."""
    admins = {str(row["user_id"]) for row in client.table("platform_admins").select("user_id").execute().data or [] if row.get("user_id")}
    _former(client, admins)
    new = 0
    for person in sorted(admins):
        try:
            new += _one_person(client, person, problems, whole, looked_at)
        except Exception as exc:  # noqa: BLE001 - the others still hear of it, and this one at the next check
            logger.warning("operator_not_rung error=%s", type(exc).__name__)
    return new
