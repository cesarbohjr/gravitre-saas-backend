"""Who sees teammates' email addresses.

Everyone in a workspace sees teammates' names, roles and titles. An email address goes only to its owner and to the
people who manage invitations (the ``team_roles`` permission: owners, admins, and any custom role given it). Every
endpoint that returns people asks here, so the rule holds in the data and not only on the page.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.auth.org_role_permissions import has_capability, membership_role

_EMAIL = re.compile(r"[A-Z0-9._%+'\-]{1,64}@[A-Z0-9.\-]{1,253}", re.IGNORECASE)
HIDDEN = "a teammate"


def manages_invitations(client: Any, org_id: str, user_id: str | None) -> bool:
    """The rule used for sending an invitation. Someone who isn't a member of this workspace doesn't pass."""
    if not org_id or not user_id:
        return False
    return has_capability(client, org_id, membership_role(client, org_id, user_id), "team_roles")


def visible_email(email: Any, *, person_id: Any, viewer_id: Any, manager: bool) -> str | None:
    if not email or not (manager or (viewer_id and str(person_id) == str(viewer_id))):
        return None
    return str(email)


def visible_name(name: Any, email: str | None) -> str | None:
    """Some identity providers send the address as the name. It is shown only where the address itself is."""
    text = str(name or "").strip()
    return text if text and (email or not _EMAIL.search(text)) else None


def _all(query: Any) -> list[dict[str, Any]]:
    """Every row, whatever the server's row limit per request is: a short page isn't taken as the last one."""
    rows: list[dict[str, Any]] = []
    last: list[dict[str, Any]] = []
    while True:
        batch = query().range(len(rows), len(rows) + 999).execute().data or []
        if not batch or batch == last:
            return rows
        rows += batch
        last = batch


def _teammate_emails(client: Any, org_id: str) -> frozenset[str]:
    """Emails of this workspace's members, plus people whose home workspace this is or was."""
    members = _all(
        lambda: client.table("organization_members").select("user_id").eq("org_id", org_id).order("user_id")
    )
    ids = [str(row["user_id"]) for row in members if row.get("user_id")]
    rows = _all(lambda: client.table("users").select("id, email").eq("org_id", org_id).order("id"))
    for start in range(0, len(ids), 200):
        some = ids[start : start + 200]
        rows += _all(lambda: client.table("users").select("id, email").in_("auth_user_id", some).order("id"))
    return frozenset(str(row["email"]).strip().lower() for row in rows if row.get("email"))


@dataclass(frozen=True)
class EmailFilter:
    """Takes teammates' emails out of stored records, such as audit events, before one viewer gets them.

    A customer's address in a record stays: the rule is about teammates.
    """

    manager: bool
    own: str = ""
    teammates: frozenset[str] = frozenset()

    @classmethod
    def for_viewer(cls, client: Any, org_id: str, user: dict[str, Any]) -> "EmailFilter":
        if manages_invitations(client, org_id, user.get("user_id")):
            return cls(manager=True)
        own = str(user.get("email") or "").strip().lower()
        return cls(manager=False, own=own, teammates=_teammate_emails(client, org_id) - {own})

    def clean(self, value: Any, *, every_address: bool = False) -> Any:
        """``every_address`` is for fields that only ever name a teammate, who may have left since."""
        if self.manager:
            return value
        if isinstance(value, dict):
            return {
                self.clean(key, every_address=every_address): self.clean(item, every_address=every_address)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self.clean(item, every_address=every_address) for item in value]
        if not isinstance(value, str) or "@" not in value:
            return value

        def hide(match: re.Match[str]) -> str:
            found = match.group(0).lower()
            if found == self.own or not (every_address or found in self.teammates):
                return match.group(0)
            return HIDDEN

        return _EMAIL.sub(hide, value)
