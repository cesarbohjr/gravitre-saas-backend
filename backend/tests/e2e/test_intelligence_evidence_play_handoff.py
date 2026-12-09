"""Offline evidence -> canonical Play -> approvals -> outcome lookup contract."""
from unittest.mock import AsyncMock, MagicMock, patch
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from app.services.intelligence_evidence_recommendations import build_evidence_recommendations
from app.routers import intelligence_overview as overview


def fixtures():
    rows = [
        {"org_id": "org-a", "connector_id": "crm", "object_type": "contact", "external_id": "c1"},
        {"org_id": "org-a", "connector_id": "support", "object_type": "contact", "external_id": "u1"},
    ]
    matches = [{
        "org_id": "org-a", "identity_kind": "email", "identity_hash": "a" * 64,
        "match_status": "verified_key",
        "record_references": [
            {"connector_id": "crm", "object_type": "contact", "external_id": "c1"},
            {"connector_id": "support", "object_type": "contact", "external_id": "u1"},
        ],
    }]
    return rows, matches


def test_grounded_recommendation_has_provenance_but_no_fabricated_benefit():
    rows, matches = fixtures()
    recs = build_evidence_recommendations(rows, matches, org_id="org-a")
    assert len(recs) == 1
    item = recs[0]
    assert item["recommended_play_key"] == "customer-rescue"
    assert item["approval_required"]
    assert item["business_impact"] is None
    assert item["outcome_verified"] is False
    assert len(item["sources"]) == 2


def test_cross_tenant_and_missing_source_evidence_fail_closed():
    rows, matches = fixtures()
    assert build_evidence_recommendations(rows, matches, org_id="org-b") == []
    assert build_evidence_recommendations(rows[:1], matches, org_id="org-a") == []


@pytest.mark.asyncio
async def test_approved_handoff_calls_canonical_play_runner_not_direct_write(monkeypatch):
    rows, matches = fixtures()
    recommendation = build_evidence_recommendations(rows, matches, org_id="org-a")[0]
    monkeypatch.setattr(overview, "_verified_evidence_recommendations",
                        lambda db, org: [recommendation] if org == "org-a" else [])
    client = MagicMock()
    client.table.return_value.insert.return_value.execute.return_value = SimpleNamespace(data=[{"id": "handoff-1"}])
    client.table.return_value.update.return_value.eq.return_value.eq.return_value.execute.return_value = SimpleNamespace(data=[{"id": "handoff-1"}])
    monkeypatch.setattr(overview, "_db", lambda _: client)
    play_response = {"playRunId": "play-run-1", "status": "awaiting_approval", "workflowRuns": [
        {"approvalRequired": True, "status": "pending_approval"}]}
    with patch("app.routers.plays.run_play", new_callable=AsyncMock, return_value=play_response) as runner:
        result = await overview.execute_evidence_recommendation(
            recommendation["id"], overview.RecommendationPlayRequest(installation_id="install-a"),
            "org-a", ({"user_id": "admin-a"}, "org-a", "admin"), "production", object())
    assert runner.await_count == 1
    assert runner.await_args.args[0] == "customer-rescue"
    assert result["playRun"] == play_response
    assert result["handoffId"] == "handoff-1"
    client.table.return_value.insert.assert_called_once()
    assert result["verifiedBusinessOutcome"] is False
    assert result["outcomesHref"] == "/api/plays/customer-rescue/outcomes"


@pytest.mark.asyncio
async def test_unrecognized_recommendation_never_invokes_execution(monkeypatch):
    monkeypatch.setattr(overview, "_db", lambda _: object())
    monkeypatch.setattr(overview, "_verified_evidence_recommendations", lambda *_: [])
    with patch("app.routers.plays.run_play", new_callable=AsyncMock) as runner:
        with pytest.raises(HTTPException) as exc:
            await overview.execute_evidence_recommendation(
                "from-other-tenant", overview.RecommendationPlayRequest(installation_id="install-a"),
                "org-a", ({"user_id": "admin-a"}, "org-a", "admin"), "production", object())
    assert exc.value.status_code == 404
    runner.assert_not_awaited()


