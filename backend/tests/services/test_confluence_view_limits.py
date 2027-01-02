"""Pages that only some people may view in Confluence aren't shared with the whole workspace here.

Confluence answers at the transport layer, so the paths and the parents asked about are the real ones.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

import httpx
import pytest

from app.connectors import confluence as cc
from app.services import confluence_sync_service as conf
from app.services import source_lifecycle as sl
from app.services.tool_types import ToolValidationError
from tests.services.test_incremental_deletion_propagation import CONN, DRY, OFF, ON, ORG, SRC, _active_ids, _client, _doc

V2 = "/ex/confluence/cloud-1/wiki/api/v2"
V1 = "/ex/confluence/cloud-1/wiki/rest/api"
NOBODY: dict[str, Any] = {"user": {"results": []}, "group": {"results": []}}
SOMEONE: dict[str, Any] = {"user": {"results": [{"accountId": "a1"}]}, "group": {"results": []}}
EMAILS = {"a1": "", "ana": "Ana@Example.com", "ben": "ben@example.com", "cy": "cy@example.com"}  # a1 keeps theirs hidden.
HERE = {"ana@example.com": "user-ana", "ben@example.com": "user-ben"}  # Cy has no account here.
EVERYONE = tuple(EMAILS)
ANA: dict[str, Any] = {"user": {"results": [{"accountId": "ana"}, {"accountId": "a1"}]}, "group": {"results": []}}
A_GROUP: dict[str, Any] = {"user": {"results": []}, "group": {"results": [{"id": "g1"}]}}


class _Site:
    """A space: page 1 is open; 2 is limited; 3 is under 2; 4 is under folder 9, 5 under page 4."""

    def __init__(self) -> None:
        self.parents: dict[str, tuple[str, str]] = {"3": ("page", "2"), "4": ("folder", "9"), "5": ("page", "4")}
        self.pages = ["1", "2", "3", "4", "5"]
        self.limits: dict[str, Any] = {"2": SOMEONE, "9": A_GROUP}
        self.asked: list[str] = []
        self.read: list[str] = []
        self.groups: dict[str, Any] = {"g1": []}
        self.space: list[dict[str, Any]] = []
        self.accounts_down = 0
        self.let_in: dict[str, Any] = {}  # Who Confluence itself lets in to a page, where it isn't everyone.

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/permission/check"):
            asked, page = json.loads(request.content), path.split("/")[-3]
            assert request.method == "POST" and asked["operation"] == "read" and asked["subject"]["type"] == "user"
            allowed = self.let_in.get(page, EVERYONE)
            return httpx.Response(allowed, json={}) if isinstance(allowed, int) else httpx.Response(200, json={"hasPermission": asked["subject"]["identifier"] in allowed})
        assert request.method == "GET"
        if path.startswith(f"{V1}/group/"):
            members = self.groups[path.split("/")[-2]]
            return httpx.Response(members, json={}) if isinstance(members, int) else httpx.Response(200, json={"results": members})
        if path == f"{V1}/user" and self.accounts_down:
            return httpx.Response(self.accounts_down, json={})
        if path == f"{V1}/user":
            return httpx.Response(200, json={"accountId": request.url.params["accountId"], "email": EMAILS.get(request.url.params["accountId"], "")})
        if path == f"{V2}/spaces/S1/permissions":
            return httpx.Response(200, json={"results": self.space})
        if path == f"{V2}/spaces/S1/pages":
            rows = [] if request.url.params.get("status") == "trashed" else [self._page(p) for p in self.pages]
            return httpx.Response(200, json={"results": rows})
        if path.startswith(f"{V1}/content/") and path.endswith("/restriction/byOperation/read"):
            content = path.split("/")[-4]
            self.asked.append(content)
            limit = self.limits.get(content, NOBODY)
            return httpx.Response(limit, json={}) if isinstance(limit, int) else httpx.Response(200, json={"operation": "read", "restrictions": limit})
        kind, content = path.removeprefix(f"{V2}/").split("/")
        if kind == "folders":
            return httpx.Response(200, json={"id": content})
        assert kind == "pages"
        if request.url.params.get("body-format"):
            self.read.append(content)
        return httpx.Response(200, json={**self._page(content), "body": {"view": {"value": f"text of {content}"}}})

    def _page(self, page_id: str) -> dict[str, Any]:
        kind, parent = self.parents.get(page_id, (None, None))
        return {"id": page_id, "spaceId": "S1", "title": f"Page {page_id}", "status": "current", "parentType": kind, "parentId": parent}


@pytest.fixture
def site(monkeypatch) -> _Site:
    fake, real = _Site(), httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(lambda request: fake.answer(request))}))
    monkeypatch.setattr(cc, "RETRY_BACKOFF_SEC", 0)
    monkeypatch.setattr("app.workflows.audit.write_audit_event", lambda client, **kw: None)
    return fake


@pytest.fixture(autouse=True)
def _approved(approved_durable_source_copy):
    """These are about what an approved sync does."""


def _sync(client: Any, settings: Any = OFF) -> tuple[dict[str, Any], dict[str, set[str]]]:
    queued = MagicMock(return_value="job")
    with patch.object(conf, "ensure_confluence_session", return_value=("tok", "cloud-1", None)), patch.object(
        conf, "ensure_confluence_rag_source", return_value=SRC
    ), patch.object(conf, "_queue_page_ingest", queued):
        result = conf.run_confluence_sync(client, ORG, CONN, settings, actor_id="u")
    went: dict[str, set[str]] = {}
    for call in queued.call_args_list:
        went.setdefault(call.kwargs["source_id"], set()).add(call.kwargs["page_id"])
    return result, went


def _workspace(*docs: dict[str, Any], **config: Any) -> Any:
    client = _client({"confluence_sync_targets": [{"id": "S1", "type": "space"}], **config}, list(docs))

    def rpc(name: str, asked: dict[str, Any]) -> Any:
        assert name == "members_by_confirmed_email" and asked["p_org_id"] == ORG
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=[{"email": e, "user_id": HERE[e]} for e in asked["p_emails"] if e in HERE]))

    client.rpc = rpc
    return client


def _for_whom(client: Any, went: dict[str, set[str]]) -> dict[Any, set[str]]:
    """Which pages went to the source for which people; None is the shared one."""
    people = {row["id"]: tuple(row.get("readers") or ()) for row in client.tables["rag_sources"]}
    return {people[source] if source in people else None: pages for source, pages in went.items()}


def test_a_limited_page_and_all_under_it_go_to_a_source_that_isnt_shared(site):
    client = _workspace()
    result, went = _sync(client)
    (kept_apart,) = client.tables["rag_sources"]
    assert went == {SRC: {"1"}, kept_apart["id"]: {"2", "3", "4", "5"}}
    assert kept_apart["access"] == "restricted" and kept_apart["metadata"]["connector_id"] == CONN and kept_apart["environment"] == "production"
    assert not kept_apart.get("department_id") and result["errors"] == []
    # Each is asked about once, and a parent's answer is used again for what is under it.
    assert sorted(site.asked) == ["1", "2", "3", "4", "5", "9"]
    # The next pass uses the same source.
    _sync(client)
    assert len(client.tables["rag_sources"]) == 1


def test_nothing_limited_makes_no_second_source(site):
    site.limits = {}
    client = _workspace()
    _, went = _sync(client)
    assert went == {SRC: {"1", "2", "3", "4", "5"}} and client.tables["rag_sources"] == []


@pytest.mark.parametrize("settings", [OFF, DRY, ON])
def test_a_page_limited_later_leaves_the_shared_source_whatever_the_deletion_settings(site, settings):
    client = _workspace(_doc("d1", "confluence:page:1"), _doc("d3", "confluence:page:3"))
    client.tables["rag_ingest_jobs"] = [{"id": "j3", "org_id": ORG, "source_id": SRC, "external_id": "confluence:page:3", "status": "queued", "request_payload": {"text": "x"}}]
    _sync(client, settings)
    assert _active_ids(client) == ["d1"]
    (job,) = client.tables["rag_ingest_jobs"]
    assert job["status"] == "failed" and job["request_payload"] is None


@pytest.mark.parametrize("settings", [OFF, ON])
def test_a_page_opened_again_leaves_the_limited_source_and_is_shared(site, settings):
    client = _workspace()
    _sync(client)
    apart = client.tables["rag_sources"][0]["id"]
    client.tables["rag_documents"] = [_doc("d2", "confluence:page:2", source=apart)]
    site.limits = {}
    _, went = _sync(client, settings)
    assert went == {SRC: {"1", "2", "3", "4", "5"}} and _active_ids(client) == []


def test_without_an_answer_the_limited_source_stays_as_it_was(site):
    """An old copy, hidden there when its page was opened to all, doesn't come back; one still shown there isn't hidden."""
    client = _workspace()
    _sync(client)
    apart = client.tables["rag_sources"][0]["id"]
    client.tables["rag_documents"] = [_doc("old", "confluence:page:2", source=apart), _doc("kept", "confluence:page:4", source=apart)]
    site.limits = {"9": A_GROUP}
    _sync(client, ON)
    assert _active_ids(client) == ["kept"]
    site.limits = {page: 403 for page in (*site.pages, "9")}
    for _ in range(3):
        result, went = _sync(client, ON)
        assert _active_ids(client) == ["kept"] and went == {} and len(result["errors"]) == 5


def test_the_check_by_id_doesnt_bring_a_page_back_where_it_was_moved_from(site):
    client = _workspace(_doc("d1", "confluence:page:1"), _doc("d2", "confluence:page:2"))
    for _ in range(3):
        _sync(client, ON)
        assert _active_ids(client) == ["d1"]
    # Nor when the space isn't copied any more and only that check still looks at the page.
    client.tables["connectors"][0]["config"]["confluence_sync_targets"] = [{"id": "S2", "type": "space"}]
    with patch.object(conf, "list_space_pages", return_value=[]):
        _sync(client, ON)
    assert _active_ids(client) == ["d1"]


@pytest.mark.parametrize(("said", "still_shared"), [(403, False), (404, False), ({}, False), ({"user": {"results": []}}, False), (503, True), (429, True), (401, True)])
def test_without_an_answer_a_page_is_never_copied(site, said, still_shared):
    site.limits = {"1": said}
    client = _workspace(_doc("d1", "confluence:page:1"), _doc("d4", "confluence:page:4"))
    result, went = _sync(client)
    assert "1" not in went[SRC] and "1" not in site.read
    assert _active_ids(client) == (["d1", "d4"] if still_shared else ["d4"])
    assert any("page 1, who may view it" in error for error in result["errors"])


def test_a_parent_it_cant_name_counts_as_no_answer(site):
    site.parents["1"] = ("something new", "77")
    client = _workspace(_doc("d1", "confluence:page:1"))
    _, went = _sync(client)
    assert "1" not in went.get(SRC, set()) and _active_ids(client) == []


def test_when_a_page_cant_be_taken_out_it_isnt_copied_to_the_other_place(site, monkeypatch):
    client = _workspace(_doc("d2", "confluence:page:2"))
    # One in the same space that is open is not copied either: it may be kept in the other place still.
    monkeypatch.setattr(sl, "exclude_source_documents", MagicMock(side_effect=RuntimeError("down")))
    result, went = _sync(client)
    assert went == {} and any("who may view its pages" in error for error in result["errors"])


def test_without_a_place_for_it_a_limited_page_still_leaves_the_shared_source_and_open_ones_go_on(site, monkeypatch):
    client = _workspace(_doc("d1", "confluence:page:1"), _doc("d2", "confluence:page:2"))
    monkeypatch.setattr(conf, "create_source", MagicMock(side_effect=RuntimeError("no such column")))
    result, went = _sync(client)
    assert _active_ids(client) == ["d1"] and went == {SRC: {"1"}}
    assert any("a place for its limited pages" in error for error in result["errors"])


def test_one_page_without_an_answer_doesnt_hold_up_the_check_of_those_after_it(site):
    site.limits = {"1": 403}
    client = _workspace(*(_doc(f"d{n}", f"confluence:page:{n}") for n in (1, 2, 8)))
    with patch.object(conf, "get_page_status", lambda _t, _c, page_id: None if page_id == "8" else "current"):
        _sync(client, ON)
    assert [d["id"] for d in client.tables["rag_documents"]] == ["d1", "d2"] and _active_ids(client) == ["d2"]


@pytest.mark.parametrize("settings", [OFF, DRY])
def test_a_page_no_longer_listed_is_hidden_once_it_is_limited_and_left_when_it_is_gone(site, settings, monkeypatch):
    """Without deletions, which have their own settings. In turn, a few each pass, and round again."""
    monkeypatch.setattr(conf, "VERIFY_BATCH_PER_SYNC", 1)
    site.pages, site.limits = ["1"], {"7": 404, "8": 503}
    client = _workspace(*(_doc(f"d{n}", f"confluence:page:{n}") for n in (1, 6, 7, 8)))
    for _ in range(6):
        _sync(client, settings)
    assert _active_ids(client) == ["d1", "d6", "d7", "d8"]
    site.limits["8"] = site.limits["6"] = SOMEONE
    for _ in range(6):
        _sync(client, settings)
    assert _active_ids(client) == ["d1", "d7"]


def test_the_pages_a_listing_named_dont_hold_up_the_others(site, monkeypatch):
    """Listed pages aren't asked about again there, however many are stored before the one that was limited."""
    monkeypatch.setattr(conf, "VERIFY_BATCH_PER_SYNC", 1)
    monkeypatch.setattr(conf, "_STORED_PER_READ", 4)
    site.pages, site.parents, site.limits = [str(n) for n in range(10, 20)], {}, {"90": SOMEONE, "91": SOMEONE}
    client = _workspace(*(_doc(f"d{n}", f"confluence:page:{n}") for n in (*range(10, 20), 90, 91)))
    for _ in range(4):
        _sync(client)
    assert _active_ids(client) == [f"d{n}" for n in range(10, 20)]


