from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from app.connectors.hubspot import (
    HubSpotAPIError,
    create_contact,
    create_deal,
    search_contacts,
)


def test_create_contact():
    with patch("app.connectors.hubspot._request") as mock_req:
        mock_req.return_value = {"id": "c-new", "properties": {"email": "new@example.com"}}
        out = create_contact("token", {"email": "new@example.com", "firstname": "Ada"})
    assert out["id"] == "c-new"
    assert mock_req.call_args[0][0] == "POST"


def test_search_contacts_requires_filters():
    with pytest.raises(HubSpotAPIError, match="filter_groups"):
        search_contacts("token", filter_groups=None)


def test_create_deal_associates_contact_in_one_request():
    with patch("app.connectors.hubspot._request", return_value={"id": "deal-9"}) as request:
        assert create_deal("token", {"dealname": "Acme"}, contact_id="101") == {"id": "deal-9"}
    request.assert_called_once_with("POST", "/crm/v3/objects/deals", "token", retries=0, json_body={
        "properties": {"dealname": "Acme"},
        "associations": [{"to": {"id": "101"}, "types": [
            {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}
        ]}],
    })


def test_create_deal_without_contact_keeps_legacy_shape():
    with patch("app.connectors.hubspot._request") as request:
        create_deal("token", {"dealname": "Acme"})
    request.assert_called_once_with("POST", "/crm/v3/objects/deals", "token", retries=0,
                                    json_body={"properties": {"dealname": "Acme"}})


@pytest.mark.parametrize("contact", ["", "-1", "0", "other-account:101", "١"])
def test_create_deal_invalid_contact_refuses_before_dispatch(contact):
    with patch("app.connectors.hubspot._request") as request:
        with pytest.raises(HubSpotAPIError, match="contact_id"):
            create_deal("token", {"dealname": "Acme"}, contact_id=contact)
    request.assert_not_called()


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("lost response"), 429, 500, 502, 503])
def test_create_deal_never_retransmits_an_ambiguous_write(failure):
    with patch("app.connectors.hubspot.httpx.Client.request") as request:
        if isinstance(failure, Exception):
            request.side_effect = failure
        else:
            request.return_value = httpx.Response(failure, json={})
        with pytest.raises(HubSpotAPIError):
            create_deal("token", {"dealname": "Acme"}, contact_id="101")
    assert request.call_count == 1