def test_outcome_readback_does_not_upgrade_unverified_event(monkeypatch):
    client = MagicMock()
    response = SimpleNamespace(data=[{
        "id": "link-1", "org_id": "org-a", "recommendation_id": "r-1",
        "play_key": "customer-rescue", "play_run_id": "play-1",
        "workflow_run_ids": ["workflow-1"], "status": "submitted",
    }])
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = response
    monkeypatch.setattr(overview, "_db", lambda _: client)
    with patch("app.plays.outcomes.list_play_business_results", return_value=[{
        "id": "outcome-1", "workflow_run_id": "workflow-1",
        "metadata": {"verification_state": "PENDING VERIFICATION"},
    }]), patch("app.plays.evidence.build_play_evidence_chain") as evidence:
        result = overview.evidence_recommendation_handoffs(
            "r-1", "org-a", ({"sub": "member"}, "org-a", "member"), object())
    assert result["count"] == 1
    assert result["handoffs"][0]["verifiedBusinessOutcome"] is False
    evidence.assert_not_called()


def test_outcome_readback_requires_real_source_evidence(monkeypatch):
    client = MagicMock()
    response = SimpleNamespace(data=[{
        "id": "link-1", "org_id": "org-a", "recommendation_id": "r-1",
        "play_key": "customer-rescue", "play_run_id": "play-1",
        "workflow_run_ids": ["workflow-1"], "status": "submitted",
    }])
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = response
    monkeypatch.setattr(overview, "_db", lambda _: client)
    event = {
        "id": "outcome-1", "workflow_run_id": "workflow-1",
        "metadata": {"verification_state": "VERIFIED SUCCESS"},
    }
    with patch("app.plays.outcomes.list_play_business_results", return_value=[event]), patch(
        "app.plays.evidence.build_play_evidence_chain", return_value=None
    ):
        result = overview.evidence_recommendation_handoffs(
            "r-1", "org-a", ({"sub": "member"}, "org-a", "member"), object())
    assert result["handoffs"][0]["verifiedBusinessOutcome"] is False
    with patch("app.plays.outcomes.list_play_business_results", return_value=[event]), patch(
        "app.plays.evidence.build_play_evidence_chain", return_value={"verification": {"verified": True, "state": "VERIFIED SUCCESS", "method": "provider_readback"}, "sourceRecords": [{"system": "hubspot", "record_id": "rec-1"}], "metric": {"key": "retained_accounts", "baseline": 1, "result": 2}}
    ):
        result = overview.evidence_recommendation_handoffs(
            "r-1", "org-a", ({"sub": "member"}, "org-a", "member"), object())
    assert result["handoffs"][0]["verifiedBusinessOutcome"] is True


@pytest.mark.asyncio
async def test_duplicate_recommendation_preclaim_blocks_canonical_runtime(monkeypatch):
    rows, matches = fixtures()
    rec = build_evidence_recommendations(rows, matches, org_id="org-a")[0]
    db = MagicMock()
    db.table.return_value.insert.return_value.execute.side_effect = RuntimeError("duplicate")
    monkeypatch.setattr(overview, "_verified_evidence_recommendations", lambda *_: [rec])
    monkeypatch.setattr(overview, "_db", lambda _: db)
    with patch("app.routers.plays.run_play", new_callable=AsyncMock) as runner:
        with pytest.raises(HTTPException) as exc:
            await overview.execute_evidence_recommendation(
                rec["id"], overview.RecommendationPlayRequest(installation_id="install-a"),
                "org-a", ({"user_id": "admin-a"}, "org-a", "admin"), "production", object())
    assert exc.value.status_code == 409
    runner.assert_not_awaited()


def test_runtime_feed_ranks_exact_keys_before_provisional_matches(monkeypatch):
    rows, matches = fixtures()
    # Legacy opaque-ID ordering puts the domain candidate ahead of the exact
    # match. Candidate copy must not imply customer identity has been verified.
    candidate = {**matches[0], "identity_kind": "domain", "identity_hash": "c" * 64,
                 "match_status": "candidate"}
    exact = matches[0]
    client = MagicMock()
    storage = {
        "intelligence_history_records": rows,
        "intelligence_entity_matches": [candidate, exact],
    }
    def table(name):
        query = MagicMock()
        query.select.return_value.eq.return_value.limit.return_value.execute.side_effect = (
            lambda: SimpleNamespace(data=storage[name])
        )
        return query

    client.table.side_effect = table
    monkeypatch.setattr(overview, "_db", lambda _: client)
    rendered = overview.evidence_recommendations("org-a", ({}, "org-a", "member"), object())
    exact_row, candidate_row = rendered["recommendations"]
    assert exact_row["finding"]["evidence_strength"] == "exact_key"
    assert candidate_row["finding"]["evidence_strength"] == "candidate"
    assert "possible match" in candidate_row["description"]
    assert "exact identity" not in candidate_row["description"]
    assert all(row["business_impact"] is None and row["advisory_only"]
               and row["approval_required"] and not row["outcome_verified"]
               for row in rendered["recommendations"])
    storage["intelligence_entity_matches"].reverse()
    assert overview.evidence_recommendations("org-a", ({}, "org-a", "member"), object()) == rendered