def test_a_listing_that_doesnt_say_what_a_page_is_under_is_not_read_as_nothing(site):
    answer = site.answer

    def without_parents(request: httpx.Request) -> httpx.Response:
        said = answer(request)
        if request.url.path.endswith("/spaces/S1/pages"):
            return httpx.Response(200, json={"results": [{k: v for k, v in row.items() if k != "parentId"} for row in said.json()["results"]]})
        return said

    site.answer = without_parents
    client = _workspace()
    _, went = _sync(client)
    assert went[SRC] == {"1"}


def test_a_limited_page_is_for_the_people_here_whom_confluence_lets_in(site):
    site.limits = {"2": ANA, "9": A_GROUP}
    site.groups["g1"] = [{"accountId": "ana", "email": "ana@example.com"}, {"accountId": "ben", "email": "ben@example.com"}, {"accountId": "cy"}]
    client = _workspace()
    result, went = _sync(client)
    assert _for_whom(client, went) == {None: {"1"}, ("user-ana",): {"2", "3"}, ("user-ana", "user-ben"): {"4", "5"}} and result["errors"] == []
    assert {row["access"] for row in client.tables["rag_sources"]} == {"restricted"}
    _sync(client)
    assert len(client.tables["rag_sources"]) == 2


def test_every_limit_above_a_page_counts_and_so_does_confluences_own_answer(site):
    # 5 is under 4, which is under folder 9: only Ben is named by both 5 and 9. Ana is named on 2 and has lost the space.
    site.limits = {"2": ANA, "9": A_GROUP, "5": {"user": {"results": [{"accountId": "ben"}, {"accountId": "cy"}]}, "group": {"results": []}}}
    site.groups["g1"] = [{"accountId": "ana"}, {"accountId": "ben"}]
    site.let_in = {"2": ("ben",)}
    client = _workspace()
    _, went = _sync(client)
    assert _for_whom(client, went) == {None: {"1"}, (): {"2", "3"}, ("user-ana", "user-ben"): {"4"}, ("user-ben",): {"5"}}


