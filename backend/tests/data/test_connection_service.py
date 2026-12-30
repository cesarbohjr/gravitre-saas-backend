"""Tests for connection validation helpers."""
from __future__ import annotations

from unittest.mock import patch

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
