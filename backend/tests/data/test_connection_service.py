"""Tests for connection validation helpers."""
from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from app.data import connection_service
from app.data.connection_service import ConnectionTestError, can_connect, config_from_encrypted_blob, run_connection_test
from app.data.source_registry import DATA_SOURCE_TYPES


@pytest.mark.asyncio
@patch(
    "app.data.connection_service._snowflake_connect",
    side_effect=ConnectionTestError("Snowflake driver is not installed", code="DRIVER_MISSING"),
)
async def test_a_missing_snowflake_driver_is_not_a_success(_mock_connect) -> None:
    result = await run_connection_test(
        "snowflake",
        {
            "account": "xy12345.us-east-1",
            "username": "user",
            "password": "pass",
            "warehouse": "WH",
            "database": "DB",
        },
    )
    assert result["success"] is False
    assert result.get("driverPending") is True


@pytest.mark.asyncio
async def test_validation_error_for_missing_fields() -> None:
    with pytest.raises(ConnectionTestError) as exc:
        await run_connection_test("bigquery", {"project_id": "demo"})
    assert exc.value.code == "VALIDATION_ERROR"


def test_config_from_encrypted_blob_json_and_legacy_string() -> None:
    assert config_from_encrypted_blob('{"host":"db","database":"main"}')["host"] == "db"
    assert config_from_encrypted_blob("postgresql://u:p@host/db")["connection_string"].startswith("postgresql://")


