"""A goal made from a briefing, counted over the list that briefing kept. Through PostgREST and PostgreSQL, with made-up orders."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.briefing_goals import CannotCount, count_goals, how_it_goes, tie
from app.services.goal_records import create_goal, update_goal
from app.services.goal_status_reply_service import _the_one, goal_status_answer
from app.services.objective_progress_read import _readable_objectives, assistant_objective_progress
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_memory_candidate_decisions_pg import BEFORE, BINARY, ORG, connect  # noqa: F401 - a fixture
from tests.services.test_business_assessment import NOW
from tests.services.test_late_deliveries import book, look, order, parcel

pytestmark = [requires_pg, pytest.mark.skipif(not BINARY, reason="needs PostgREST")]
OTHER, FINDING = "90000000-0000-4000-8000-000000000009", "odoo:orders_at_risk"
OURS = (Path(__file__).resolve().parents[3] / "supabase/migrations/20261230270000_goals_counted_from_briefings.sql").read_text()


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BEFORE, f"""INSERT INTO public.organizations VALUES ('{OTHER}');
        CREATE TABLE public.intelligence_overview_sweeps (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE, status text NOT NULL, results jsonb NOT NULL DEFAULT '{{}}', created_at timestamptz NOT NULL);
        CREATE TABLE IF NOT EXISTS public.goals (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE, objective text NOT NULL, category text, priority text, frequency text, department text,
            success_metrics jsonb NOT NULL DEFAULT '{{}}', connected_systems text[] NOT NULL DEFAULT '{{}}', status text NOT NULL DEFAULT 'draft', created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now());
        CREATE TABLE public.goal_plans (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, goal_id uuid, version integer, status text, plan_data jsonb, created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
        GRANT USAGE ON SCHEMA public TO service_role, authenticated, anon; GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
        {OURS} {OURS}""") as server:
        yield server


@pytest.fixture
def db(pg, connect):  # noqa: F811
    client = connect()
    client.table("briefing_goals").delete().neq("finding", "").execute()
    return client


def sweep(db, told, *, org=ORG, status="completed", made=NOW):
    key = str(uuid4())
    db.table("intelligence_overview_sweeps").insert({"id": key, "org_id": org, "status": status, "created_at": made.isoformat(), "results": {"briefing": {"deliveries": json.loads(json.dumps(told))}}}).execute()
    return key


def goal_for(db, briefing):
    goal = create_goal(db, ORG, {"objective": "Send them in time"})["id"]
    assert tie(db, ORG, goal, briefing, FINDING, None, NOW) is True
    return goal


def counted(db, days, *orders, org=ORG, complete=True):
    return count_goals(db, org, [book(*orders, complete=complete)], NOW + timedelta(days=days))


def went(db, goal):
    return how_it_goes(db, ORG, goal)


def test_a_goal_is_counted_over_its_own_list_whatever_is_edited_since(db):
    told = look(order(1, 2, parcel(1)), order(2, 3, parcel(2, planned=5)), order(3, 4, parcel(3)), order(4, 5, parcel(4)), order(5, -3, parcel(5)))[0]
    briefing = sweep(db, told)
    goal = goal_for(db, briefing)
    first = went(db, goal)
    assert (first["state"], first["value"], first["target"], first["total"], first["definition_version"]) == ("not_counted", None, 4, 5, 2) and "briefing_id" not in first
    assert went(db, create_goal(db, ORG, {"objective": "By hand"})["id"]) is None and how_it_goes(db, OTHER, goal) is None
    assert counted(db, 1, order(1, 2, parcel(1, "done", sent=1)), org=OTHER) == 0

    # Three days on: one left in time, one was cancelled, one was moved to a far later date, one is still to go, and the one that was late stays late.
    days = [order(1, 2, parcel(1, "done", sent=1)), order(2, 3, parcel(2), state="cancel"), order(3, 40, parcel(3)), order(4, 5, parcel(4)), order(5, -3, parcel(5, "done", sent=1))]
    assert counted(db, 3, *days) == 1
    assert went(db, goal)["counts"] == {"in_time": 1, "late": 1, "part": 0, "cancelled": 1, "pending": 2, "unknown": 0} and went(db, goal)["title"] == "1 so far"
    assert went(db, goal)["text"].startswith("1 of 5 orders left in time so far. 1 late, 1 cancelled, 2 still to go. The goal was 4, less 1 cancelled since.")
    # Read only in part, or not at all, it isn't counted again: what wasn't read would look gone.
    assert counted(db, 4, *days[:1], complete=False) == 0 and count_goals(db, ORG, [], NOW + timedelta(days=5)) == 0
    assert "couldn't be counted again on" in went(db, goal)["text"]
    # Nothing written in the goal changes what it's counted over.
    update_goal(db, ORG, goal, {"objective": "Send one", "successMetrics": {"target": 1, "briefing": {"id": str(uuid4()), "finding": FINDING}}})
    assert (went(db, goal)["target"], went(db, goal)["value"]) == (4, 1)
    assert counted(db, 33, days[0], days[1], order(3, 40, parcel(3, "done", sent=20)), order(4, 5, parcel(4, "done", sent=5)), days[4]) == 1
    assert (went(db, goal)["state"], went(db, goal)["value"]) == ("missed", 2)  # Moved to a later date and sent by then, it's still late.
    assert counted(db, 200) == 0 and went(db, goal)["state"] == "missed"


@pytest.mark.parametrize("sent, missing, state", [(3, 0, "reached"), (2, 1, "not_known"), (2, 0, "missed")])
def test_what_it_came_to_is_only_said_where_it_is_known(db, sent, missing, state):
    goal = goal_for(db, sweep(db, look(order(1, 2, parcel(1, planned=5)), order(2, 3, parcel(2)), order(3, 4, parcel(3)))[0]))
    counted(db, 33, *(order(n, n + 1, parcel(n, "done", sent=n if n <= sent else 30)) for n in range(1, 4 - missing)))
    assert went(db, goal)["state"] == state


def test_what_was_settled_stays_and_cancelling_a_late_one_is_no_way_out(db):
    told = look(order(1, 2, parcel(1, planned=5)), order(2, 2, parcel(2)))[0]
    sent, cancelled = order(1, 2, parcel(1, "done", sent=1)), order(2, 2, parcel(2), state="cancel")
    seen_late, never_seen = goal_for(db, sweep(db, told)), None
    counted(db, 10, sent, order(2, 2, parcel(2)))
    never_seen = goal_for(db, sweep(db, told))  # Not counted until it was cancelled, so nobody saw it late.
    counted(db, 33, sent, cancelled)
    assert (went(db, seen_late)["state"], went(db, seen_late)["counts"]["late"]) == ("missed", 1)
    assert (went(db, never_seen)["state"], went(db, never_seen)["counts"]["unknown"]) == ("not_known", 1)
    # Long after, when the app no longer gives such old orders, what was known still is.
    long_ago = goal_for(db, sweep(db, told))
    counted(db, 10, sent, order(2, 2, parcel(2, "done", sent=2)))
    counted(db, 70)
    assert (went(db, long_ago)["state"], went(db, long_ago)["value"]) == ("reached", 2)


def test_the_link_is_made_once_from_a_fresh_list_of_this_workspace(db):
    told = look(order(1, 2, parcel(1, planned=5)))[0]
    briefing, goal = sweep(db, told), create_goal(db, ORG, {"objective": "x"})["id"]
    for key, finding in ((sweep(db, told, org=OTHER), FINDING), (str(uuid4()), FINDING), (briefing, "odoo:unpaid"), (briefing, "stripe:renewals_at_risk"), (sweep(db, told, status="failed"), FINDING),
                         (sweep(db, told, made=NOW - timedelta(days=8)), FINDING)):
        with pytest.raises(CannotCount):
            tie(db, ORG, goal, key, finding, None, NOW)
    assert tie(db, ORG, goal, briefing, FINDING, None, NOW) is True and tie(db, ORG, goal, briefing, FINDING, None, NOW + timedelta(days=30)) is False
    with pytest.raises(CannotCount, match="already"):
        tie(db, ORG, goal, sweep(db, told), FINDING, None, NOW)


def test_an_older_briefing_does_not_undo_a_newer_one_and_what_cannot_be_counted_waits_its_turn(db):
    told = look(order(1, 2, parcel(1, planned=5)))[0]
    goal = goal_for(db, sweep(db, told))
    assert counted(db, 2, order(1, 2, parcel(1, "done", sent=1))) == 1 and counted(db, 1, order(1, 2, parcel(1))) == 0 and went(db, goal)["value"] == 1
    stuck = goal_for(db, sweep(db, {**told, "due": [{**told["due"][0], "connector": "removed"}]}))
    assert "couldn't be" not in went(db, stuck)["text"]
    counted(db, 2.5, order(1, 2, parcel(1, "done", sent=1)))
    assert went(db, stuck)["state"] == "not_counted" and "couldn't be counted on" in went(db, stuck)["text"]
    assert db.table("briefing_goals").select("goal_id").order("tried_at", nullsfirst=True).execute().data and "couldn't" not in went(db, goal)["text"]


def test_a_counted_briefing_stays_and_a_deleted_workspace_takes_all(db, pg):
    org, told = str(uuid4()), look(order(1, 2, parcel(1, planned=5)))[0]
    pg.psql(f"INSERT INTO public.organizations VALUES ('{org}')")
    key, goal = sweep(db, told, org=org), create_goal(db, org, {"objective": "x"})["id"]
    tie(db, org, goal, key, FINDING, None, NOW)
    with pytest.raises(Exception, match="foreign key"):
        db.table("intelligence_overview_sweeps").delete().eq("id", key).execute()
    pg.psql(f"DELETE FROM public.organizations WHERE id = '{org}'")
    assert pg.value(f"SELECT count(*) FROM public.briefing_goals WHERE org_id = '{org}'") == "0"


def test_chat_and_voice_say_what_the_goals_page_says_and_to_the_same_people(db, pg):
    member, outsider, talk = str(uuid4()), str(uuid4()), {"conversation_id": str(uuid4()), "turn_id": str(uuid4()), "environment_name": "production"}
    pg.psql(f"INSERT INTO public.organization_members VALUES ('{ORG}', '{member}'), ('{OTHER}', '{outsider}')")
    told = look(order(1, 2, parcel(1, planned=5)), order(2, 3, parcel(2, planned=5)))[0]
    goal = create_goal(db, ORG, {"objective": "Send the 2 orders in time"})["id"]
    unseen = create_goal(db, ORG, {"objective": "Not counted from a briefing"})["id"]
    tie(db, ORG, goal, sweep(db, told), FINDING, None, NOW)
    ask = lambda who=member, org=ORG, spoken=False, name="Send the 2 orders in time": goal_status_answer(f"How is my goal {name} doing?", client=db, org_id=org, user_id=who, spoken=spoken, **talk)  # noqa: E731
    counted(db, 2, order(1, 2, parcel(1, "done", sent=1)), order(2, 3, parcel(2)))
    page = went(db, goal)["text"]
    assert page.startswith("1 of 2 orders left in time so far") and ask()[0] == ask(spoken=True)[0] == f"On Send the 2 orders in time: {page}" and ask()[1]["countedFromBriefing"] == went(db, goal)
    # Not to someone outside the workspace, nor in another workspace, and a goal without a count isn't told as one.
    assert ask(outsider) is None and ask(outsider, OTHER) is None and ask(name="Not counted from a briefing") is None
    read = lambda who, org, one: assistant_objective_progress(db, org_id=org, actor_id=who, objective_id=one, **talk)  # noqa: E731
    assert read(outsider, OTHER, goal)["refusal"] == read(member, ORG, unseen)["refusal"] == "objective_not_found" and read(outsider, ORG, goal)["refusal"] == "actor_not_authorized"
    assert [g["objectiveId"] for g in read(member, ORG, None)["objectives"]].count(goal) == 1
    before = db.table("briefing_goals").select("*").eq("goal_id", goal).execute().data
    ask()
    assert db.table("briefing_goals").select("*").eq("goal_id", goal).execute().data == before


def test_goals_from_briefings_and_ordinary_ones_do_not_crowd_each_other_out(db, pg, monkeypatch):
    org, member = str(uuid4()), str(uuid4())
    pg.psql(f"INSERT INTO public.organizations (id) VALUES ('{org}'); INSERT INTO public.organization_members VALUES ('{org}', '{member}')")
    told = look(order(1, 2, parcel(1, planned=5)))[0]
    ordinary = [db.table("goals").insert({"org_id": org, "objective": f"Ordinary {n}", "category": "objective"}).execute().data[0]["id"] for n in range(6)]
    for n in range(12):
        tie(db, org, create_goal(db, org, {"objective": f"Briefing {n}"})["id"], sweep(db, told, org=org), FINDING, None, NOW)
    talk = {"org_id": org, "environment_name": "production", "actor_id": member, "conversation_id": str(uuid4()), "turn_id": str(uuid4()), "objective_id": None}
    found = assistant_objective_progress(db, to_match=True, **talk)
    assert (len(found["objectives"]), found["listCut"]) == (18, False) and _the_one(found, "ordinary 0") == ordinary[0] and _the_one(found, "briefing 11")
    shown = assistant_objective_progress(db, **talk)
    assert (len(shown["objectives"]), shown["listCut"]) == (16, True)
    # Starting a goal looks at the ordinary ones alone, so one from a briefing with the same name can't stand in its way.
    tie(db, org, create_goal(db, org, {"objective": "Ordinary 0"})["id"], sweep(db, told, org=org), FINDING, None, NOW)
    assert sorted(g["objectiveId"] for g in _readable_objectives(db, org, "production")) == sorted(ordinary)
    assert _the_one(assistant_objective_progress(db, to_match=True, **talk), "ordinary 0") is None  # Asked how it goes, nobody can say which.

    def away(*_a):
        raise RuntimeError("away")
    monkeypatch.setattr("app.services.briefing_goals.tied_goals", away)
    found = assistant_objective_progress(db, to_match=True, **talk)
    assert len(found["objectives"]) == 6 and found["listCut"] is True


def test_only_the_server_can_read_or_change_the_link(pg):
    for role in ("authenticated", "anon"):
        for doing in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert pg.value(f"SELECT has_table_privilege('{role}', 'public.briefing_goals', '{doing}')") == "f"
