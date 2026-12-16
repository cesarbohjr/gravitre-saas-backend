import pytest

from app.services.play_outcome_measurement import _credited_recommendation_id


@pytest.mark.parametrize(("reco", "actioned_reco", "verified_org", "actioned_org", "counted", "state", "expected"), [
    ("r-1", "r-1", "org-a", "org-a", True, "VERIFIED SUCCESS", "r-1"),
    ("r-1", "r-2", "org-a", "org-a", True, "VERIFIED SUCCESS", None),
    ("r-1", None, "org-a", "org-a", True, "VERIFIED SUCCESS", None),
    (None, "r-1", "org-a", "org-a", True, "VERIFIED SUCCESS", None),
    ("r-1", "r-1", "org-b", "org-a", True, "VERIFIED SUCCESS", None),
    ("r-1", "r-1", "org-a", "org-b", True, "VERIFIED SUCCESS", None),
    ("r-1", "r-1", "org-a", "org-a", False, "VERIFIED SUCCESS", None),
    ("r-1", "r-1", "org-a", "org-a", "true", "VERIFIED SUCCESS", None),
    ("r-1", "r-1", "org-a", "org-a", True, "VERIFIED FAILURE", None),
])
def test_credit_requires_the_original_verified_recommendation(
    reco, actioned_reco, verified_org, actioned_org, counted, state, expected,
):
    outcome = {
        "recommendation_id": reco, "org_id": verified_org,
        "metadata": {"counted_in_total": counted, "verification_state": state, "recommendation_id": "r-1"},
    }
    actioned = {"recommendation_id": actioned_reco, "org_id": actioned_org}
    assert _credited_recommendation_id(outcome, actioned, "org-a") == expected