def test_duplicate_evidence_does_not_multiply_or_override_recommendations():
    rows, matches = fixtures()
    exact = matches[0]
    reversed_copy = {**exact, "record_references": exact["record_references"][::-1]}
    conflict = {**exact, "match_status": "conflict"}
    assert len(build_evidence_recommendations(rows, [exact, reversed_copy], org_id="org-a")) == 1
    assert build_evidence_recommendations(rows, [exact, conflict], org_id="org-a") == []
    assert build_evidence_recommendations(rows, [conflict, exact], org_id="org-a") == []


def test_partial_reference_and_invalid_identity_do_not_become_strong_evidence():
    rows, matches = fixtures()
    exact = matches[0]
    partial = {**exact, "record_references": [*exact["record_references"], None]}
    domain_as_exact = {**exact, "identity_kind": "domain"}
    malformed_digest = {**exact, "identity_hash": "g" * 64}
    for invalid in (partial, domain_as_exact, malformed_digest):
        assert build_evidence_recommendations(rows, [invalid], org_id="org-a") == []


def test_connector_breadth_breaks_ties_only_within_evidence_tier():
    rows, matches = fixtures()
    third = {"org_id": "org-a", "connector_id": "billing", "object_type": "customer", "external_id": "b1"}
    other = [{**row, "external_id": f'{row["external_id"]}-2'} for row in rows]
    full = {**matches[0], "identity_hash": "b" * 64, "record_references": [*other, third]}
    few = matches[0]
    ranked = build_evidence_recommendations([*rows, *other, third], [few, full], org_id="org-a")
    assert [row["finding"]["record_count"] for row in ranked] == [3, 2]

def test_disagreeing_exact_keys_cannot_recommend_the_same_record():
    rows, matches = fixtures()
    original = matches[0]
    other = [{**row, "external_id": f'{row["external_id"]}-2'} for row in rows]
    disputed = {**original, "identity_hash": "b" * 64,
                "record_references": [rows[0], other[1]]}
    independent = {**original, "identity_hash": "c" * 64,
                   "record_references": [{**row, "external_id": f'{row["external_id"]}-3'} for row in other]}
    observed = [*rows, *other, *independent["record_references"]]
    expected = build_evidence_recommendations(observed, [independent], org_id="org-a")
    assert len(expected) == 1
    assert build_evidence_recommendations(observed, [original, disputed, independent], org_id="org-a") == expected
    assert build_evidence_recommendations(observed, [independent, disputed, original], org_id="org-a") == expected
    assert len(build_evidence_recommendations(
        observed, [original, {**disputed, "org_id": "org-b"}], org_id="org-a",
    )) == 1


@pytest.mark.parametrize("candidate_kind", ["domain", "email"])
def test_tentative_evidence_cannot_resurface_conflicted_records(candidate_kind):
    rows, matches = fixtures()

    def record(connector, key):
        return {"connector_id": connector, "object_type": "contact", "external_id": key}

    conflict = record("billing", "c2")
    clean_a = record("crm", "c3")
    clean_b = record("support", "u3")
    rows.extend({"org_id": "org-a", **r} for r in (conflict, clean_a, clean_b))
    exact = matches[0]
    matches += [
        {**exact, "identity_hash": "b" * 64,
         "record_references": [exact["record_references"][0], conflict]},
        {**exact, "identity_hash": "c" * 64, "identity_kind": candidate_kind,
         "match_status": "candidate", "record_references": [exact["record_references"][0], clean_b]},
        {**exact, "identity_hash": "d" * 64, "identity_kind": candidate_kind,
         "match_status": "candidate", "record_references": [clean_a, clean_b]},
    ]
    feed = build_evidence_recommendations(rows, matches, org_id="org-a")
    assert len(feed) == 1
    assert feed[0]["sources"] == [clean_a, clean_b]
    assert feed[0]["finding"]["evidence_strength"] == "candidate"
    assert feed[0]["outcome_verified"] is False
    assert feed[0]["business_impact"] is None
