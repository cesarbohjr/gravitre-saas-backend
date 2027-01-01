"""Pages that only some people may view in Confluence aren't shared with the whole workspace here.

Confluence answers at the transport layer, so the paths and the parents asked about are the real ones.
"""
from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.connectors import confluence as cc
from app.services import confluence_sync_service as conf
from app.services import source_lifecycle as sl
from tests.services.test_incremental_deletion_propagation import CONN, DRY, OFF, ON, ORG, SRC, _active_ids, _client, _doc

V2 = "/ex/confluence/cloud-1/wiki/api/v2"
V1 = "/ex/confluence/cloud-1/wiki/rest/api"
NOBODY: dict[str, Any] = {"user": {"results": []}, "group": {"results": []}}
SOMEONE: dict[str, Any] = {"user": {"results": [{"accountId": "a1"}]}, "group": {"results": []}}
A_GROUP: dict[str, Any] = {"user": {"results": []}, "group": {"results": [{"id": "g1"}]}}


class _Site:
    """A space: page 1 is open; 2 is limited; 3 is under 2; 4 is under folder 9, 5 under page 4."""

    def __init__(self) -> None:
        self.parents: dict[str, tuple[str, str]] = {"3": ("page", "2"), "4": ("folder", "9"), "5": ("page", "4")}
        self.pages = ["1", "2", "3", "4", "5"]
        self.limits: dict[str, Any] = {"2": SOMEONE, "9": A_GROUP}
        self.asked: list[str] = []
        self.read: list[str] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.method == "GET"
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
        return {"id": page_id, "title": f"Page {page_id}", "status": "current", "parentType": kind, "parentId": parent}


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


def _workspace(*docs: dict[str, Any]) -> Any:
    return _client({"confluence_sync_targets": [{"id": "S1", "type": "space"}]}, list(docs))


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
