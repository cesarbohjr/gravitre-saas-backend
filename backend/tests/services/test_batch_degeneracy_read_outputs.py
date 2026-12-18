"""Run honesty: batch degeneracy judges produced batches, not provider reads (#638 7683533657).

A CRM search returns stored records; every live HubSpot deal carries ``archived: false``, so a
read of an ordinary pipeline is not a degenerate output. Writes, enrichment, list population,
generation and unlabelled outputs are still assessed, each under its own step's action.
"""
from __future__ import annotations

import pytest

from app.services.batch_degeneracy import degeneracy_applies_to_action
from app.services.list_populate_honesty import apply_connector_run_honesty

DEALS = [{"id": str(1000 + i), "dealname": f"Deal {i}", "amount": 1000 + i, "archived": False,
          "pipeline": "default"} for i in range(91)]
SAME_ENRICHED = [{"email": f"p{i}@example.test", "company": "Acme"} for i in range(10)]


def _step(action, records):
    return {"status": "completed", "output_snapshot": {"invoke_action": action, "records": records}}


def test_an_ordinary_crm_read_does_not_flag_the_run():
    status, reason = apply_connector_run_honesty(
        status="completed", step_rows=[_step("hubspot.deals.search", DEALS)], output_refs=[])
    assert (status, reason) == ("completed", None)


def test_a_read_followed_by_a_write_is_judged_per_step():
    steps = [_step("hubspot.deals.search", DEALS), _step("hubspot.deals.update", [{"id": "1000", "amount": 16000}])]
    _status, reason = apply_connector_run_honesty(status="completed", step_rows=steps, output_refs=[])
    assert reason is None or not reason.startswith("batch_degeneracy"), reason


@pytest.mark.parametrize("action", ["clay.enrich", "apollo.people.enrich", "hubspot.contacts.create", None, "",
                                    "gravitre.content.generate"])
def test_produced_batches_are_still_assessed(action):
    status, reason = apply_connector_run_honesty(
        status="completed", step_rows=[_step(action, SAME_ENRICHED)], output_refs=[])
    assert status == "flagged_for_review" and reason == "batch_degeneracy:identical_value_dominance:company"


@pytest.mark.parametrize("action, applies", [
    ("hubspot.deals.search", False), ("hubspot.contacts.get", False), ("salesforce.leads.list", False),
    ("hubspot.deals.update", True), ("clay.enrich", True), ("hubspot.lists.add_contact", True),
    ("x.content.generate", True), (None, True), ("", True),
])
def test_only_known_pure_reads_are_exempt(action, applies):
    assert degeneracy_applies_to_action(action) is applies


def test_an_unlabelled_output_never_inherits_a_reads_exemption():
    """Nexus 7683652173: only a payload's own label exempts it, never the run's first ref's action."""
    read_ref = {"invoke_action": "hubspot.deals.search", "records": DEALS[:5]}
    unlabelled = {"status": "completed", "output_snapshot": {"records": [{"body": "same text"} for _ in range(40)]}}
    status, reason = apply_connector_run_honesty(
        status="completed", step_rows=[unlabelled], output_refs=[read_ref])
    assert status == "flagged_for_review" and reason == "batch_degeneracy:identical_value_dominance:body"


def test_an_unlabelled_output_ref_is_assessed_too():
    refs = [{"invoke_action": "hubspot.deals.search", "records": DEALS[:5]},
            {"records": [{"body": "same text"} for _ in range(40)]}]
    status, _reason = apply_connector_run_honesty(status="completed", step_rows=[], output_refs=refs)
    assert status == "flagged_for_review"
