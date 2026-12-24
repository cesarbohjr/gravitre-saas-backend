"""QA-only bridge to Supabase Auth. No account writes, invitations, or product credentials."""
from collections.abc import Callable
from dataclasses import dataclass
import re
from uuid import UUID

import httpx

from reviewer_access import ACCEPTANCE_ISSUER, ACCEPTANCE_ORIGIN, Binding, Denied, VerifiedActor

@dataclass(frozen=True)
class CurrentMembership:
    workspace: UUID
    subject: UUID
    active: bool
    role: str
    privileged: bool

class AcceptanceIdentity:
    def __init__(self, binding: Binding, publishable_key: str,
                 membership: Callable[[UUID, UUID], CurrentMembership | None],
                 *, transport=None):
        if not (binding.app_environment == "qa" and binding.synthetic_only is True
                and binding.auth_origin == binding.database_origin == ACCEPTANCE_ORIGIN
                and publishable_key.startswith("sb_publishable_")):
            raise Denied("Acceptance identity not configured")
        self.binding = binding
        self._read_membership = membership
        self._client = httpx.Client(transport=transport, timeout=5, trust_env=False,
                                   follow_redirects=False, headers={"apikey": publishable_key})

    def close(self):
        self._client.close()

    def actor(self, bearer: str) -> VerifiedActor:
        if not isinstance(bearer,str) or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+",bearer) or len(bearer)>8192:
            raise Denied("Acceptance session refused")
        try:
            response = self._client.get(ACCEPTANCE_ISSUER + "/user",
                                        headers={"Authorization": "Bearer " + bearer})
            if response.status_code != 200:
                raise Denied("Acceptance session refused")
            raw = response.json()
            if not isinstance(raw,dict) or raw.get("aud") != "authenticated" or raw.get("role") != "authenticated" or raw.get("is_anonymous") is not False:
                raise Denied("Acceptance session refused")
            subject = UUID(raw["id"])
            if subject != self.binding.reviewer:
                raise Denied("Acceptance session refused")
            row = self._read_membership(self.binding.workspace, subject)
            if (type(row) is not CurrentMembership or not row.active or row.workspace != self.binding.workspace
                or row.subject != subject or row.role != "viewer" or row.privileged is not False):
                raise Denied("Acceptance session refused")
            return VerifiedActor(ACCEPTANCE_ISSUER, subject, row.workspace, row.role, row.privileged)
        except Exception:
            # Fail closed and do not surface bearer, account data, or backend messages.
            raise Denied("Acceptance session refused") from None