@pytest.mark.parametrize("settings", [OFF, ON])
def test_someone_taken_off_in_confluence_loses_the_page_here_at_the_next_sync(site, settings):
    site.limits = {"9": A_GROUP}
    site.groups["g1"] = [{"accountId": "ana"}, {"accountId": "ben"}]
    client = _workspace()
    _sync(client, settings)
    (both,) = (row["id"] for row in client.tables["rag_sources"])
    client.tables["rag_documents"] = [_doc("d4", "confluence:page:4", source=both), _doc("gone", "confluence:page:8", source=both)]
    site.parents["8"] = ("folder", "9")  # Not in the listing any more.
    site.groups["g1"] = [{"accountId": "ben"}]
    _, went = _sync(client, settings)
    assert _active_ids(client) == [] and _for_whom(client, went) == {None: {"1", "2", "3"}, ("user-ben",): {"4", "5"}}


@pytest.mark.parametrize("refused", [403, 503])
@pytest.mark.parametrize("where", ["group", "check"])
def test_when_confluence_wont_say_who_a_limited_page_is_for_owners_and_admins(site, refused, where):
    site.limits = {"9": A_GROUP}
    site.groups["g1"] = [{"accountId": "ana"}]
    client = _workspace()
    _sync(client)
    (hers,) = (row["id"] for row in client.tables["rag_sources"])
    client.tables["rag_documents"] = [_doc("d4", "confluence:page:4", source=hers)]
    if where == "group":
        site.groups["g1"] = refused
    else:
        site.let_in = {"4": refused, "5": refused}
    result, went = _sync(client)
    assert _active_ids(client) == [] and _for_whom(client, went)[()] == {"4", "5"}
    assert any("which people may view it" in error for error in result["errors"])


