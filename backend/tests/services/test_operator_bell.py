"""A problem only the platform's people can settle shows once in their notifications, is read when settled, and only while they have the role."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.routers import notifications as routes
from app.services import notification_live_bus, notification_preference_service, operator_alerts, operator_bell


LATER = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)


class Taken(Exception):
    code = "23505"


class Database:
    def __init__(self):
        self.rows = {"platform_admins": [{"user_id": "ana"}, {"user_id": "homeless"}, {"user_id": None}],
                     "organization_members": [{"org_id": "ours", "user_id": "ana", "created_at": "1"}, {"org_id": "ours", "user_id": "ben", "created_at": "1"}],
                     "users": [{"auth_user_id": "ana", "org_id": "ours"}], "notifications": []}

    def table(self, name):
        rows, wanted = self.rows.setdefault(name, []), []

        class Query:
            new = change = None

            gone, by, most = False, None, None

            @property
            def not_(self):
                return SimpleNamespace(in_=lambda key, values: wanted.append(lambda r: r.get(key) not in values) or self)

            def delete(self):
                self.gone = True
                return self

            def __getattr__(self, _name):
                return lambda *_a, **_k: self

            def eq(self, key, value):
                wanted.append(lambda r: r.get(key) == value)
                return self

            def in_(self, key, values):
                wanted.append(lambda r: r.get(key) in values)
                return self

            def order(self, key, desc=False):
                self.by = (key, desc)
                return self

            def limit(self, most):
                self.most = most
                return self

            def insert(self, row):
                self.new = row
                return self

            def update(self, change):
                self.change = change
                return self

            def execute(self):
                if self.new is not None:
                    if any(r["id"] == self.new["id"] for r in rows):
                        raise Taken
                    rows.append({"created_at": LATER.isoformat(), **self.new})
                    return SimpleNamespace(data=[self.new])
                found = [r for r in rows if all(ok(r) for ok in wanted)]
                if self.gone:
                    rows[:] = [r for r in rows if r not in found]
                for r in found if self.change else []:
                    r.update(self.change)
                if self.by:
                    found.sort(key=lambda r: str(r.get(self.by[0])), reverse=self.by[1])
                return SimpleNamespace(data=[dict(r) for r in found[:self.most]])
        return Query()


@pytest.fixture
def told(monkeypatch):
    said = []
    monkeypatch.setattr(notification_live_bus, "tell", lambda org, user, _id, change, *_a: said.append((org, user, change)))
    monkeypatch.setattr(notification_preference_service, "channel_enabled", lambda *a: a[-1] == "bell")
    return said


HELD = {"run_charge:1": "The charge for run 1 is held"}
SLOW = {"queue_slow": "3 runs are waiting"}
ONE_MORE = ("ours", "ana", "new")


def ring(db, problems, whole=True, after=10):
    return operator_bell.ring_the_operators(db, problems, whole, LATER + timedelta(minutes=after))


def test_it_shows_once_to_the_platforms_people_only(told):
    db = Database()
    assert [ring(db, HELD) for _ in range(3)] == [1, 0, 0]
    [row] = db.rows["notifications"]
    assert (row["user_id"], row["org_id"], row["body"], row["url"], row["type"]) == ("ana", "ours", HELD["run_charge:1"], "/admin/commercial", "system")
    assert told == [ONE_MORE]


@pytest.mark.parametrize("seen", [{}, {"is_read": True}, {"is_archived": True}])
def test_a_problem_that_comes_back_rings_again_once(told, seen):
    db = Database()
    assert ring(db, SLOW) == 1
    db.rows["notifications"][0].update(seen)
    assert ring(db, SLOW) == 0  # Still the same one, also once dismissed.
    assert ring(db, {}) == 0 and db.rows["notifications"][0]["is_read"]
    assert [ring(db, SLOW) for _ in range(2)] == [1, 0]
    assert told.count(ONE_MORE) == 2 and len(db.rows["notifications"]) == 2


def test_nothing_is_settled_from_a_partial_or_an_older_look(told):
    db = Database()
    ring(db, HELD)
    ring(db, {"unreadable:run charges": "Couldn't read run charges"}, whole=False)
    ring(db, {}, after=-5)  # Another server that looked before it opened.
    assert not db.rows["notifications"][0]["is_read"]
    ring(db, {})
    assert all(r["is_read"] for r in db.rows["notifications"]) and told[-1] == ("ours", "ana", "read")


def test_many_billing_alerts_crowd_nothing_out_and_none_are_said_to_be_settled(told):
    db = Database()
    many = {f"billing:{n}": f"alert {n}" for n in range(60)}
    ring(db, {**many, **HELD, **SLOW})
    said = [r["body"] for r in db.rows["notifications"]]
    assert HELD["run_charge:1"] in said and SLOW["queue_slow"] in said and any("More than 50" in x for x in said) and len(said) == 51
    ring(db, {**dict(list(many.items())[5:]), **HELD, **SLOW})
    assert sum(r["entity_type"] == operator_bell.SETTLED for r in db.rows["notifications"]) == 5


def test_it_is_deleted_with_the_role(told):
    db = Database()
    ring(db, HELD)
    db.rows["notifications"][0]["is_archived"] = True
    db.rows["notifications"].append({"id": "n", "user_id": "ben", "org_id": "ours", "entity_type": "workflow_run"})
    db.rows["platform_admins"] = [{"user_id": "ben"}]
    ring(db, HELD, whole=False)
    assert [(r["user_id"], r["entity_type"]) for r in db.rows["notifications"]] == [("ben", "workflow_run"), ("ben", "operator_problem")]
    assert ("ours", "ana", "deleted") in told
    db.rows["platform_admins"] = []
    ring(db, HELD)
    assert [r["id"] for r in db.rows["notifications"]] == ["n"]


def test_one_persons_failed_lookup_does_not_stop_the_rest(told, monkeypatch):
    from app.services import org_membership

    db, real = Database(), org_membership.list_member_org_ids
    db.rows["platform_admins"].insert(0, {"user_id": "aaron"})
    monkeypatch.setattr(org_membership, "list_member_org_ids", lambda c, person: 1 / 0 if person == "aaron" else real(c, person))
    assert ring(db, HELD) == 1


def test_deleting_one_hides_it_and_it_does_not_come_back(told, monkeypatch):
    db = Database()
    ring(db, HELD)
    db.rows["notifications"].append({"id": "n", "user_id": "ana", "org_id": "ours", "entity_type": None})
    monkeypatch.setattr(routes, "shared_service_client", lambda *_a: db)
    for one in [r["id"] for r in db.rows["notifications"]]:
        routes.delete_notification(one, {"user_id": "ana"}, "ours", None)
    [row] = db.rows["notifications"]
    assert row["is_archived"] and ring(db, HELD) == 0


def test_the_email_goes_first_and_neither_stops_the_other(monkeypatch):
    done = []
    problems = [operator_alerts.Problem("queue_slow", "Runs are waiting", 1)]
    monkeypatch.setattr(operator_alerts, "open_problems", lambda _c: problems)
    monkeypatch.setattr(operator_alerts, "_email", lambda *_a: done.append("email") or 1)
    monkeypatch.setattr(operator_bell, "ring_the_operators", lambda _c, said, whole, _at: done.append((len(said), whole)) or 1 / 0)
    assert operator_alerts.tell_the_operator(None, SimpleNamespace(operator_alert_email="")) == 1
    problems[:] = [operator_alerts.Problem(f"billing:{n}", "x") for n in range(1000)]  # As many as are ever read: there may be more.
    monkeypatch.setattr(operator_alerts, "_email", lambda *_a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        operator_alerts.tell_the_operator(None, None)
    assert done == ["email", (1, True), (1000, False)]


@pytest.mark.parametrize("deleted", [[0], [1], [0, 1]])
def test_deleting_settled_ones_never_silences_the_problem(told, deleted):
    db = Database()
    for n in range(2):
        assert ring(db, SLOW) == 1
        db.rows["notifications"][-1]["created_at"] = (LATER + timedelta(seconds=n)).isoformat()
        ring(db, {})
    db.rows["notifications"] = [r for n, r in enumerate(db.rows["notifications"]) if n not in deleted]
    assert [ring(db, SLOW) for _ in range(2)] == [1, 0]
