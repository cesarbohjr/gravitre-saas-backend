"""Confluence spaces → department-scoped RAG sync (STA-44)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import partial
from typing import Any

from app.config import Settings
from app.connectors.confluence import (
    ConfluenceAPIError,
    get_page_status,
    get_page_view_text,
    list_space_pages,
    may_answer_later,
    search_spaces,
)
from app.connectors.confluence_oauth import ensure_confluence_session
from app.rag.ingest import create_ingest_job, create_source, get_source
from app.core.safe_dict import safe_normalize_stored_dict
from app.services.confluence_readers import AS_IN_CONFLUENCE, OWNERS_AND_ADMINS, ConfluenceReaders
from app.services.connector_sync_progress import save_sync_progress

logger = logging.getLogger(__name__)

STALE_SYNC_HOURS = 24
# Page statuses for content that is no longer live but that a space admin can still
# restore (unarchive, restore from trash): excluded from retrieval, never deleted.
EXCLUDED_PAGE_STATUSES = frozenset({"archived", "trashed"})
# Status of content purged for good. With a 404 on a by-id read that asks for every
# status, the only signals that permanently remove a page's documents.
DELETED_PAGE_STATUSES = frozenset({"deleted"})
REMOVED_PAGE_STATUSES = EXCLUDED_PAGE_STATUSES | DELETED_PAGE_STATUSES
# Check-by-id of indexed pages, for pages purged from the trash (in no listing).
VERIFY_POSITION_CONFIG_KEY = "confluence_verify_position"
VERIFY_BATCH_PER_SYNC = 25
_STORED_PER_READ = 500


def _page_gone_checker(token: str, cloud_id: str, belongs: Any = None):
    """``is_gone`` for the check-by-id pass.

    True (purge) only on 404 or a ``deleted`` status; ``EXCLUDE`` for archived/trashed;
    False for anything else (live, which also restores an excluded page). A page that
    ``belongs`` says is kept in the connection's other source stays excluded from this one,
    and one it can't tell of stays as it is.
    """
    from app.services.source_lifecycle import EXCLUDE, KEEP

    def is_gone(external_id: str) -> bool | str:
        status = get_page_status(token, cloud_id, external_id.removeprefix("confluence:page:"))
        if status is None or status in DELETED_PAGE_STATUSES:
            return True
        if status in EXCLUDED_PAGE_STATUSES:
            return EXCLUDE
        here = belongs is None or belongs(external_id.removeprefix("confluence:page:"))
        return KEEP if here is None else False if here else EXCLUDE

    return is_gone


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_confluence_sync_targets(connector: dict[str, Any]) -> list[dict[str, Any]]:
    config = connector.get("config") or {}
    targets = config.get("confluence_sync_targets")
    return list(targets) if isinstance(targets, list) else []


def get_confluence_sync_status(connector: dict[str, Any]) -> dict[str, Any]:
    config = connector.get("config") or {}
    last_synced = config.get("confluence_last_synced_at")
    stale = False
    if last_synced:
        try:
            ts = datetime.fromisoformat(str(last_synced).replace("Z", "+00:00"))
            age_hours = (datetime.now(timezone.utc) - ts).total_seconds() / 3600
            stale = age_hours >= STALE_SYNC_HOURS
        except ValueError:
            stale = True
    elif get_confluence_sync_targets(connector):
        stale = True
    return {
        "targets": get_confluence_sync_targets(connector),
        "rag_source_id": config.get("confluence_rag_source_id"),
        "department_id": config.get("confluence_department_id"),
        # Until spaces are added and nobody chose: how they will start.
        "readers_only": config.get(AS_IN_CONFLUENCE, not get_confluence_sync_targets(connector)) is True,
        "cloud_id": config.get("cloud_id"),
        "site_name": config.get("site_name"),
        "site_url": config.get("site_url"),
        "last_synced_at": last_synced,
        "stale": stale,
        "stale_threshold_hours": STALE_SYNC_HOURS,
    }


def set_confluence_sync_config(
    client: Any,
    org_id: str,
    connector_id: str,
    *,
    targets: list[dict[str, Any]] | None = None,
    department_id: str | None = None,
    readers_only: bool | None = None,
) -> dict[str, Any]:
    row = (
        client.table("connectors")
        .select("config,name,environment")
        .eq("id", connector_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    if not row.data:
        raise ValueError("Connector not found")
    connector = dict(row.data[0])
    config = safe_normalize_stored_dict(connector, key="config")
    if targets is not None:
        normalized: list[dict[str, Any]] = []
        for item in targets:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            normalized.append(
                {
                    "id": str(item["id"]),
                    "type": str(item.get("type") or "space"),
                    "title": str(item.get("title") or item.get("key") or item["id"]),
                    "key": str(item.get("key") or ""),
                }
            )
        if normalized and not config.get("confluence_sync_targets") and AS_IN_CONFLUENCE not in config:
            config[AS_IN_CONFLUENCE] = True  # Spaces added for the first time stay with who can see them there, until an admin shares them.
        config["confluence_sync_targets"] = normalized
    if department_id is not None:
        if department_id:
            config["confluence_department_id"] = str(department_id)
        else:
            config.pop("confluence_department_id", None)
    if readers_only is not None:
        config[AS_IN_CONFLUENCE] = readers_only
    client.table("connectors").update({"config": config}).eq("id", connector_id).eq("org_id", org_id).execute()
    return get_confluence_sync_status({**connector, "config": config})


def ensure_confluence_rag_source(
    client: Any,
    org_id: str,
    connector: dict[str, Any],
    settings: Settings,
    *,
    created_by: str,
) -> str:
    _ = settings
    config = safe_normalize_stored_dict(connector, key="config")
    existing = config.get("confluence_rag_source_id")
    environment = str(connector.get("environment") or "production")
    department_id = config.get("confluence_department_id")
    if existing and get_source(client, org_id, str(existing), environment_name=environment):
        return str(existing)

    site = config.get("site_name") or connector.get("name") or "Confluence"
    source = create_source(
        client,
        org_id,
        title=f"Confluence — {site}",
        type_="confluence",
        metadata={"connector_id": connector.get("id"), "cloud_id": config.get("cloud_id")},
        created_by=created_by,
        environment_name=environment,
        department_id=str(department_id) if department_id else None,
    )
    source_id = str(source["id"])
    config["confluence_rag_source_id"] = source_id
    save_sync_progress(client, org_id, str(connector["id"]), config)
    return source_id


LIMITED = "limited_in_confluence"


def _limited_sources(client: Any, org_id: str, connector: dict[str, Any]) -> dict[tuple[str, ...], str]:
    """Where pages go that only some people may view in Confluence: one restricted source for each set of people here who may.
    Owners and admins read them all, and whoever one is assigned to. The one that names nobody is for when none could be matched.

    Two syncs at once can each make one for the same people. Pages go to the older; the other is a place no page belongs in, so what it holds is hidden."""
    found = (
        client.table("rag_sources").select("id, readers").eq("org_id", org_id).eq("type", "confluence").eq("environment", str(connector.get("environment") or "production"))
        .contains("metadata", {"connector_id": connector.get("id"), LIMITED: True}).is_("deleted_at", "null").order("created_at").execute().data or []
    )
    sources: dict[tuple[str, ...], str] = {}
    for row in found:
        place = tuple(sorted(str(one) for one in row.get("readers") or []))
        sources[place if place not in sources else (*place, f"again:{row['id']}")] = str(row["id"])
    return sources


def _make_limited_source(client: Any, org_id: str, connector: dict[str, Any], readers: tuple[str, ...], *, created_by: str) -> str:
    config = safe_normalize_stored_dict(connector, key="config")
    source = create_source(
        client, org_id, title=f"Confluence — {config.get('site_name') or connector.get('name') or 'Confluence'} (limited pages)", type_="confluence",
        metadata={"connector_id": connector.get("id"), LIMITED: True, "cloud_id": config.get("cloud_id")}, created_by=created_by,
        environment_name=str(connector.get("environment") or "production"), access="restricted", readers=list(readers),
    )
    return str(source["id"])


def search_confluence_spaces(
    client: Any,
    org_id: str,
    connector_id: str,
    settings: Settings,
    *,
    query: str | None = None,
) -> list[dict[str, Any]]:
    token, cloud_id, err = ensure_confluence_session(client, org_id, connector_id, settings)
    if err or not token or not cloud_id:
        raise ValueError(err or "Confluence not connected")
    return search_spaces(token, cloud_id, query=query)


def _queue_page_ingest(
    client: Any,
    *,
    org_id: str,
    source_id: str,
    page_id: str,
    title: str,
    text: str,
    created_by: str,
    environment_name: str,
    space_id: str,
    version_created_at: str | None,
) -> str:
    body = text.strip()
    if not body:
        body = f"(empty Confluence page {page_id})"
    job = create_ingest_job(
        client,
        org_id,
        source_id,
        external_id=f"confluence:page:{page_id}",
        created_by=created_by,
        request_payload={
            "title": title,
            "external_id": f"confluence:page:{page_id}",
            "text": body,
            "metadata": {
                "confluence_page_id": page_id,
                "confluence_space_id": space_id,
                "confluence_version_created_at": version_created_at,
            },
        },
        environment_name=environment_name,
    )
    return str(job["id"])


def _hide_moved_since(
    client: Any, settings: Settings, org_id: str, source_id: str, belongs: Any, *, skip: set[str], position: dict[str, Any], errors: list[str],
) -> None:
    """A few stored pages no listing named are asked about each pass, in turn: one that isn't for this source's
    people any more is hidden. Nothing is deleted or put back.

    One that it refuses to show this connection, or no longer has, is left to the settings for deletions: it may be gone or only kept from us."""
    from app.services.source_lifecycle import exclude_source_documents

    query = (
        client.table("rag_documents").select("id, external_id").eq("org_id", org_id).eq("source_id", source_id).eq("is_active", True)
        .like("external_id", "confluence:page:%")
    )
    if position.get("limits_after"):
        query = query.gt("external_id", str(position["limits_after"]))
    try:
        rows = query.order("external_id").limit(_STORED_PER_READ).execute().data or []
        asked = 0
        for row in rows:
            ext = str(row["external_id"])
            hide = False
            if ext not in skip:
                if asked >= VERIFY_BATCH_PER_SYNC:
                    return
                asked += 1
                try:
                    hide = not belongs(ext.removeprefix("confluence:page:"))
                except Exception as exc:
                    if may_answer_later(exc):
                        raise
                    errors.append(f"page {ext}, who may view it: {exc}")
            if hide:
                exclude_source_documents(
                    client, settings, org_id=org_id, source_id=source_id, external_ids={ext}, signal="confluence_view_limit",
                    reason="limited_at_source", always=True,
                )
            position["limits_after"] = ext
        if len(rows) < _STORED_PER_READ:
            position.pop("limits_after", None)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"who may view pages no longer listed: {type(exc).__name__}")


def run_confluence_sync(
    client: Any,
    org_id: str,
    connector_id: str,
    settings: Settings,
    *,
    actor_id: str,
    full_sync: bool = False,
) -> dict[str, Any]:
    """Sync configured Confluence spaces into RAG ingest jobs."""
    from app.services.ingestion_interlock import ensure_existing_ingestion_allowed

    # No-op unless EXISTING_INGESTION_REQUIRES_LIFECYCLE=true (owner switch, default off).
    ensure_existing_ingestion_allowed(settings, "confluence")
    from app.services.storage_meter import ensure_storage_quota

    # 402 only with STORAGE_QUOTA_ENFORCEMENT_ENABLED=true and the org over its plan limit.
    ensure_storage_quota(client, settings, org_id, action="confluence_sync")
    _ = full_sync
    row = (
        client.table("connectors")
        .select("id,name,config,environment")
        .eq("id", connector_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    if not row.data:
        raise ValueError("Connector not found")
    connector = dict(row.data[0])
    from app.services.source_copy_policy import ensure_durable_copy_approved

    # DATA-RETENTION-001: no durable source copy without this connector's admin approval.
    ensure_durable_copy_approved(connector, "confluence")
    targets = get_confluence_sync_targets(connector)
    if not targets:
        raise ValueError("No Confluence sync targets configured")

    token, cloud_id, err = ensure_confluence_session(client, org_id, connector_id, settings)
    if err or not token or not cloud_id:
        raise ValueError(err or "Confluence not connected")

    source_id = ensure_confluence_rag_source(client, org_id, connector, settings, created_by=actor_id)
    environment = str(connector.get("environment") or "production")

    job_ids: list[str] = []
    pages_synced = 0
    errors: list[str] = []
    from app.services.source_lifecycle import (
        deletion_dry_run,
        deletion_propagation_enabled,
        exclude_source_documents,
        remove_source_documents,
        restore_source_documents,
        verify_source_documents,
    )

    propagate = deletion_propagation_enabled(settings)
    # Archived/trashed pages: excluded from retrieval (reversible). Deleted: removed.
    excluded_external_ids: set[str] = set()
    removed_external_ids: set[str] = set()
    live_external_ids: set[str] = set()
    # Some pages may be viewed by only some people in Confluence. They are kept apart, in a source that isn't shared.
    # None is the shared one. Any other is for the people it names, and for owners and admins.
    sources: dict[tuple[str, ...] | None, str] = {None: source_id, **_limited_sources(client, org_id, connector)}
    live_in: dict[tuple[str, ...] | None, set[str]] = {}
    as_there = safe_normalize_stored_dict(connector, key="config").get(AS_IN_CONFLUENCE) is True

    for target in targets:
        space_id = str(target.get("id") or "")
        if not space_id:
            continue
        try:
            pages = list_space_pages(token, cloud_id, space_id)
        except ConfluenceAPIError as exc:
            errors.append(f"space {space_id}: {exc}")
            continue
        if propagate:
            # Trashed pages are not in the default listing; ask for them by status.
            try:
                pages = pages + list_space_pages(token, cloud_id, space_id, status="trashed")
            except ConfluenceAPIError as exc:
                errors.append(f"space {space_id} trashed: {exc}")

        readers_here = ConfluenceReaders(client, org_id, token, cloud_id, as_there=as_there, pages=pages, errors=errors)
        found: dict[tuple[str, ...] | None, list[dict[str, Any]]] = {}
        unsaid: set[str] = set()
        for page in pages:
            page_id = str(page.get("id") or "")
            if not page_id:
                continue
            external_id = f"confluence:page:{page_id}"
            status = str(page.get("status") or "").lower()
            if propagate and status in REMOVED_PAGE_STATUSES:
                (removed_external_ids if status in DELETED_PAGE_STATUSES else excluded_external_ids).add(external_id)
                continue
            live_external_ids.add(external_id)
            try:
                found.setdefault(readers_here.of(page_id), []).append(page)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"page {page_id}, who may view it: {exc}")
                # Refused, or no answer to go by: it isn't shared. Otherwise it stays as it was, and is asked about again next time.
                if not may_answer_later(exc):
                    unsaid.add(external_id)
        # Out of every other place before it is copied to its own, and before the slow reading of the pages begins.
        try:
            for place, kept_in in sources.items():
                moved = {f"confluence:page:{page['id']}" for other, its in found.items() if other != place for page in its}
                # Without an answer, only what owners and admins read stays.
                moved |= unsaid if place != OWNERS_AND_ADMINS else set()
                if moved:
                    exclude_source_documents(
                        client, settings, org_id=org_id, source_id=kept_in, external_ids=moved, signal="confluence_view_limit",
                        reason="limited_at_source" if place is None else "other_readers_at_source", always=True,
                    )
        except Exception as exc:  # noqa: BLE001 - nothing of this space is copied while it may still be found in the wrong place
            errors.append(f"space {space_id}, who may view its pages: {type(exc).__name__}")
            continue
        for place in [place for place in found if place not in sources]:
            try:
                sources[place] = _make_limited_source(client, org_id, connector, place or (), created_by=actor_id)
            except Exception as exc:  # noqa: BLE001 - the limited ones wait; the others don't
                errors.append(f"space {space_id}, a place for its limited pages: {type(exc).__name__}")
                del found[place]
        for place, page in [(place, page) for place, its in found.items() for page in its]:
            page_id = str(page["id"])
            live_in.setdefault(place, set()).add(f"confluence:page:{page_id}")
            try:
                title, body, version_created_at = get_page_view_text(token, cloud_id, page_id)
                job_id = _queue_page_ingest(
                    client,
                    org_id=org_id,
                    source_id=sources[place],
                    page_id=page_id,
                    title=title or str(page.get("title") or page_id),
                    text=body,
                    created_by=actor_id,
                    environment_name=environment,
                    space_id=space_id,
                    version_created_at=version_created_at,
                )
                job_ids.append(job_id)
                pages_synced += 1
            except ConfluenceAPIError as exc:
                errors.append(f"page {page_id}: {exc}")

    documents_removed = 0
    documents_excluded = 0
    documents_restored = 0
    removed_external_ids -= live_external_ids
    excluded_external_ids -= live_external_ids | removed_external_ids
    place_of = {ext: place for place, pages_in in live_in.items() for ext in pages_in}
    anywhere = ConfluenceReaders(client, org_id, token, cloud_id, as_there=as_there, errors=errors, keep_waiting=True)

    def is_in(place: tuple[str, ...] | None, page_id: str) -> bool:
        ext = f"confluence:page:{page_id}"
        if ext in place_of:
            return place_of[ext] == place
        return anywhere.is_open(page_id) if place is None else not anywhere.is_open(page_id) and anywhere.of(page_id) == place

    def belongs_in(place: tuple[str, ...] | None) -> Any:
        """For the check by id, which would otherwise show a page again in the place it was moved from."""

        def belongs(page_id: str) -> bool | None:
            try:
                return is_in(place, page_id)
            except Exception as exc:
                if may_answer_later(exc):
                    raise
                # No answer to go by: kept from everyone but owners and admins. What only they read stays as it was,
                # so an old copy, hidden when the page was opened to all, doesn't come back.
                return None if place == OWNERS_AND_ADMINS else False

        return belongs

    config = safe_normalize_stored_dict(connector, key="config")
    position = config.get(VERIFY_POSITION_CONFIG_KEY)
    position = dict(position) if isinstance(position, dict) else {}
    apart = position.pop("apart", None)
    apart = {kept_in: dict(at) for kept_in, at in apart.items() if kept_in in sources.values()} if isinstance(apart, dict) else {}
    position.pop("limited", None)
    for place, kept_in in sources.items():
        at = position if place is None else apart.setdefault(kept_in, {})
        for act, pages_of, name in (
            (remove_source_documents, removed_external_ids, "removed"),
            (exclude_source_documents, excluded_external_ids, "excluded"),
            # A page unarchived or restored from the trash is live again: undo its exclusion.
            (restore_source_documents, live_in.get(place, set()) if propagate else set(), "restored"),
        ):
            if not pages_of:
                continue
            try:
                done = act(client, settings, org_id=org_id, source_id=kept_in, external_ids=pages_of, signal="confluence_page_status")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{name} pages: {type(exc).__name__}: {exc}")
                continue
            documents_removed += done if name == "removed" else 0
            documents_excluded += done if name == "excluded" else 0
            documents_restored += done if name == "restored" else 0
        if propagate:
            hidden: list[int] = []
            try:
                documents_removed += verify_source_documents(
                    client,
                    settings,
                    org_id=org_id,
                    source_id=kept_in,
                    external_id_prefix="confluence:page:",
                    is_gone=_page_gone_checker(token, cloud_id, belongs_in(place)),
                    position=at,
                    batch_size=VERIFY_BATCH_PER_SYNC,
                    errors=errors,
                    signal="confluence_page_by_id",
                    hidden=hidden,
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"verify pages: {type(exc).__name__}: {exc}")
            documents_excluded += sum(hidden)
        if place != OWNERS_AND_ADMINS and not (propagate and not deletion_dry_run(settings)):
            # That check also hides what moved since. Without it, the pages no listing named are still asked about.
            _hide_moved_since(client, settings, org_id, kept_in, partial(is_in, place), skip=live_external_ids, position=at, errors=errors)
    apart = {kept_in: at for kept_in, at in apart.items() if at}
    if propagate or position or apart or VERIFY_POSITION_CONFIG_KEY in config:
        config[VERIFY_POSITION_CONFIG_KEY] = {**position, **({"apart": apart} if apart else {})}
    config["confluence_last_synced_at"] = _now_iso()
    config["confluence_rag_source_id"] = source_id
    save_sync_progress(client, org_id, connector_id, config)

    logger.info(
        "confluence_sync_completed org_id=%s connector_id=%s pages=%s jobs=%s errors=%s",
        org_id,
        connector_id,
        pages_synced,
        len(job_ids),
        len(errors),
    )
    return {
        "source_id": source_id,
        "pages_synced": pages_synced,
        "jobs_queued": len(job_ids),
        "documents_removed": documents_removed,
        "documents_excluded": documents_excluded,
        "documents_restored": documents_restored,
        "job_ids": job_ids[:20],
        "errors": errors,
        "last_synced_at": config["confluence_last_synced_at"],
    }
