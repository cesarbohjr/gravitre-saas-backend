"""Puts one piece of business news in the shared inbox of a workspace's owners and admins, once, and settles what it replaces."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def tell_owners(client: Any, org_id: str, *, id_for: Callable[[str], str], event_type: str, entity_type: str, entity_id: str,
                title: str, body: str, goal_id: str, has: dict[str, str] | None = None) -> tuple[int, int]:
    """``(told, settled)``. ``id_for`` gives a person's id for this news, so no server tells them twice. ``has``: people who already have
    a notice that says it, and that notice's id."""
    from app.services.notification_emitter import emit_notification
    from app.services.ops_notifications import org_member_user_ids

    ids = {id_for(user): user for user in org_member_user_ids(client, org_id, ["owner", "admin"]) if user not in (has or {})}
    if not ids and not has:
        return 0, 0
    known: set[str] = set()
    for i in range(0, len(ids), 100):
        found = client.table("notifications").select("id").eq("org_id", org_id).in_("id", list(ids)[i:i + 100]).execute().data or []
        known |= {str(r["id"]) for r in found}
    told = 0
    for nid, user in ids.items():
        if nid not in known and emit_notification(
                client, org_id=org_id, user_id=user, event_type=event_type, title=title, body=body,
                entity_ref={"entity_type": entity_type, "entity_id": entity_id, "result_url": f"/goals/{goal_id}"},
                channel_hints={"bell": True, "email": True, "slack": True},
                email_context={"kind": "notice", "cta_label": "Open the Goal"}, delivery_id=nid):
            told += 1
    return told, settle(client, org_id, entity_type, entity_id, keep={*ids, *(has or {}).values()})  # Earlier news about the same thing is replaced.


def settle(client: Any, org_id: str, entity_type: str, entity_id: str, *, keep: set[str] | None = None) -> int:
    """Nobody needs to look at it any more, on any device."""
    from app.services.notification_live_bus import tell

    unread = (client.table("notifications").select("id").eq("org_id", org_id).eq("entity_type", entity_type).eq("type", "system")
              .eq("entity_id", entity_id).eq("is_read", False).limit(1000).execute().data or [])
    old = [str(r["id"]) for r in unread if str(r["id"]) not in (keep or set())]
    settled = 0
    for i in range(0, len(old), 100):
        rows = (client.table("notifications").update({"is_read": True}).eq("org_id", org_id).in_("id", old[i:i + 100])
                .eq("is_read", False).execute().data or [])
        for row in rows:
            tell(org_id, str(row["user_id"]), str(row["id"]), "read")
        settled += len(rows)
    return settled