def _filled(type_id: str) -> dict:
    """Every detail this kind asks for. The address answers nobody."""
    return {f["key"]: f.get("default") or ("{}" if f["type"] == "textarea" else "http://127.0.0.1:9") for f in DATA_SOURCE_TYPES[type_id]["connection_fields"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("type_id", sorted(t for t in DATA_SOURCE_TYPES if not can_connect(t)))
async def test_a_kind_nothing_contacts_never_passes_its_check(type_id: str) -> None:
    result = await run_connection_test(type_id, _filled(type_id))
    assert result["success"] is False and "can't connect" in result["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("type_id", sorted(t for t in DATA_SOURCE_TYPES if can_connect(t)))
async def test_a_kind_said_to_be_available_is_really_contacted(type_id: str, monkeypatch) -> None:
    contacted = []

    def check(name):
        async def _check(*_a, **_k):
            contacted.append(name)
            return {"success": True}

        return _check

    for name in ("postgresql", "mysql", "mongodb", "snowflake", "bigquery", "http_url", "redis", "saas_connector"):
        monkeypatch.setattr(connection_service, f"_test_{name}", check(name))
    if type_id == "linear":

        class Down:
            def __init__(self, **_k):
                contacted.append("linear")
                raise ConnectionError

        monkeypatch.setattr(connection_service.httpx, "AsyncClient", Down)
        with pytest.raises(ConnectionError):
            await run_connection_test(type_id, _filled(type_id))
    else:
        await run_connection_test(type_id, _filled(type_id), client=object(), org_id="o1")
    assert len(contacted) == 1


def _answering(monkeypatch, answer):
    """The real check and the real HTTP client, with the far side answering from `answer(request)`."""
    asked = []

    def far_side(request):
        asked.append(request)
        return answer(request)

    real = connection_service.httpx.AsyncClient
    monkeypatch.setattr(connection_service.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(far_side), **k))
    return asked


@pytest.mark.asyncio
@pytest.mark.parametrize("type_id,config,expected,path", [
    ("elasticsearch", {"url": "https://x.test", "api_key": "k1"}, "ApiKey k1", "/"),
    ("elasticsearch", {"url": "https://x.test", "username": "u", "password": "p"}, "Basic dTpw", "/"),
    ("weaviate", {"url": "https://x.test/v1/", "api_key": "k1"}, "Bearer k1", "/v1/meta"),
    ("qdrant", {"url": "https://x.test/", "api_key": "k1"}, "Bearer k1", "/collections"),
    ("rest_api", {"base_url": "https://x.test", "auth_header": "Token k1"}, "Token k1", "/"),
    ("graphql", {"endpoint": "https://x.test/graphql", "auth_header": "Bearer k1"}, "Bearer k1", "/graphql"),
])
async def test_the_saved_sign_in_is_used_and_a_wrong_one_is_not_a_success(type_id, config, expected, path, monkeypatch) -> None:
    def answer(request):
        right = request.headers.get("authorization") == expected
        return httpx.Response(200 if right else 401, json={"data": {"__typename": "Query"}})

    asked = _answering(monkeypatch, answer)
    right = await run_connection_test(type_id, config)
    assert (right["success"], right["signInChecked"], right["message"]) == (True, True, "The sign-in works.")
    assert asked[0].url.path == path
    wrong = await run_connection_test(type_id, {k: v.replace("k1", "k2").replace("p", "q") if k in {"api_key", "auth_header", "password"} else v for k, v in config.items()})
    assert wrong["success"] is False and "refused the sign-in" in wrong["message"]
    none = await run_connection_test(type_id, {k: v for k, v in config.items() if k in {"url", "base_url", "endpoint"}})
    assert none["success"] is False and "needs a sign-in" in none["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("type_id,status,body,works", [
    ("rest_api", 404, {}, True),  # Many have nothing at their base address.
    ("rest_api", 503, {}, False),
    ("rest_api", 403, {}, True),  # A good key gets this where nothing is routed at the address itself.
    ("elasticsearch", 403, {}, True),  # And one that may only read some indices.
    ("rest_api", 401, {}, False),
    ("qdrant", 403, {}, False),
    ("elasticsearch", 404, {}, False),
    ("graphql", 200, {"data": {"__typename": "Query"}}, True),
    ("graphql", 200, {"errors": [{"message": "not signed in"}]}, False),
    ("graphql", 200, None, False),  # A web page.
])
async def test_an_answer_that_shows_it_would_not_work_is_not_a_success(type_id, status, body, works, monkeypatch) -> None:
    _answering(monkeypatch, lambda _r: httpx.Response(status, text="<html>") if body is None else httpx.Response(status, json=body))
    key = {"rest_api": "base_url", "graphql": "endpoint"}.get(type_id, "url")
    result = await run_connection_test(type_id, {key: "https://x.test"})
    assert result["success"] is works and result["signInChecked"] is (works and status == 200)


@pytest.mark.asyncio
@pytest.mark.parametrize("type_id", ["rest_api", "graphql", "elasticsearch", "weaviate", "qdrant"])
async def test_an_address_open_to_everyone_says_nothing_about_the_sign_in(type_id, monkeypatch) -> None:
    without = [200]
    _answering(monkeypatch, lambda r: httpx.Response(200 if "authorization" in r.headers else without[0], json={"data": {"__typename": "Query"}}))
    key = {"rest_api": "base_url", "graphql": "endpoint"}.get(type_id, "url")
    result = await run_connection_test(type_id, {key: "https://x.test", "auth_header": "Bearer wrong", "api_key": "wrong"})
    assert result["success"] and not result["signInChecked"] and "without a sign-in too" in result["message"]
    for other in (404, 429, 500):  # Nor does this, and it isn't said to be open.
        without[0] = other
        result = await run_connection_test(type_id, {key: "https://x.test", "auth_header": "Bearer k", "api_key": "k"})
        assert result["success"] and not result["signInChecked"] and result["message"] == "It answers, but your sign-in couldn't be checked."


@pytest.mark.asyncio
@pytest.mark.parametrize("who_am_i,checked", [(200, True), (404, False), (500, False)])
async def test_a_limited_elasticsearch_key_is_checked_by_asking_whose_it_is(who_am_i, checked, monkeypatch) -> None:
    asked = _answering(monkeypatch, lambda r: httpx.Response(who_am_i if r.url.path == "/_security/_authenticate" else 403, json={}))
    result = await run_connection_test("elasticsearch", {"url": "https://x.test/", "api_key": "k1"})
    assert result["success"] and result["signInChecked"] is checked and ("couldn't be checked" in result["message"]) is not checked
    assert [r.headers["authorization"] for r in asked] == ["ApiKey k1"] * 2


@pytest.mark.asyncio
async def test_an_elasticsearch_key_nobody_owns_is_refused(monkeypatch) -> None:
    _answering(monkeypatch, lambda r: httpx.Response(401 if r.url.path == "/_security/_authenticate" else 403, json={}))
    result = await run_connection_test("elasticsearch", {"url": "https://x.test/", "api_key": "k1"})
    assert not result["success"] and not result["signInChecked"] and "refused the sign-in (HTTP 401)" in result["message"]


@pytest.mark.asyncio
async def test_the_sign_in_is_not_passed_to_another_site(monkeypatch) -> None:
    asked = _answering(monkeypatch, lambda r: httpx.Response(302, headers={"location": "https://other.test/"}) if r.url.host == "x.test" else httpx.Response(200, json={}))
    await run_connection_test("qdrant", {"url": "https://x.test", "api_key": "k1"})
    assert [(r.url.host, "authorization" in r.headers) for r in asked][:2] == [("x.test", True), ("other.test", False)]


@pytest.mark.asyncio
async def test_a_key_that_cannot_be_sent_says_so(monkeypatch) -> None:
    asked = _answering(monkeypatch, lambda _r: httpx.Response(200, json={}))
    with pytest.raises(connection_service.ConnectionTestError, match="can't be sent"):
        await run_connection_test("qdrant", {"url": "https://x.test", "api_key": "“k1”"})
    assert not asked


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["schema", "saved", "new"])
async def test_a_source_that_is_down_is_a_plain_reason_not_our_failure(monkeypatch, route) -> None:
    """Its own words can hold the address, so they stay in no answer."""
    from uuid import uuid4

    from fastapi import HTTPException

    from app.routers import sources

    async def down(*_args, **_kwargs):
        raise OSError("db.secret.test:5432 refused password hunter2")

    monkeypatch.setattr(connection_service, "_discover_postgresql_schema", down)
    monkeypatch.setattr(connection_service, "_test_postgresql", down)
    monkeypatch.setattr(sources, "shared_service_client", lambda *_a: object())
    monkeypatch.setattr(sources, "get_source", lambda *_a, **_k: {"type": "postgresql", "connection_string_encrypted": "x"})
    monkeypatch.setattr(sources, "decrypt_value", lambda *_a: "postgresql://u:p@db.secret.test/main")
    settings = type("S", (), {"encryption_key": "k"})()
    config = _filled("postgresql")
    with pytest.raises(HTTPException) as refused:
        if route == "schema":
            await sources.get_source_schema_route(uuid4(), {}, "o1", "production", settings)
        elif route == "saved":
            await sources.test_existing_source_route(uuid4(), {}, "o1", "production", settings)
        else:
            await sources.test_source_connection_route(sources.SourceTestRequest(typeId="postgresql", config=config), {}, "o1", "production", settings)
    assert refused.value.status_code == 400
    assert "could not be reached" in str(refused.value.detail)
    assert "secret" not in str(refused.value.detail) and "hunter2" not in str(refused.value.detail)