def test_a_limit_above_that_cant_be_read_leaves_a_limited_page_to_owners_and_admins(site):
    site.limits = {"5": ANA, "9": 403}
    client = _workspace()
    _, went = _sync(client)
    assert _for_whom(client, went) == {None: {"1", "2", "3"}, (): {"5"}}  # 4 isn't known to be open, so it isn't copied.


def test_with_the_setting_an_open_page_is_only_for_those_who_can_see_its_space(site):
    site.limits = {"2": ANA}
    read = {"key": "read", "targetType": "space"}
    site.space = [{"principal": {"type": "user", "id": "ben"}, "operation": read}, {"principal": {"type": "group", "id": "g1"}, "operation": read},
                  {"principal": {"type": "user", "id": "cy"}, "operation": {"key": "create", "targetType": "page"}}, {"principal": {"type": "role", "id": "r"}, "operation": read}]
    site.groups["g1"] = [{"accountId": "ana"}]
    client = _workspace(_doc("d1", "confluence:page:1"), **{conf.AS_IN_CONFLUENCE: True})
    _, went = _sync(client)
    assert _for_whom(client, went) == {("user-ana", "user-ben"): {"1", "4", "5"}, ("user-ana",): {"2", "3"}} and _active_ids(client) == []


def test_spaces_added_for_the_first_time_start_with_who_can_see_them_there_and_others_stay_as_they_are():
    chosen = lambda client: next(r for r in client.tables["connectors"] if r["id"] == CONN)["config"].get(conf.AS_IN_CONFLUENCE)  # noqa: E731
    space = [{"id": "S1", "type": "space"}]
    for before, choice, after in (({"confluence_sync_targets": []}, None, True), ({"confluence_sync_targets": []}, False, False), ({"confluence_sync_targets": space}, None, None),
                                  ({"confluence_sync_targets": [], conf.AS_IN_CONFLUENCE: False}, None, False)):
        client = _workspace(**before)
        conf.set_confluence_sync_config(client, ORG, CONN, targets=space, readers_only=choice)
        assert chosen(client) is after, (before, choice)
    client = _workspace(confluence_sync_targets=[])
    conf.set_confluence_sync_config(client, ORG, CONN, targets=[])
    assert chosen(client) is None


