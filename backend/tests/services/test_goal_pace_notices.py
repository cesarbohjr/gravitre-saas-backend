"""A Goal's notice comes from its real, receipt-backed measurement, reaches each owner and admin once, and stops being said when untrue."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from app.services import goal_pace_notices as pace
from app.services import notification_emitter, notification_live_bus, ops_notifications
from app.services.notification_preference_service import default_preferences_payload
from tests.services.test_m1_dated_receipt_pace import ENV, NOW, OBJ, ORG, dated_fixture

OWNERS = ["00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000a2"]


@pytest.fixture
def world(monkeypatch):
    db, contract, result, run, receipt = dated_fixture()
    sent: dict[str, dict] = {}

    def emit(_client, **notice):
        new = notice["delivery_id"] not in sent
        sent.setdefault(notice["delivery_id"], notice)
        if new:
            db.tables.setdefault("notifications", []).append({
                "id": notice["delivery_id"], "org_id": notice["org_id"], "user_id": notice["user_id"], "type": "system", "entity_type": "goal",
                "entity_id": notice["entity_ref"]["entity_id"], "is_read": False, "is_archived": False, "created_at": NOW.isoformat()})
        return notice["delivery_id"]

    asked_roles = []
    monkeypatch.setattr(notification_emitter, "emit_notification", emit)
    monkeypatch.setattr(ops_notifications, "org_member_user_ids", lambda _c, org, roles: asked_roles.append(roles) or (OWNERS if org == ORG else []))
    monkeypatch.setattr(pace, "_in_turn", lambda _c, name: iter([(ORG, OBJ)] if name == "goals" else []))
    told_live = []
    monkeypatch.setattr(notification_live_bus, "tell", lambda *a: told_live.append(a))
    db.tables.setdefault("notifications", [])
    return db, contract, result, sent, told_live, asked_roles


def _set_target(db, contract, **target):
    changed = deepcopy(contract)
    changed["target"].update(target)
    db.table("goals").update({"success_metrics": {"contract": changed}}).eq("id", OBJ).execute()


def test_a_measured_shortfall_is_told_once_to_each_owner_and_admin(world):
    db, _, _, sent, _, roles = world
    assert pace.run_goal_pace_tick(db, now=NOW)["told"] == 2
    pace.run_goal_pace_tick(db, now=NOW)
    pace.run_goal_pace_tick(db, now=NOW.replace(day=20))
    assert sorted(n["user_id"] for n in sent.values()) == OWNERS and set(map(tuple, roles)) == {("owner", "admin")}
    notice = next(iter(sent.values()))
    assert notice["title"].startswith("Behind pace: ") and notice["event_type"] == "goal_behind_pace"
    assert notice["body"].startswith("Verified so far: USD 10.00 of USD 100.00, due 2026-12-31. An even pace would have been USD ")
    assert "isn't a forecast" in notice["body"] and "because" not in notice["body"]
    assert notice["entity_ref"]["result_url"] == f"/goals/{OBJ}"


@pytest.mark.parametrize("target", [{"value": 10}, {"value": 15}])  # Met, and ahead of an even pace.
def test_a_goal_that_is_on_track_tells_nobody(world, target):
    db, contract, _, sent, *_ = world
    _set_target(db, contract, **target)
    assert pace.goal_pace(db, ORG, OBJ, now=NOW)[0] == "fine"
    assert pace.run_goal_pace_tick(db, now=NOW)["told"] == 0 and not sent


@pytest.mark.parametrize("measured,day,worth", [(0, 8, False), (0, 9, True), (9.01, 11, False), (9, 11, True)])
def test_early_days_and_small_gaps_are_not_news(measured, day, worth):
    outcome = {"windowStart": "2026-12-01", "windowEnd": "2026-12-30", "measured": measured, "target": 30}
    assert pace._even_pace(outcome, datetime(2026, 12, day).date())["worthSaying"] is worth


@pytest.mark.parametrize("days", [1, 3, 7, 30, 31, 90])
def test_a_goal_exactly_on_pace_is_never_behind_for_a_day_that_has_just_begun(days):
    start = datetime(2026, 12, 1).date()
    for passed in range(days):
        outcome = {"windowStart": str(start), "windowEnd": str(start + timedelta(days=days - 1)), "measured": 100 * passed / days, "target": 100}
        even = pace._even_pace(outcome, start + timedelta(days=passed))
        assert not even["worthSaying"] and even["even"] == outcome["measured"]
        nothing_yet = pace._even_pace({**outcome, "measured": 0}, start + timedelta(days=passed))
        assert nothing_yet["worthSaying"] is (passed >= 3 and passed / days >= 0.25)


@pytest.mark.parametrize("defect", ["receipt", "contradictory", "workspace_off", "unconfirmed", "other_workspace"])
def test_evidence_that_cannot_be_trusted_tells_nobody_and_settles_nothing(world, defect):
    db, contract, result, sent, live, _ = world
    pace.run_goal_pace_tick(db, now=NOW)
    before, now = len(sent), NOW
    if defect == "receipt":
        db.table("write_invoke_idempotency").update({"claim_generation": 2}).eq("org_id", ORG).execute()
    elif defect == "contradictory":
        twin = deepcopy(result)
        twin["id"] = "00000000-0000-0000-0000-000000009999"
        twin["metadata"]["business_effective_date"] = "2026-12-13"
        db.tables["intelligence_outcome_events"].append(twin)
    elif defect == "workspace_off":
        db.table("environments").update({"is_active": False}).eq("id", ENV).execute()
    elif defect == "unconfirmed":
        db.table("goals").update({"success_metrics": {"contract": {**contract, "definitionConfirmed": False}}}).eq("id", OBJ).execute()
    else:
        org = "00000000-0000-0000-0000-00000000ffff"
        assert pace.goal_pace(db, org, OBJ, now=now)[0] == "closed"  # Not theirs: as if it didn't exist.
        return
    assert pace.goal_pace(db, ORG, OBJ, now=now)[0] == "unknown"
    pace.run_goal_pace_tick(db, now=now)
    assert len(sent) == before and not live


@pytest.mark.parametrize("change", ["caught up", "paused", "period ended"])
def test_it_settles_on_every_device_when_the_goal_caught_up_or_was_stopped(world, change):
    db, contract, _, _, live, _ = world
    pace.run_goal_pace_tick(db, now=NOW)
    now = datetime(2027, 1, 1, 0, 5, tzinfo=timezone.utc) if change == "period ended" else NOW
    if change == "period ended":
        db.tables["intelligence_outcome_events"].clear()  # Even when it can't be measured any more.
    elif change == "paused":
        db.table("goals").update({"status": "paused"}).eq("id", OBJ).execute()
    else:
        _set_target(db, contract, value=15)
    assert pace.run_goal_pace_tick(db, now=now)["settled"] == 2
    assert all(row["is_read"] for row in db.rows("notifications")) and sorted(a[1] for a in live) == OWNERS


def test_one_goal_that_fails_does_not_stop_the_next(world, monkeypatch):
    db, *_ = world
    monkeypatch.setattr(pace, "_in_turn", lambda _c, name: iter([(ORG, "broken"), (ORG, OBJ)] if name == "goals" else []))
    real = pace.goal_pace
    monkeypatch.setattr(pace, "goal_pace", lambda c, o, g, **k: 1 / 0 if g == "broken" else real(c, o, g, **k))
    assert pace.run_goal_pace_tick(db, now=NOW)["told"] == 2


def test_a_new_target_is_news_and_replaces_the_old_notice(world):
    db, contract, _, sent, live, _ = world
    pace.run_goal_pace_tick(db, now=NOW)
    _set_target(db, contract, value=200)
    assert pace.run_goal_pace_tick(db, now=NOW) == {"checked": 1, "told": 2, "settled": 2}
    unread = [row for row in db.rows("notifications") if not row["is_read"]]
    assert len(sent) == 4 and sorted(row["user_id"] for row in unread) == OWNERS and len(live) == 2
    assert all("of USD 200.00" in sent[row["id"]]["body"] for row in unread)


def test_a_new_period_is_a_new_notice():
    now = {"windowStart": "2026-12-01", "windowEnd": "2026-12-31", "target": 100, "currency": "USD"}
    ids = {pace.notice_id(ORG, OBJ, {**now, **change}, OWNERS[0]) for change in ({}, {"windowStart": "2027-01-01", "windowEnd": "2027-01-31"},
                                                                              {"target": 200}, {"currency": "CAD"})}
    assert len(ids) == 4 and pace.notice_id(ORG, OBJ, now, OWNERS[1]) not in ids


def test_the_time_limit_stops_the_tick_and_the_next_one_carries_on(world):
    db, *_ = world
    assert pace.run_goal_pace_tick(db, now=NOW, budget_s=0) == {"checked": 0, "told": 0, "settled": 0}
    assert pace.run_goal_pace_tick(db, now=NOW)["told"] == 2


def test_the_running_scheduler_measures_goals_after_everything_else_and_survives_a_failure(monkeypatch):
    from app.schedulers import ops_notifications_scheduler as scheduler

    order = []
    monkeypatch.setattr(scheduler, "shared_service_client", lambda *_a: "db")
    monkeypatch.setattr(scheduler, "run_ops_notifications_tick", lambda _c: order.append("ops") or {})
    monkeypatch.setattr(scheduler, "run_intelligence_reports_tick", AsyncMock(side_effect=lambda *_a: order.append("reports") or 0))
    monkeypatch.setattr(scheduler, "run_sales_change_tick", lambda c: order.append(("sales", c)) or 1 / 0)
    monkeypatch.setattr(scheduler, "run_goal_pace_tick", lambda c: order.append(("goals", c)) or 1 / 0)
    asyncio.run(scheduler._run_once(object()))
    assert order == ["ops", "reports", ("sales", "db"), ("goals", "db")]


def test_no_email_until_someone_asks_for_it():
    preferences = default_preferences_payload()
    assert preferences["bell_goal_behind_pace"] and not preferences["email_goal_behind_pace"] and not preferences["slack_goal_behind_pace"]
