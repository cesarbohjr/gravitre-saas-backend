"""Read-only identity boundary for a single synthetic checkpoint session."""
from hmac import compare_digest
import re
from uuid import UUID

from acceptance_auth import CurrentMembership
from reviewer_access import Denied

TOKEN = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


class ScopedReviewerReader:
    """Use the already pinned Acceptance requester; never accept caller-provided paths."""

    def __init__(self, request, read_rows, *, subject, workspace, anon, admin):
        self.subject = UUID(subject)
        self.workspace = UUID(workspace)
        if not anon or not admin or anon == admin:
            raise ValueError("bad fixture keys")
        self._anon = anon
        self._admin = admin
        self._request = request
        self._read_rows = read_rows

    def identity(self, bearer):
        if not isinstance(bearer, str) or len(bearer) > 8192 or not TOKEN.fullmatch(bearer):
            raise Denied("reserved identity refused")
        try:
            code, raw = self._request("GET", "/auth/v1/user", self._anon, bearer=bearer)
            if not (code == 200 and type(raw) is dict and raw.get("id") == str(self.subject)
                    and raw.get("aud") == "authenticated" and raw.get("role") == "authenticated"
                    and raw.get("is_anonymous") is False):
                raise Denied("reserved identity refused")
            # No raw account data, metadata, email or access token cross the boundary.
            return {field: raw[field] for field in ("id", "aud", "role", "is_anonymous")}
        except Exception:
            raise Denied("reserved identity refused") from None

    def membership(self, workspace, subject):
        if workspace != self.workspace or subject != self.subject:
            return None
        try:
            scoped = "eq." + str(self.subject)
            members = self._read_rows("organization_members", self._admin, user_id=scoped, select="org_id,role")
            profiles = self._read_rows("users", self._admin, auth_user_id=scoped, select="org_id,role,status")
            expected = {"org_id": str(self.workspace), "role": "viewer"}
            if members == [expected] and profiles == [{**expected, "status": "active"}]:
                return CurrentMembership(workspace, subject, True, "viewer", False)
        except Exception:
            pass
        return None



class ReservedIdentityReader(ScopedReviewerReader):
    """Legacy CI dummy: in addition to scope, pin one temporary fixture bearer."""

    def __init__(self, request, read_rows, *, subject, workspace, bearer, anon, admin):
        if not isinstance(bearer, str) or len(bearer) > 8192 or not TOKEN.fullmatch(bearer):
            raise ValueError("bad fixture bearer")
        super().__init__(request, read_rows, subject=subject, workspace=workspace,
                         anon=anon, admin=admin)
        self._bearer = bearer

    def identity(self, bearer):
        if (not isinstance(bearer, str) or len(bearer) != len(self._bearer)
                or not TOKEN.fullmatch(bearer) or not compare_digest(bearer, self._bearer)):
            raise Denied("reserved identity refused")
        return super().identity(bearer)
