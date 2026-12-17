"""Provider-shaped offline qualification for existing-record open pipeline evidence."""
from unittest.mock import patch
import pytest
from app.connectors import salesforce as sf
from app.services.capability_availability import enforce_capability_parameters
from app.services.tool_types import ToolValidationError
from app.workflows.handlers import _listed_record_ids

OPEN = sf.canonical_salesforce_id("006000000000001", "006")
CLOSED = sf.canonical_salesforce_id("006000000000002", "006")
UNKNOWN = sf.canonical_salesforce_id("006000000000003", "006")
DUPLICATE = sf.canonical_salesforce_id("006000000000004", "006")
INACTIVE = sf.canonical_salesforce_id("006000000000005", "006")
AMBIGUOUS = sf.canonical_salesforce_id("006000000000006", "006")

def row(record, stage="Qualified", closed=False):
    return {"Id": record, "StageName": stage, "IsClosed": closed, "NextStep": "Call buyer"}

def stage(name, closed=False, active=True):
    return {"ApiName": name, "IsClosed": closed, "IsActive": active}

def page(records, *, total=None, done=True, cursor=None):
    return {"records": records, "totalSize": len(records) if total is None else total, "done": done,
            **({"nextRecordsUrl": cursor} if cursor else {})}

def test_open_census_is_paginated_and_only_returns_unique_verified_provider_ids():
    rows = [row(OPEN), row(CLOSED, closed=True), row(UNKNOWN, "Unknown"), row(DUPLICATE),
            row(INACTIVE, "Inactive"), row(AMBIGUOUS, "Ambiguous"), row(DUPLICATE)]
    responses = [
        page(rows[:4], total=len(rows), done=False, cursor="/services/data/v59.0/query/locator-4"),
        page(rows[4:], total=len(rows)),
        page([stage("Qualified"), stage("Inactive", active=False),
              stage("Ambiguous"), stage("Ambiguous", closed=True)]),
    ]
    with patch.object(sf, "_request", side_effect=responses) as request:
        data = sf.read_open_opportunities("https://fixture.invalid", "token", max_records=50)
    assert data["results"] == [rows[0]]
    assert data["coverage"]["complete"] is True and data["coverage"]["excluded"] == 6
    assert _listed_record_ids(data) == {OPEN}
    assert [call.args[:4] for call in request.call_args_list] == [
        ("GET", "https://fixture.invalid", "token", "/query"),
        ("GET", "https://fixture.invalid", "token", "/query/locator-4"),
        ("GET", "https://fixture.invalid", "token", "/query"),
    ]
    assert "WHERE IsClosed = false" in request.call_args_list[0].kwargs["params"]["q"]
    assert "OpportunityStage" in request.call_args_list[2].kwargs["params"]["q"]

@pytest.mark.parametrize("cursor", ["https://other.invalid/services/data/v59.0/query/a",
    "/services/data/v59.0/query/../x", "/services/data/v60.0/query/a",
    "/services/data/v59.0/query/a?redirect=x", None])
def test_untrusted_cursor_never_follows(cursor):
    with patch.object(sf, "_request", return_value=page([row(OPEN)], total=2, done=False, cursor=cursor)) as request:
        with pytest.raises(sf.SalesforceAPIError):
            sf.query_soql_all("https://fixture.invalid", "token", "SELECT Id FROM Opportunity", max_records=10)
    assert request.call_count == 1

def test_repeated_cursor_and_inconsistent_final_count_are_refused():
    first = page([row(OPEN)], total=3, done=False, cursor="/services/data/v59.0/query/a")
    with patch.object(sf, "_request", side_effect=[first, first]) as request:
        with pytest.raises(sf.SalesforceAPIError, match="cursor"):
            sf.query_soql_all("https://fixture.invalid", "token", "SELECT Id FROM Opportunity", max_records=10)
    assert request.call_count == 2
    with patch.object(sf, "_request", return_value=page([row(OPEN)], total=3)):
        with pytest.raises(sf.SalesforceAPIError, match="count"):
            sf.query_soql_all("https://fixture.invalid", "token", "SELECT Id FROM Opportunity", max_records=10)

@pytest.mark.parametrize("opportunities,stages", [
    (page([row(OPEN)], total=2, done=False, cursor="/services/data/v59.0/query/a"), page([stage("Qualified")])),
    (page([row(OPEN)]), page([stage("Qualified"), {}])),
    (page([row(OPEN, closed="false")]), page([stage("Qualified")])),
    (page([row(OPEN)]), page([stage("Qualified", closed="false")])),
    (page([row(OPEN)]), page([stage("Qualified", active=False)])),
    (page([row("006fake")]), page([stage("Qualified")])),
])
def test_incomplete_or_unqualified_evidence_cannot_select_a_write(opportunities, stages):
    with patch.object(sf, "_request", side_effect=[opportunities, stages]):
        result = sf.read_open_opportunities("https://fixture.invalid", "token", max_records=1)
    assert result["results"] == []
    assert _listed_record_ids(result) == set()

def test_capability_cannot_be_overridden_to_generic_read():
    assert enforce_capability_parameters("crm.pipeline.open.read", {"max_records": 20}) == {
        "max_records": 20, "open_only": True}
    for bad in (False, "true", 1, None):
        with pytest.raises(ToolValidationError):
            enforce_capability_parameters("crm.pipeline.open.read", {"open_only": bad})

def test_provider_ids_are_case_checked_and_never_inferred():
    id1 = sf.canonical_salesforce_id("006ABC000000001", "006")
    id2 = sf.canonical_salesforce_id("006abc000000001", "006")
    assert id1.lower() != id2.lower()
    assert sf.valid_opportunity_id(id1) and sf.valid_opportunity_id(id2)
    assert not sf.valid_opportunity_id(id1[:15])
    assert not sf.valid_opportunity_id(id1[:-1] + "5")
