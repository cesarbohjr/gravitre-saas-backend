"""A kind of source Gravitre can't contact is never added, called connected, or alerted about."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.routers import sources
from app.services import source_sync_service

SETTINGS = SimpleNamespace(encryption_key="k" * 32)


def test_the_list_says_which_can_be_added():
    said = {t["id"]: t["canConnect"] for t in sources.list_source_types_route({}, None, None)["types"]}
    assert said["postgresql"] and said["bigquery"] and said["google_sheets"]
    assert not said["csv_upload"] and not said["s3"] and not said["redshift"]


def test_it_is_refused_before_anything_is_saved(monkeypatch):
    monkeypatch.setattr(sources, "shared_service_client", lambda *_a: pytest.fail("nothing may be saved"))
    body = sources.SourceCreateRequest(name="files", type="CSV / Excel upload", typeId="csv_upload", config={"file_url": "x"})
    with pytest.raises(HTTPException) as refused:
        sources.create_source_route(body, ({"user_id": "u1"}, "o1"), "production", SETTINGS)
    assert refused.value.status_code == 400 and "can't connect" in str(refused.value.detail)


@pytest.mark.parametrize(("type_id", "shown"), [("csv_upload", "unknown"), ("postgresql", "connected"), (None, "connected"), ("some_document", "connected")])
def test_one_saved_earlier_is_not_shown_as_connected(type_id, shown):
    row = {"id": "s1", "type": "x", "status": "connected", "metadata": {"typeId": type_id}}
    said = sources._serialize_source_row(row, environment_name="production", settings=SETTINGS)
    assert said["status"] == shown and said["canConnect"] is (shown == "connected")
    assert row["status"] == "connected"


def test_checking_one_changes_nothing_and_alerts_nobody():
    client = MagicMock()
    row = {"id": "s1", "type": "S3", "status": "connected", "metadata": {"typeId": "s3"}}
    said = asyncio.run(source_sync_service.sync_source_row(client, SETTINGS, org_id="o1", row=row, environment="production", actor_id="u1"))
    assert said["success"] is False and said["status"] == "unknown" and "Amazon S3" in said["error"]
    assert not client.mock_calls