@pytest.mark.parametrize(("who", "role", "sees"), [("user-ana", "member", {"1", "2"}), ("user-ben", "member", {"1"}), (None, None, {"1"}), (str(UUID(int=7)), "admin", {"1", "2"}), (str(UUID(int=8)), "member", {"1"})])
def test_a_page_read_there_and_then_is_only_for_who_may_see_it_there(site, monkeypatch, who, role, sees):
    from app.services import connected_files_browse_service as browse
    from app.services import connected_files_tools as live

    site.limits = {"2": ANA}
    site.pages = ["1", "2"]
    client = _workspace()
    client.tables["organization_members"] = [{"org_id": ORG, "user_id": who, "role": role}]
    ctx = SimpleNamespace(client=client, org_id=ORG, actor_id=who, settings=None, environment_name="production", connector_id=None)
    for module in (live, browse):
        monkeypatch.setattr(module, "ensure_confluence_session", lambda *a, **k: ("tok", "cloud-1", None))
        monkeypatch.setattr(module, "enforce_rate_limit", lambda *a, **k: None)
    monkeypatch.setattr(live, "_connector_by_type", lambda *a: {"id": CONN, "config": {}})
    monkeypatch.setattr(cc, "list_spaces", lambda *a, **k: [{"id": "S1", "key": "S"}])
    assert {hit["file_id"] for hit in live._exec_confluence_search_files(ctx, {"query": "page"}).data["files"]} == sees
    assert {row["id"] for row in browse._browse_confluence(ctx, {"id": CONN, "config": {}}, search="", limit=20)["entries"]} == sees
    for read in (live._exec_confluence_get_file_content, live._exec_confluence_get_file_metadata):
        for page in ("1", "2"):
            if page in sees:
                assert read(ctx, {"page_id": page}).success
            else:
                with pytest.raises(ToolValidationError, match="isn't open to the person"):
                    read(ctx, {"page_id": page})
    # The same page through the general connector call.
    from app.connectors.catalog_http import executor

    monkeypatch.setattr(executor, "get_connector_by_type", lambda *a, **k: {"id": CONN, "config": {"cloud_id": "cloud-1"}})
    monkeypatch.setattr(executor, "enforce_rate_limit", lambda *a, **k: None)
    monkeypatch.setattr(executor, "_resolve_auth", lambda *a: ({"Authorization": "Bearer tok"}, CONN))
    get = executor.make_catalog_http_executor("confluence.pages.get")
    for page in ("1", "2"):
        if page in sees:
            assert get(ctx, {"id": page}).data["id"] == page
        else:
            with pytest.raises(ToolValidationError, match="isn't open to the person"):
                get(ctx, {"id": page})
    # An id that would be checked as one page and fetched as another.
    for odd in ("2?x=/1", "2?body-format=view&x=/1", "2#/1", "2/versions/1", "1/../2", "\u0661", "2%2F1"):
        for read, asked in ((get, "id"), (live._exec_confluence_get_file_content, "page_id"), (live._exec_confluence_get_file_metadata, "page_id")):
            with pytest.raises(ToolValidationError, match="isn't open to the person"):
                read(ctx, {asked: odd})


