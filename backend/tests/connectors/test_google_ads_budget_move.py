"""Moving part of one campaign's daily budget to another: both change in one request, or neither does."""
from __future__ import annotations

import json

import httpx
import pytest

from app.connectors import google_ads
from app.connectors.google_ads import GoogleAdsAPIError, move_campaign_budget, read_budget_split

M = 1_000_000


@pytest.fixture
def account(monkeypatch):
    """Two campaigns as Google answers for them, kept as a request leaves them."""
    held = {n: {"campaign": {"id": n, "name": name, "status": "ENABLED"}, "campaignBudget": {"resourceName": f"customers/1/campaignBudgets/{n}", "amountMicros": str(had), "explicitlyShared": False}}
            for n, name, had in (("11", "Brand", 50 * M), ("22", "Search", 80 * M))}
    sent = []

    def google(request):
        body = json.loads(request.content)
        if request.url.path.endswith("googleAds:search"):
            assert "campaign_budget.explicitly_shared" in body["query"]
            return httpx.Response(200, json={"results": [held[next(n for n in held if f"campaign.id = {n}" in body["query"])]]})
        sent.append((request.url.path, body))
        for one in body["operations"]:
            budget = next(h["campaignBudget"] for h in held.values() if h["campaignBudget"]["resourceName"] == one["update"]["resourceName"])
            budget["amountMicros"] = one["update"]["amountMicros"]
        return httpx.Response(200, json={"results": []})

    real = httpx.Client
    monkeypatch.setattr(google_ads.httpx, "Client", lambda **_how: real(transport=httpx.MockTransport(google)))
    return held, sent


def move(amount=5 * M, had=(50 * M, 80 * M), to="22"):
    return move_campaign_budget("t", "1234567", developer_token="d", from_campaign_id="11", to_campaign_id=to, amount_micros=amount,
                                from_budget_micros=had[0], to_budget_micros=had[1])


def look(amount=5 * M, to="22"):
    return read_budget_split("t", "1234567", developer_token="d", from_campaign_id="11", to_campaign_id=to, amount_micros=amount)


def budgets(held):
    return [int(h["campaignBudget"]["amountMicros"]) // M for h in held.values()]


def test_what_it_would_change_is_read_without_changing_it(account):
    held, sent = account
    seen = look()
    assert (seen["from_campaign_name"], seen["to_campaign_name"], seen["daily_amount"], seen["from_budget_micros"], seen["to_budget_micros"]) == ("Brand", "Search", 5.0, 50 * M, 80 * M)
    assert not sent and budgets(held) == [50, 80] and "5.00 a day from Brand (now 50.00) to Search (now 80.00)" in seen["summary"]


def test_both_change_in_one_request_and_the_total_stays(account):
    held, sent = account
    done = move()
    assert len(sent) == 1 and sent[0][0].endswith("campaignBudgets:mutate") and len(sent[0][1]["operations"]) == 2 and "partialFailure" not in sent[0][1]
    assert budgets(held) == [45, 85] and not done["already_existed"]
    assert done["measured_by"] == {"from_campaign": "Brand", "to_campaign": "Search", "from_campaign_id": "11", "to_campaign_id": "22"} and done["entity_id"] == f"11:22:{50 * M}:{80 * M}:{5 * M}"


def test_asked_again_it_finds_it_done_and_changes_nothing(account):
    held, sent = account
    first, held["22"]["campaign"]["status"] = move(), "PAUSED"  # Paused since: still done.
    again = move()
    assert again["already_existed"] and again["entity_id"] == first["entity_id"] and len(sent) == 1 and budgets(held) == [45, 85]


@pytest.mark.parametrize("change, said", [
    (lambda h: h["11"]["campaignBudget"].update(amountMicros=str(60 * M)), "have changed since"),
    (lambda h: h["22"]["campaignBudget"].update(amountMicros=str(85 * M)), "have changed since"),
    (lambda h: h["11"]["campaignBudget"].update(explicitlyShared=True), "shares its budget"),
    (lambda h: h["22"]["campaignBudget"].update(resourceName="customers/1/campaignBudgets/11"), "shares its budget"),
    (lambda h: h["11"]["campaignBudget"].pop("amountMicros"), "no daily budget of its own"),
    (lambda h: h["22"]["campaign"].update(status="PAUSED"), "isn't running"),
])
def test_it_refuses_and_changes_nothing(account, change, said):
    held, sent = account
    change(held)
    with pytest.raises(GoogleAdsAPIError, match=said):
        move()
    assert not sent


@pytest.mark.parametrize("how", [{"to": "11"}, {"amount": 0}, {"amount": -5 * M}, {"amount": 50 * M}])
def test_amounts_and_campaigns_that_make_no_sense_are_refused_in_both(account, how):
    for ask in (look, move):
        with pytest.raises(GoogleAdsAPIError):
            ask(**how)
    assert not account[1]