@pytest.mark.asyncio
async def test_a_question_the_source_refuses_says_so(monkeypatch) -> None:
    from unittest.mock import AsyncMock

    from app.data import query_layer

    monkeypatch.setattr(query_layer, "discover_schema", AsyncMock(return_value={"tables": []}))
    monkeypatch.setattr(query_layer, "generate_sql_from_question", AsyncMock(return_value="select 1"))
    monkeypatch.setattr(query_layer, "execute_readonly_sql", AsyncMock(side_effect=RuntimeError('column "x" does not exist')))
    ask = dict(type_id="postgresql", config={}, question="How many?", settings=None)
    with pytest.raises(ConnectionTestError, match="could not answer that question"):
        await query_layer.natural_language_query(**ask)
    # A fault of ours in between stays ours.
    monkeypatch.setattr(query_layer, "generate_sql_from_question", AsyncMock(side_effect=RuntimeError("ours")))
    with pytest.raises(RuntimeError, match="ours"):
        await query_layer.natural_language_query(**ask)


@pytest.mark.parametrize(("kind", "fault"), [("notion", RuntimeError), ("bigquery", ImportError), ("postgresql", NameError)])
def test_a_fault_of_ours_is_still_ours(kind, fault) -> None:
    with pytest.raises(fault, match="ours"), connection_service.answering(kind):
        raise fault("ours")
