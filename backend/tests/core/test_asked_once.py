"""Within one page read the same question is asked once; a deliberate second look, a change, or another reader asks anew."""
from __future__ import annotations

import threading

import pytest

from app.core.asked_once import asked_again, asked_once
from tests.core.test_db_request import ROWS, world  # noqa: F401 - the fixture

REFUSED = b"HTTP/1.1 400 Bad Request\r\nContent-Length: 2\r\n\r\n{}"


def ask(client, who="x"):
    return client.table("goals").select("*").eq("id", who).execute().data


def test_the_same_question_is_asked_once_and_each_reader_gets_its_own_copy(world):  # noqa: F811
    server, client = world(ROWS)
    with asked_once():
        first = ask(client)
        first[0]["a"] = "changed by whoever read it"
        assert ask(client) == [{"a": 1}] and len(server.asked) == 1
        ask(client, "y")
        client.table("goals").select("id").eq("id", "x").execute()
        client.schema("audit").table("goals").select("*").eq("id", "x").execute()
        assert len(server.asked) == 4  # Another row, other columns, another schema.
    ask(client)
    ask(client)
    assert len(server.asked) == 6  # Outside, nothing is remembered.


def test_a_second_look_asks_anew(world):  # noqa: F811
    server, client = world(ROWS)
    with asked_once():
        ask(client)
        with asked_again():
            ask(client)
            ask(client)
        assert len(server.asked) == 3
        ask(client)
        assert len(server.asked) == 3


@pytest.mark.parametrize("change", [lambda c: c.table("goals").update({"a": 2}).eq("id", "x").execute(), lambda c: c.rpc("claim", {}).execute(),
                                    lambda c: c.rpc("claim", {}, get=True).execute()])
def test_after_a_change_everything_is_asked_anew(world, change):  # noqa: F811
    server, client = world(ROWS)
    with asked_once():
        ask(client)
        change(client)
        ask(client)
    assert len(server.asked) == 3


def test_a_refusal_is_not_remembered(world):  # noqa: F811
    server, client = world(REFUSED, ROWS)
    with asked_once():
        with pytest.raises(Exception):
            ask(client)
        ask(client)
    assert len(server.asked) == 2


def test_another_request_at_the_same_time_shares_nothing(world):  # noqa: F811
    server, client = world(ROWS)

    def other():
        with asked_once():
            ask(client)
    with asked_once():
        ask(client)
        side = threading.Thread(target=other)
        side.start()
        side.join()
    assert len(server.asked) == 2


def test_a_plan_that_changes_while_the_goal_page_is_read_is_noticed(world, monkeypatch):  # noqa: F811
    """The page's last look has to reach the database, or a page would show runs under a plan that is gone."""
    from app.services import objective_capability_composer as composer
    from app.services import objective_run_readback as readback

    seen = []

    def load(client, _org, _objective):
        ask(client)
        seen.append(len(server.asked))
        return {"id": GOAL, "org_id": "o", "plan": {"id": "new"}}

    GOAL = "0b9f6c56-0c77-4b0e-9d7e-3b3f0e0f7a11"
    server, client = world(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n[]")
    monkeypatch.setattr(composer, "load_objective", load)
    monkeypatch.setattr(readback, "objective_environment_id", lambda *a: "env")
    with asked_once():
        ask(client)
        before = len(server.asked)
        assert readback._links(client, "o", "production", {"id": GOAL, "org_id": "o", "plan": {"id": "old"}}, None) is None
    assert seen == [len(server.asked)] and seen[0] > before


def over_http(db, when, change):
    """The real database client in front of the synthetic rows; ``change`` happens as soon as ``when`` has been read."""
    import json
    from urllib.parse import parse_qsl, unquote, urlsplit

    import httpx
    from supabase import create_client

    from app.core.db import shared_http_options
    from tests.core.test_db_request import KEY

    changed = []

    def value(row, column):
        for part in column.replace("->>", "->").split("->"):
            row = (row or {}).get(part)
        return row

    def answer(asked):
        where = urlsplit(asked.url.raw_path.decode())
        table = where.path.rsplit("/", 1)[1]
        rows, asked_for = db.rows(table), parse_qsl(where.query)
        if table == "goals" and "goal_plans(" in dict(asked_for)["select"]:  # A goal with its own plans, as the database joins them.
            org = dict(asked_for)["goal_plans.org_id"].removeprefix("eq.")
            rows = [{**g, "goal_plans": [p for p in db.rows("goal_plans") if p["goal_id"] == g["id"] and p["org_id"] == org]} for g in rows]
        for column, test in asked_for:
            op, _, wanted = test.partition(".")
            if column.startswith("goal_plans."):
                continue
            if op == "eq":
                rows = [r for r in rows if str(value(r, column)).lower() == wanted.lower()]
            elif op == "in":
                rows = [r for r in rows if str(value(r, column)) in [w.strip('"') for w in unquote(wanted)[1:-1].split(",")]]
        found = httpx.Response(200, json=json.loads(json.dumps(rows, default=str)))
        if table == when and not changed:
            changed.append(change())
        return found

    client = create_client("http://database.test", KEY, options=shared_http_options())
    client.postgrest.session._transport = type("Rows", (), {"handle_request": staticmethod(answer), "close": lambda _self: None})()
    return client, changed


CHANGES = {
    "nothing": lambda db: None,
    "the workspace is switched off": lambda db: db.table("environments").update({"is_active": False}).eq("org_id", db.rows("goals")[0]["org_id"]).execute(),
    "the goal is paused": lambda db: db.table("goals").update({"status": "paused"}).eq("org_id", db.rows("goals")[0]["org_id"]).execute(),
}


@pytest.mark.parametrize("change", CHANGES)
def test_a_dated_result_is_not_shown_if_its_goal_or_workspace_changed_while_it_was_read(change):
    from app.services import objective_capability_composer as composer
    from app.services.objective_verified_pace import scoped_target_pace
    from tests.services.test_m1_dated_receipt_pace import ENV, NOW, OBJ, ORG, dated_fixture

    db, *_ = dated_fixture()
    client, changed = over_http(db, "org_metric_definitions", lambda: CHANGES[change](db))
    with asked_once():
        goal = composer.load_objective(client, ORG, OBJ)
        shown = scoped_target_pace(client, ORG, goal, "synthetic", ENV, db.rows("intelligence_outcome_events"), NOW)
    assert changed and (shown is not None) == (change == "nothing")


@pytest.mark.parametrize("change", ["nothing", "the workspace is switched off"])
def test_progress_is_not_shown_if_its_workspace_went_away_while_it_was_read(change):
    from app.services.objective_capability_composer import objective_progress
    from tests.services.test_m1_dated_receipt_pace import NOW, OBJ, ORG, dated_fixture

    db, *_ = dated_fixture()
    client, changed = over_http(db, "intelligence_outcome_events", lambda: CHANGES[change](db))
    with asked_once():
        shown = objective_progress(client, ORG, OBJ, decision_at=NOW)
    assert changed and (shown is not None) == (change == "nothing")


def test_what_outlives_the_read_asks_for_itself(world):  # noqa: F811
    import contextvars

    server, client = world(ROWS)
    with asked_once():
        ask(client)
        left_behind = contextvars.copy_context()
    left_behind.run(ask, client)
    left_behind.run(ask, client)
    assert len(server.asked) == 3