@pytest.mark.parametrize("settings", [OFF, ON])
def test_a_second_source_made_for_the_same_people_by_two_syncs_at_once_holds_nothing(site, settings):
    site.limits = {"9": A_GROUP}
    site.groups["g1"] = [{"accountId": "ana"}, {"accountId": "ben"}]
    client = _workspace()
    _sync(client)
    (first,) = client.tables["rag_sources"]
    client.tables["rag_sources"].append({**first, "id": "again"})
    client.tables["rag_documents"] = [_doc("first", "confluence:page:4", source=first["id"]), _doc("again", "confluence:page:4", source="again"), _doc("unlisted", "confluence:page:8", source="again")]
    site.parents["8"] = ("folder", "9")
    site.groups["g1"] = [{"accountId": "ben"}]
    _, went = _sync(client, settings)
    assert _active_ids(client) == [] and _for_whom(client, went) == {None: {"1", "2", "3"}, ("user-ben",): {"4", "5"}}


@pytest.mark.parametrize("busy", [429, 503])
def test_an_unlisted_page_keeps_its_readers_while_addresses_cant_be_looked_up(site, busy):
    site.limits = {"2": ANA}
    client = _workspace()
    _sync(client)
    (hers,) = (row["id"] for row in client.tables["rag_sources"])
    site.parents["8"] = ("page", "2")
    client.tables["rag_documents"] = [_doc("hers", "confluence:page:8", source=hers), _doc("shared", "confluence:page:8")]
    site.accounts_down = busy
    _sync(client)
    site.accounts_down = 0
    _sync(client)
    assert _active_ids(client) == ["hers"]


def test_an_unlisted_page_keeps_its_readers_while_confluence_is_down_and_is_never_left_shared(site):
    site.limits = {"9": A_GROUP}
    site.groups["g1"] = [{"accountId": "ana"}]
    client = _workspace()
    _sync(client)
    (hers,) = (row["id"] for row in client.tables["rag_sources"])
    site.parents["8"] = ("folder", "9")
    client.tables["rag_documents"] = [_doc("hers", "confluence:page:8", source=hers), _doc("shared", "confluence:page:8")]
    site.groups["g1"] = 503
    _sync(client)
    assert _active_ids(client) == ["hers"]
    site.groups["g1"] = []
    _sync(client)
    assert _active_ids(client) == []


def test_who_may_view_a_source_isnt_told_to_members(monkeypatch):
    from app.routers import rag_admin

    monkeypatch.setattr(rag_admin, "shared_service_client", lambda *a: None)
    monkeypatch.setattr(rag_admin, "get_source", lambda *a, **k: {"id": "s", "title": "t", "readers": ["user-ana"]})
    assert asyncio.run(rag_admin.get_source_route(UUID(int=1), {}, ORG, "production", None)) == {"id": "s", "title": "t"}
