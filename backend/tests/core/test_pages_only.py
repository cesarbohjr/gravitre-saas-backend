"""The process that answers page reads: which requests it takes, and that it can't change anything."""
import asyncio

import httpx
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import main
from app.auth import dependencies
from app.core import db
from app.core.pages_only import PAGES, ChangeRefused, PagesOnlyMiddleware, change_refused_handler, pages_only, refuse_a_change
from app.schedulers.startup_plan import jobs_run_here

READS = {"/api/goals", "/api/runs", "/api/approvals", "/api/goals/objectives/{objective_id}/progress",
         "/api/notifications", "/api/notifications/unread-count", "/api/notifications/stream"}


@pytest.fixture
def pages(monkeypatch):
    monkeypatch.setenv("GRAVITRE_SERVES", "pages")


@pytest.mark.parametrize("said, only", [(None, False), ("", False), ("everything", False), ("pages", True), (" Pages ", True)])
def test_it_is_off_unless_asked_for(monkeypatch, said, only):
    monkeypatch.delenv("GRAVITRE_SERVES", raising=False)
    monkeypatch.delenv("GRAVITRE_BACKGROUND_JOBS", raising=False)
    if said is not None:
        monkeypatch.setenv("GRAVITRE_SERVES", said)
    assert pages_only() is only
    assert jobs_run_here() is not only


def test_it_never_runs_the_jobs_and_a_misspelt_name_stops_it(monkeypatch):
    monkeypatch.setenv("GRAVITRE_SERVES", "pages")
    monkeypatch.setenv("GRAVITRE_BACKGROUND_JOBS", "on")
    assert not jobs_run_here()
    monkeypatch.setenv("GRAVITRE_SERVES", "page")
    with pytest.raises(ValueError):
        jobs_run_here()


def test_the_list_is_exactly_these_routes():
    """Every GET of the app is tried, so a new one can't slip in by its shape."""
    paths = main.app.openapi()["paths"]
    assert len(paths) > 500
    got = {path for path, methods in paths.items() if "get" in methods and PAGES.fullmatch(path.replace("{", "").replace("}", ""))}
    assert got == READS


def app_of(seen):
    app = FastAPI()

    @app.api_route("/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    def anything(rest: str):
        seen.append(rest)
        return {}

    @app.websocket("/api/voice/ws")
    async def talk(socket):
        await socket.accept()
    app.add_middleware(PagesOnlyMiddleware)
    return TestClient(app)


def test_only_the_listed_reads_get_through(pages):
    seen = []
    client = app_of(seen)
    for path in [*(p.replace("{objective_id}", "g-1") for p in READS), "/health"]:
        assert client.get(path).status_code == 200
    assert len(seen) == len(READS) + 1
    refused = [("GET", p) for p in ("/api/billing", "/api/org/organizations", "/api/goals/g-1", "/api/runs/r-1", "/api/approvals/delegates", "/api/v1/goals",
                                    "/api/goals/", "/api/goals/objectives/a/b/progress", "/metrics", "/")]
    refused += [(m, "/api/goals") for m in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")] + [("POST", "/api/approvals/r-1/approve"), ("POST", "/health")]
    for method, path in refused:
        assert client.request(method, path).status_code == 421, (method, path)
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/api/voice/ws"):
        pass
    assert len(seen) == len(READS) + 1
    assert not PAGES.fullmatch("/api/goals\n")


def test_the_ordinary_process_takes_everything(monkeypatch):
    monkeypatch.delenv("GRAVITRE_SERVES", raising=False)
    assert app_of([]).post("/api/goals").status_code == 200


def test_the_real_app_refuses_before_anything_else_runs(pages):
    client = TestClient(main.app)  # Not entered, so nothing starts.
    assert client.post("/api/goals/objectives", json={}).status_code == 421
    assert client.get("/api/billing").status_code == 421
    assert client.get("/api/goals").status_code == 401  # Its own sign-in check.




def test_its_database_connection_sends_no_change(pages, monkeypatch):
    from supabase import create_client

    sent = []
    monkeypatch.setattr(db.LeanTransport, "handle_request", lambda _self, request: sent.append(request.method) or httpx.Response(200, json=[]))
    client = create_client("http://127.0.0.1:1", "x.y.z", options=db.shared_http_options())
    client.table("goals").select("id").execute()
    assert sent == ["GET"]
    for change in (lambda: client.table("goals").insert({"a": 1}).execute(), lambda: client.table("goals").update({"a": 1}).eq("id", 1).execute(),
                   lambda: client.table("goals").upsert({"a": 1}).execute(), lambda: client.table("goals").delete().eq("id", 1).execute(),
                   lambda: client.rpc("rag_reader", {}).execute(), lambda: client.storage.from_("files").remove(["a"])):
        with pytest.raises(ChangeRefused):
            change()
    assert sent == ["GET"]
    monkeypatch.delenv("GRAVITRE_SERVES")
    client.table("goals").insert({"a": 1}).execute()
    assert sent == ["GET", "POST"]


def test_a_read_that_needs_a_change_is_sent_to_the_main_server():
    app = FastAPI()
    app.add_exception_handler(ChangeRefused, change_refused_handler)

    @app.get("/x")
    def x():
        raise ChangeRefused
    answer = TestClient(app).get("/x")
    assert (answer.status_code, answer.json()["code"]) == (421, "ask_the_main_server")


def test_a_read_that_carried_on_without_its_change_isnt_sent(pages):
    """Many helpers catch any error. A refused change in a worker thread, swallowed, must still send the reader to the main server."""
    def page():
        try:
            refuse_a_change("POST", "/rest/v1/rpc/some_read")
        except Exception:
            pass
        return {"some": "of it"}
    app = FastAPI()
    app.add_api_route("/api/goals", page)
    app.add_api_route("/api/runs", lambda: {"all": "of it"})

    @app.middleware("http")  # As the real app has: it runs the rest in another task.
    async def between(request, call_next):
        return await call_next(request)
    app.add_middleware(PagesOnlyMiddleware)
    client = TestClient(app)
    for _ in range(2):
        answer = client.get("/api/goals")
        assert (answer.status_code, answer.json()["code"]) == (421, "ask_the_main_server")
        assert client.get("/api/runs").json() == {"all": "of it"}


@pytest.mark.parametrize("path", ["/api/goals", "/api/runs", "/api/approvals", "/api/notifications"])
def test_someone_with_no_workspace_is_sent_to_the_main_server(pages, monkeypatch, path):
    from app.auth import org_context_cache
    from app.services import org_membership

    monkeypatch.setattr(dependencies, "is_platform_admin", lambda *_a: False)
    monkeypatch.setattr(org_membership, "list_member_org_ids", lambda *_a: [])
    monkeypatch.setattr(org_membership, "ensure_user_workspace", lambda *_a, **_k: pytest.fail("it tried to make one"))
    main.app.dependency_overrides[dependencies.get_current_user] = lambda: {"user_id": "new", "email": None}
    org_context_cache.clear_org_context_cache()
    try:
        for _ in range(2):  # Nor is "none" remembered.
            assert TestClient(main.app).get(path).status_code == 421
        assert org_context_cache.get_cached_org_context("new", "") is None
    finally:
        del main.app.dependency_overrides[dependencies.get_current_user]


def test_lifespan_is_left_alone(pages):
    seen = []

    async def inner(scope, *_):
        seen.append(scope["type"])
    asyncio.run(PagesOnlyMiddleware(inner)({"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]
