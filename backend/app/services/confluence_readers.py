"""Who in this workspace may read a Confluence page, by Confluence's own permissions.

A person here is matched to one there by email: confirmed here, and shown to us there. Someone it can't match is kept out, so
without an answer a limited page is for owners and admins only, as is every restricted document here.
"""
from __future__ import annotations

from typing import Any

from app.connectors import confluence as there

# A connection's setting: an open page too is only for those who can see its space there. Otherwise it's shared with the workspace.
AS_IN_CONFLUENCE = "confluence_readers_only"
OWNERS_AND_ADMINS: tuple[str, ...] = ()
NOT_THEIRS = "That page wasn't found in Confluence, or it isn't open to the person asking."


def live_readers(ctx: Any, connector: dict[str, Any], token: str, cloud_id: str) -> Any:
    """For pages read there and then through the workspace's connection, which may see more than the person asking: whether that
    person may read one. Limited pages are kept from anyone who can't be told."""
    config = connector.get("config") if isinstance(connector.get("config"), dict) else {}
    readers = ConfluenceReaders(ctx.client, ctx.org_id, token, cloud_id, as_there=config.get(AS_IN_CONFLUENCE) is True)
    return lambda page_id: readers.may_read(str(page_id), ctx.actor_id)


class ConfluenceReaders:
    """For one sync or one request, not to be kept. ``of`` says for whom a page is: None, everyone in the workspace; otherwise
    their ids here, besides owners and admins. It raises when Confluence doesn't say whether a page is limited;
    with ``keep_waiting`` also when it can't say just now who may read one that is, where being wrong about it would last."""

    def __init__(
        self, client: Any, org_id: str, token: str, cloud_id: str, *, as_there: bool = False, pages: list[dict[str, Any]] | None = None,
        errors: list[str] | None = None, keep_waiting: bool = False,
    ) -> None:
        self.client, self.org_id, self.token, self.cloud_id = client, org_id, token, cloud_id
        self.keep_waiting = keep_waiting
        self.as_there, self.errors = as_there, errors if errors is not None else []
        self._limits = there.view_limits(token, cloud_id, pages or [])
        self._spaces = {page["id"]: page["space_id"] for page in pages or [] if page.get("space_id")}
        self._found: dict[Any, tuple[str, ...]] = {}
        self._groups: dict[str, list[dict[str, Any]]] = {}
        self._emails: dict[str, str] = {}

    def of(self, page_id: str) -> tuple[str, ...] | None:
        limits = self._limits(page_id)
        if not limits and not self.as_there:
            return None
        if None in limits:
            return OWNERS_AND_ADMINS
        # Pages with the same limits above them, in one space, are for the same people.
        space = None
        try:
            space = self._space(page_id) if self.as_there else None
            same = (space, *(here for here, _ in limits))
            if same not in self._found:
                self._found[same] = self._readers(page_id, [who for _, who in limits] or [there.space_readers(self.token, self.cloud_id, space)])
            return self._found[same]
        except Exception as exc:  # noqa: BLE001 - it is known to be for some people only
            if self.keep_waiting and (not isinstance(exc, there.ConfluenceAPIError) or there.may_answer_later(exc)):
                raise there.ConfluenceAPIError(f"who may view page {page_id}: no answer now", status_code=503) from exc
            self._found[(space, *(here for here, _ in limits))] = OWNERS_AND_ADMINS
            self.errors.append(f"page {page_id}, which people may view it: {exc if isinstance(exc, there.ConfluenceAPIError) else type(exc).__name__}")
            return OWNERS_AND_ADMINS

    def is_open(self, page_id: str) -> bool:
        """For everyone in the workspace."""
        return not self.as_there and not self._limits(page_id)

    def may_read(self, page_id: str, user_id: str | None) -> bool:
        """For one person here, who may be an owner or admin. Without an answer: no."""
        if not (page_id.isascii() and page_id.isdigit()):
            return False  # It goes into an address as it is, which could then name another page than the one asked about.
        try:
            readers = self.of(page_id)
        except there.ConfluenceAPIError:
            readers = OWNERS_AND_ADMINS
        return readers is None or str(user_id) in readers or self._is_admin(user_id)

    def _is_admin(self, user_id: str | None) -> bool:
        from app.rag.access import _uuid

        if not (person := _uuid(user_id)):
            return False
        rows = self.client.table("organization_members").select("role").eq("org_id", self.org_id).eq("user_id", person).limit(1).execute().data or []
        return bool(rows) and str(rows[0].get("role") or "").lower() in ("owner", "admin")

    def _space(self, page_id: str) -> str:
        if page_id not in self._spaces:
            self._spaces[page_id] = str(there.get_page(self.token, self.cloud_id, page_id)["spaceId"])
        return self._spaces[page_id]

    def _readers(self, page_id: str, limits: list[Any]) -> tuple[str, ...]:
        """Named by every one of these limits, known here, and let in by Confluence itself, which also counts the space and the site."""
        allowed: set[str] | None = None
        for people, groups in limits:
            named = list(people)
            for group in groups:
                named += self._members(str(group.get("id") or ""))
            accounts = set()
            for person in named:
                if account_id := str(person.get("accountId") or ""):
                    accounts.add(account_id)
                    if person.get("email"):
                        self._emails[account_id] = str(person["email"]).strip().lower()
            allowed = accounts if allowed is None else allowed & accounts
        emails = {one: email for one in allowed or () if (email := self._email(one))}
        here = self._people(sorted(set(emails.values())))
        return tuple(sorted({
            here[email] for one, email in emails.items() if email in here and there.may_read_content(self.token, self.cloud_id, page_id, one)
        }))

    def _members(self, group_id: str) -> list[dict[str, Any]]:
        if group_id not in self._groups:
            self._groups[group_id] = there.group_members(self.token, self.cloud_id, group_id)
        return self._groups[group_id]

    def _email(self, account_id: str) -> str:
        """Empty when that person keeps it to themselves."""
        if account_id not in self._emails:
            try:
                self._emails[account_id] = str(there.account(self.token, self.cloud_id, account_id).get("email") or "").strip().lower()
            except there.ConfluenceAPIError as exc:  # Only this person is kept out.
                if self.keep_waiting and there.may_answer_later(exc):
                    raise
                self._emails[account_id] = ""
                self.errors.append(f"someone who may view a limited page: {exc}")
        return self._emails[account_id]

    def _people(self, emails: list[str]) -> dict[str, str]:
        if not emails:
            return {}
        rows = self.client.rpc("members_by_confirmed_email", {"p_org_id": str(self.org_id), "p_emails": emails}).execute().data or []
        return {str(row["email"]): str(row["user_id"]) for row in rows}
