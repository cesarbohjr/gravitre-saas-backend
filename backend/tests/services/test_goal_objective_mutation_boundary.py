import pytest

from app.services import goal_records
from tests.services.fake_supabase_db import FakeSupabaseDB


@pytest.mark.parametrize("category", ["objective", " Objective "])
def test_legacy_crud_cannot_assign_canonical_category(category):
    db = FakeSupabaseDB()
    with pytest.raises(goal_records.GoalValidationError):
        goal_records.create_goal(db, "org", {"objective": "Test", "category": category})
    with pytest.raises(goal_records.GoalValidationError):
        goal_records.update_goal(db, "org", "g", {"category": category})
    assert not db.writes


@pytest.mark.parametrize("category", [None, "finance"])
def test_legacy_update_compare_and_set_rejects_concurrent_promotion(monkeypatch, category):
    db = FakeSupabaseDB()
    row = {"id": "g", "org_id": "org", "category": category, "objective": "Original"}
    db.tables["goals"] = [row]
    original_lookup = goal_records.get_goal

    def promote(*args):
        original = original_lookup(*args)
        row["category"] = "objective"
        return original

    monkeypatch.setattr(goal_records, "get_goal", promote)
    assert goal_records.update_goal(db, "org", "g", {"objective": "Overwrite"}) is None
    assert db.tables["goals"][0]["objective"] == "Original"
    monkeypatch.setattr(goal_records, "get_goal", original_lookup)
    assert goal_records.update_goal(db, "org", "g", {"status": "cancelled"}) is None
