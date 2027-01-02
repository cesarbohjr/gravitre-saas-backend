"""Who may find a document. The only place in the server that decides it.

A source is Workspace shared, or restricted to an agent or department: owners and admins, and the people of the
department or agent it is assigned to, or those a sync named because the source app lets them in. The rule itself is one database function (restricted_rag_sources_for, migration
20261230150000, and 20261230260000 for the names). It follows the department memberships and assignments that seat_context uses. seat_context isn't called:
it keeps its answer for 30 seconds and takes four reads, and removed access has to count at once.

Every document search asks document_reader for the person who will see the result. Nobody, an unknown person or a failed
read all mean shared documents only. Choosing an agent narrows a search and never decides who may read.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status

from app.core.logging import get_logger

logger = get_logger(__name__)

WORKSPACE = "workspace"
ASSIGNED_SOURCE = "rag_source"  # The source_type of a document source in agent_knowledge_assignments.


@dataclass(frozen=True)
class DocumentReader:
    """What one person may read, for one search or page. Not to be kept for the next one."""

    readable: tuple[str, ...] = ()  # Restricted sources this person may use.
    everything: bool = False  # An owner or admin.
    version: str | None = None  # Changes with any source's access. None: unknown, so nothing may be cached.

    def may_read(self, source: dict[str, Any] | None) -> bool:
        """source needs its id and access. A row without them is not shown."""
        if not source:
            return False
        return source.get("access") == WORKSPACE or self.everything or str(source.get("id") or "") in self.readable

    @property
    def cache_parts(self) -> tuple[str, ...]:
        """A result kept under these is found again only by someone who may read exactly the same, with nothing changed since."""
        return ("access", str(self.version), *self.readable)


SHARED_ONLY = DocumentReader()

# These ids travel in the address of a read, which has a limited length. Past it the whole search would fail.
MOST_IN_AN_ADDRESS = 150


def _uuid(value: Any) -> str | None:
    try:
        return str(UUID(str(value).strip()))
    except ValueError:
        return None


def document_source_id(client: Any, org_id: str, value: Any) -> str:
    """The id of one of this workspace's document sources, as it is stored. An assignment that names nothing restricts nothing, so it
    is refused."""
    wanted = _uuid(value)
    if wanted is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose one of this workspace's document sources.")
    found = (client.table("rag_sources").select("id").eq("org_id", org_id).eq("id", wanted).is_("deleted_at", "null").limit(1).execute().data or [])
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found")
    return wanted


def document_reader(client: Any, org_id: str, user_id: str | None) -> DocumentReader:
    """One read. user_id is the person the result is for, never the agent or a value the caller sent about somebody else."""
    try:
        got = client.rpc("rag_reader", {"p_org_id": str(org_id), "p_user_id": _uuid(user_id)}).execute().data
        return DocumentReader(tuple(str(i) for i in got["readable"]), got["everything"] is True, str(got["version"]))
    except Exception as exc:  # noqa: BLE001 - whatever went wrong, only shared documents are left
        logger.warning("document_access_unknown org_id=%s error=%s code=%s", org_id, type(exc).__name__, getattr(exc, "code", None))
        return SHARED_ONLY


def only_readable(query: Any, reader: DocumentReader, *, embedded: bool = False) -> Any:
    """Limit a query on rag_sources, or on a table that embeds rag_sources!inner, to what this person may read.

    A reader with more restricted sources than fit in an address goes through for_an_address first, which says what is left out.
    To check rows already at hand, ask may_read: it has no such limit."""
    if reader.everything:
        return query
    if not reader.readable:
        return query.eq("rag_sources.access" if embedded else "access", WORKSPACE)
    rule = f"access.eq.{WORKSPACE},id.in.({','.join(reader.readable[:MOST_IN_AN_ADDRESS])})"
    return query.or_(rule, reference_table="rag_sources") if embedded else query.or_(rule)


def for_an_address(
    client: Any, org_id: str, reader: DocumentReader, *, source_id: str | None = None, document_id: str | None = None,
    among: Iterable[str] | None = None,
) -> tuple[DocumentReader, bool]:
    """The reader with only the restricted sources this search can use: the one asked for, or the document's, or those in among.
    Then whether some still had to be left out, so that the search can say it is partial."""
    if reader.everything or len(reader.readable) <= MOST_IN_AN_ADDRESS:
        return reader, False
    ids = reader.readable
    if document_id:
        found = client.table("rag_documents").select("source_id").eq("org_id", org_id).eq("id", document_id).limit(1).execute().data or []
        of_document = str(found[0]["source_id"]) if found else None
        ids = tuple(i for i in ids if i == of_document)
    if source_id:
        ids = tuple(i for i in ids if i == _uuid(source_id))
    if among is not None:
        wanted = set(among)
        ids = tuple(i for i in ids if i in wanted)
    if len(ids) > MOST_IN_AN_ADDRESS:
        logger.warning("document_access_long_list org_id=%s restricted=%d used=%d", org_id, len(ids), MOST_IN_AN_ADDRESS)
    return replace(reader, readable=ids[:MOST_IN_AN_ADDRESS]), len(ids) > MOST_IN_AN_ADDRESS


def embedded_readable(rows: Iterable[dict[str, Any]], reader: DocumentReader) -> list[dict[str, Any]]:
    """The same check on rows that came back, by their source_id and embedded access."""
    kept = []
    for row in rows:
        source = row.get("rag_sources")
        if isinstance(source, dict) and reader.may_read({**source, "id": row.get("source_id")}):
            kept.append(row)
    return kept


def can_read(client: Any, org_id: str, user_id: str | None, source: dict[str, Any] | None) -> bool:
    """For one source row, with its id and access. A shared one needs no further read."""
    return bool(source) and (source.get("access") == WORKSPACE or document_reader(client, org_id, user_id).may_read(source))
