"""Focused verified-source and no-fabrication sweep tests."""
from app.services.intelligence_overview_sweep_worker import assessment_for_org, process_queued_sweep
from unittest.mock import patch
from types import SimpleNamespace


def test_assessment_never_invents_revenue_or_executes_tools():
    with patch("app.services.intelligence_overview_sweep_worker.load_connected_connectors", return_value=[
        {"vendor": "hubspot", "status": "active", "executable": True, "label": "HubSpot"},
        {"vendor": "stripe", "status": "disconnected", "executable": False, "label": "Stripe"},
    ]), patch("app.services.intelligence_overview_sweep_worker.load_usage_by_connector", return_value={"hubspot": 3}):
        report = assessment_for_org(object(), "tenant-a")
    assert report["analysis_type"] == "integration_telemetry_only"
    assert report["connectors"] == ["hubspot"]
    assert report["comprehensive"] is False
    assert report["insights"][0]["business_impact"] is None
    assert report["outcomes"] == []
    assert report["actions"] == []
    assert all("executeUrl" not in rec for rec in report["recommendations"])


class FakeQuery:
    def __init__(self, db):
        self.db = db
        self.filters = {}
        self.write = None
    def update(self, data):
        self.write = data
        return self
    def eq(self, key, value):
        self.filters[key] = value
        return self
    def execute(self):
        if self.filters.get("org_id") != self.db["org_id"] or self.filters.get("id") != self.db["id"]:
            return SimpleNamespace(data=[])
        if self.filters.get("status") != self.db["status"]:
            return SimpleNamespace(data=[])
        self.db.update(self.write)
        return SimpleNamespace(data=[dict(self.db)])


class FakeDb:
    def __init__(self, item):
        self.item = item
    def table(self, name):
        assert name == "intelligence_overview_sweeps"
        return FakeQuery(self.item)


def test_atomic_claim_prevents_duplicate_processing():
    row = {"id": "s-1", "org_id": "tenant-a", "status": "queued"}
    db = FakeDb(dict(row))
    with patch("app.services.intelligence_overview_sweep_worker._has_reserved_sweep_unit", return_value=True), patch("app.services.intelligence_overview_sweep_worker._settle_completed_sweep"), patch("app.services.intelligence_overview_sweep_worker.assessment_for_org", return_value={"advisory_only": True}):
        assert process_queued_sweep(db, row)["status"] == "partial"
        assert process_queued_sweep(db, row)["status"] == "already_claimed"
    assert db.item["status"] == "partial"


ASKED, ORG, SWEEP = "00000000-0000-4000-8000-0000000000a1", "00000000-0000-4000-8000-0000000000b1", "00000000-0000-4000-8000-0000000000c1"


def _briefing(found, complete=True, state="checked"):
    return {"briefing": {"complete": complete, "recommendations": [{"title": "Acme owes $9,000"}] * found,
                         "coverage": {"areas": [{"apps": [*([{"app": "hubspot", "state": state}] if state else []), {"app": "gravitre", "state": "checked"}]}]}}}


def _told(row, role="owner", calls=1):
    """What the person who asked is told when an analysis ends."""
    from app.services import intelligence_overview_sweep_worker as worker
    from tests.services.fake_supabase_db import FakeSupabaseDB

    db = FakeSupabaseDB()
    db.tables["intelligence_overview_sweeps"] = [{"id": SWEEP, "org_id": ORG, "requested_by": ASKED, "completed_at": "2027-01-02T00:00:00+00:00", **row}]
    with patch("app.services.ops_notifications.org_member_user_ids", side_effect=lambda _c, org, roles: [ASKED] if org == ORG and role in roles else []), \
         patch("app.services.notification_emitter.emit_notification") as emit, patch.object(worker, "_settle_completed_sweep") as settled:
        for _ in range(calls):
            worker._finish(db, ORG, SWEEP)
    assert settled.call_count == calls
    return [c.kwargs for c in emit.call_args_list]


def test_who_asked_is_told_how_it_ended_without_anything_from_the_records():
    for row, title, body in (
        ({"status": "completed", "results": _briefing(4)}, "Your business briefing is ready", "4 things stood out."),
        ({"status": "partial", "results": _briefing(1, False)}, "Your business briefing is ready", "1 thing stood out. Not everything could be read, and it says what."),
        ({"status": "completed", "results": _briefing(0)}, "Your business briefing is ready", "Nothing stood out in what was read."),
        ({"status": "partial", "results": _briefing(0, False, "couldnt_check")}, "Your business briefing couldn't read your apps", "Open it to see what happened."),
        ({"status": "partial", "results": _briefing(0, False, None)}, "Your business briefing had nothing to read", "No connected app has records it can read yet."),
        *(({"status": "partial", "results": _briefing(1, False, state)}, "Your business briefing is ready", "1 thing stood out. Not everything could be read, and it says what.") for state in (None, "couldnt_check")),
        ({"status": "failed", "results": {"progress": {"done": 1}}}, "Your business briefing couldn't be finished", "It stopped before the end. Open it to try again."),
    ):
        (told,) = _told(row)
        assert (told["title"], told["body"], told["user_id"], told["org_id"], told["event_type"]) == (title, body, ASKED, ORG, "briefing_ready")
        assert told["entity_ref"] == {"entity_type": "business_briefing", "entity_id": SWEEP, "result_url": "/intelligence/briefing"} and "Acme" not in str(told)


def test_nobody_is_told_who_may_not_see_it_or_when_there_is_nothing_to_open():
    ready = {"status": "completed", "results": _briefing(4)}
    assert _told(ready, role="member") == [] and _told({**ready, "requested_by": None}) == [] and _told({**ready, "results": {}}) == []


def test_a_second_pass_after_a_crash_names_the_same_notice():
    first, second = _told({"status": "completed", "results": _briefing(4)}, calls=2)
    assert first["delivery_id"] == second["delivery_id"] and first["happened_at"] == "2027-01-02T00:00:00+00:00"


def test_a_notice_that_fails_never_holds_up_the_count():
    from app.services import intelligence_overview_sweep_worker as worker

    with patch.object(worker, "_tell_who_asked", side_effect=RuntimeError("down")), patch.object(worker, "_settle_completed_sweep") as settled:
        worker._finish(object(), ORG, SWEEP)
    settled.assert_called_once()


def test_it_is_in_app_only_until_someone_asks_for_more():
    from app.services.notification_preference_service import default_preferences_payload

    chosen = default_preferences_payload()
    assert chosen["bell_briefing_ready"] and not chosen["email_briefing_ready"] and not chosen["slack_briefing_ready"]
