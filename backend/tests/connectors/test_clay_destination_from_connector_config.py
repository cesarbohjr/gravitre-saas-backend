"""Clay record pushes go only to destinations the connector's saved config names.

Network-denied: ``push_to_webhook`` is replaced, and any real HTTP client use fails the test.
"""
from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from app.connectors import clay_api

CONFIGURED = "https://app.clay.test/api/v1/webhooks/configured"
TABLE_B = "https://app.clay.test/api/v1/webhooks/table-b"
OTHER = "https://elsewhere.test/hook"
CONFIG = {"webhook_url": CONFIGURED, "webhook_secret": "test-only-secret"}
TABLES = {"tables": [{"id": "a", "webhook_url": CONFIGURED}, {"id": "b", "webhook_url": TABLE_B}],
          "webhook_secret": "test-only-secret"}
RECORDS = [{"email": "lead@example.test"}]


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def _deny(*_a, **_k):
        raise AssertionError("network use in a network-denied test")

    monkeypatch.setattr(httpx, "Client", _deny)


def _push():
    return patch.object(clay_api, "push_to_webhook", return_value={"submitted": 1})


@pytest.mark.parametrize("config", [CONFIG, TABLES])
@pytest.mark.parametrize("supplied", [OTHER, CONFIGURED + "/extra", " https://elsewhere.test/hook "])
def test_an_unconfigured_destination_sends_nothing(config, supplied):
    with _push() as send, pytest.raises(clay_api.ClayAPIError, match="nothing was sent") as exc:
        clay_api.request_enrichment("k", config, records=RECORDS, webhook_url=supplied)
    send.assert_not_called()
    assert exc.value.status_code == 400


@pytest.mark.parametrize("config, supplied", [(CONFIG, CONFIGURED), (TABLES, TABLE_B), (TABLES, f" {CONFIGURED} ")])
def test_a_configured_destination_is_used(config, supplied):
    with _push() as send:
        clay_api.request_enrichment("k", config, records=RECORDS, webhook_url=supplied)
    assert send.call_args.args[0] == supplied.strip()
    assert send.call_args.kwargs["webhook_secret"] == "test-only-secret"


@pytest.mark.parametrize("config, table_id, expected", [(CONFIG, None, CONFIGURED), (TABLES, "b", TABLE_B),
                                                        (TABLES, None, CONFIGURED)])
def test_without_a_supplied_destination_the_connector_config_decides(config, table_id, expected):
    with _push() as send:
        clay_api.request_enrichment("k", config, records=RECORDS, table_id=table_id)
    assert send.call_args.args[0] == expected


def test_the_webhook_secret_only_goes_to_a_configured_url():
    with _push() as send, pytest.raises(clay_api.ClayAPIError):
        clay_api.request_enrichment("k", CONFIG, records=RECORDS, webhook_url=OTHER)
    send.assert_not_called()


def test_leads_push_with_an_unconfigured_destination_sends_nothing():
    from types import SimpleNamespace

    from app.services import clay_tools
    from app.services.tool_types import ToolValidationError

    ctx = SimpleNamespace(run_id="r1", settings=SimpleNamespace(disable_connectors=False), connector_id=None,
                          client=None, org_id="o1", environment_name="default")
    with patch.object(clay_tools, "_session", return_value=("c1", "k", dict(CONFIG))), _push() as send, \
            pytest.raises(ToolValidationError, match="nothing was sent"):
        clay_tools._exec_leads_push(ctx, {"records": RECORDS, "webhook_url": OTHER})
    send.assert_not_called()


def test_configured_webhook_urls_lists_tables_and_connector_level():
    assert clay_api.configured_webhook_urls({**TABLES, "webhookUrl": OTHER}) == frozenset({CONFIGURED, TABLE_B, OTHER})
    assert clay_api.configured_webhook_urls({}) == frozenset()
