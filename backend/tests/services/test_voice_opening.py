"""What Voice says when it is opened comes from the shared inbox, on a real database behind its real REST server."""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services import notification_emitter
from app.services import voice_opening_service as opening
from app.services.notification_preference_service import flatten_structured_preferences
from tests.services.test_page_reads_asked_together import ME, ORG, OTHER, YOU, pytestmark, stack  # noqa: F401

MIGRATIONS = Path(__file__).parents[3] / "supabase" / "migrations"
NOW = datetime.now(timezone.utc)


@pytest.fixture(scope="module")
def inbox(stack):  # noqa: F811
    client, conn, _ = stack
    base = (MIGRATIONS / "20260708150000_notifications.sql").read_text()
    for table in ("notifications", "notification_preferences"):
        ddl = re.search(rf"CREATE TABLE IF NOT EXISTS public\.{table} \(.*?\n\);", base, re.S).group(0)
        conn.execute(re.sub(r" REFERENCES auth\.users\(id\) ON DELETE CASCADE", "", ddl))
    conn.execute((MIGRATIONS / "20261230170000_notification_spoken.sql").read_text())
    conn.execute("GRANT SELECT, UPDATE ON notifications, notification_preferences TO reader; NOTIFY pgrst, 'reload schema'")
    for _ in range(100):
        try:
            client.table("notifications").select("spoken_at").limit(0).execute()
            break
        except Exception:  # noqa: BLE001 - not reloaded yet
            time.sleep(0.1)
    return client, conn


@pytest.fixture
def world(inbox, monkeypatch):
    client, conn = inbox
    conn.execute("TRUNCATE notifications, notification_preferences, workflow_runs, approvals, organizations CASCADE")
    for org in (ORG, OTHER):
        conn.execute("INSERT INTO organizations (id) VALUES (%s)", (org,))
    members = {(ORG, ME), (ORG, YOU)}
    monkeypatch.setattr(notification_emitter, "_still_belongs", lambda _c, org, user: (org, user) in members)

    def prefer(mode, user=ME, **more):
        conn.execute("INSERT INTO notification_preferences (org_id, user_id, preferences) VALUES (%s, %s, %s) ON CONFLICT (org_id, user_id) "
                     "DO UPDATE SET preferences = EXCLUDED.preferences", (ORG, user, __import__("json").dumps({"voice_opening": mode, **more})))

    def notice(kind, title, status="pending_approval", *, user=ME, org=ORG, entity="workflow_run", age=0, run_org=None):
        nid, eid = str(uuid4()), str(uuid4())
        if entity == "workflow_run":
            conn.execute("INSERT INTO workflow_runs (id, org_id, status) VALUES (%s, %s, %s)", (eid, run_org or org, status))
        conn.execute("INSERT INTO notifications (id, org_id, user_id, type, title, entity_type, entity_id, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                     (nid, org, user, kind, title, entity, eid, NOW - timedelta(days=age)))
        return nid, eid

    def choose(user=ME, org=ORG):
        return opening.choose_voice_opening(client, org_id=org, user_id=user)

    return SimpleNamespace(client=client, conn=conn, prefer=prefer, notice=notice, choose=choose, members=members)


def test_it_is_silent_until_the_person_asks_for_it(world):
    world.notice("approval_needed", "Approval needed: Refund request")
    assert world.choose() is None
    world.prefer("off")
    assert world.choose() is None
    world.prefer("neutral")
    assert world.choose().text == "You have one new update in your notifications."  # Names nothing.


def test_what_needs_the_person_comes_first_and_only_one_thing_is_named(world):
    world.prefer("details")
    world.notice("run_completed", "Weekly report finished", "completed")
    asked, _ = world.notice("approval_needed", "Approval needed: Refund request", age=2)
    world.notice("run_failed", "Ticket sync failed", "failed")
    said = world.choose()
    assert said.text == "Approval needed: Refund request. You also have two other updates. It's on the Approvals page."
    assert said.notification_ids == (asked,)


@pytest.mark.parametrize("change", [
    "UPDATE workflow_runs SET status = 'running'",  # Decided elsewhere.
    "DELETE FROM workflow_runs",
    "UPDATE notifications SET is_read = true",
    "UPDATE notifications SET is_archived = true",
    "UPDATE notifications SET spoken_at = now()",
    "UPDATE notifications SET created_at = now() - interval '8 days'",
    "UPDATE notifications SET entity_id = NULL",
])
def test_old_settled_or_dismissed_news_is_not_said(world, change):
    world.prefer("details")
    world.notice("approval_needed", "Approval needed: Refund request")
    assert world.choose()
    world.conn.execute(change)
    assert world.choose() is None


def test_a_finished_run_that_later_reads_otherwise_is_not_called_finished(world):
    world.prefer("details")
    _, run = world.notice("run_completed", "Refund finished", "completed")
    world.conn.execute("UPDATE workflow_runs SET status = 'partial_success' WHERE id = %s", (run,))
    assert world.choose() is None


def test_nobody_hears_anothers_news_or_a_workspace_they_left(world):
    world.prefer("details")
    world.prefer("details", user=YOU)
    world.notice("run_failed", "Not yours", "failed", user=YOU)
    world.notice("run_failed", "Elsewhere", "failed", org=OTHER)
    world.notice("run_failed", "Another workspace's run", "failed", run_org=OTHER)
    assert world.choose() is None and world.choose(org=OTHER) is None
    assert world.choose(user=YOU).text.startswith("Not yours.")
    world.members.discard((ORG, YOU))
    assert world.choose(user=YOU) is None


def test_a_kind_switched_off_in_the_app_is_not_said_either(world):
    world.notice("run_failed", "Ticket sync failed", "failed")
    world.prefer("details", bell_run_failed=False)
    assert world.choose() is None


def test_a_source_that_recovered_is_no_longer_said_and_other_system_notices_never_are(world):
    world.prefer("details")
    world.notice("system", "Handbook needs attention", entity="source")
    world.notice("system", "Something else", entity="release")
    assert world.choose().text == "Handbook needs attention. It's in your notifications."
    world.conn.execute("UPDATE notifications SET is_read = true WHERE entity_type = 'source'")  # settle_source_attention
    assert world.choose() is None


def test_an_uncounted_rest_is_not_numbered(world):
    world.prefer("neutral")
    ids = [world.notice("run_failed", f"Run {n} failed", "failed") for n in range(20)]
    assert world.choose().text == "You have several new updates in your notifications."
    world.conn.execute("UPDATE workflow_runs SET status = 'completed' WHERE id <> %s", (ids[-1][1],))
    assert world.choose().text == "You have one new update in your notifications."


def test_two_devices_opened_together_say_it_once_and_an_unheard_one_is_given_back(world):
    world.prefer("neutral")
    ids = {world.notice("run_failed", f"Run {n} failed", "failed")[0] for n in range(2)}
    first, second = world.choose(), world.choose()
    assert first == second and set(first.notification_ids) == ids
    who = {"org_id": ORG, "user_id": ME}
    assert opening.claim_voice_opening(world.client, **who, opening=first)
    assert not opening.claim_voice_opening(world.client, **who, opening=second) and world.choose() is None
    opening.release_voice_opening(world.client, org_id=ORG, user_id=YOU, ids=first.notification_ids)
    assert world.choose() is None  # Not theirs to give back.
    opening.release_voice_opening(world.client, **who, ids=first.notification_ids)
    assert world.choose() == first
    world.conn.execute("UPDATE notifications SET is_read = true WHERE id = %s", (min(ids),))  # Read on the phone meanwhile.
    assert not opening.claim_voice_opening(world.client, **who, opening=first)
    assert len(world.choose().notification_ids) == 1  # The other was not kept.


def test_a_database_without_the_new_column_leaves_voice_silent(world):
    world.prefer("details")
    world.notice("run_failed", "Ticket sync failed", "failed")

    class Broken:
        def table(self, name):
            if name == "notifications":
                raise RuntimeError("column notifications.spoken_at does not exist")
            return world.client.table(name)

    assert opening.choose_voice_opening(Broken(), org_id=ORG, user_id=ME) is None


def test_the_choice_survives_other_settings_being_saved_and_refuses_nonsense():
    saved = flatten_structured_preferences({"voice_opening": "neutral"}, {})
    assert saved["voice_opening"] == "neutral"
    assert flatten_structured_preferences({"run_failed": {"email_enabled": False}}, saved)["voice_opening"] == "neutral"
    assert flatten_structured_preferences({}, None)["voice_opening"] == "off"
    with pytest.raises(ValueError):
        flatten_structured_preferences({"voice_opening": "loud"}, saved)


# --- Said on the connection -------------------------------------------------------------------------------------------------------

LINE = "Ticket sync failed. Do you want to know more?"


def _voice(monkeypatch, *, choose=LINE):
    from app.routers import assistant
    from app.services.pipecat_voice import voice_opening
    from app.services.pipecat_voice.voice_audio_origin import VoicePipelineSession
    from app.services.pipecat_voice.voice_reply_playback import VoicePlaybackTracker
    from tests.services.pipecat_voice import test_voice_goal_readback_turn_boundary as tb

    service, said = tb._service(False)
    session = VoicePipelineSession()
    service._interrupt_reporter = SimpleNamespace(_voice_session=session, voice_session=session, _bot_speaking=False)
    service._playback_tracker = VoicePlaybackTracker(reply_id_getter=lambda: session.reply_id)
    service._prepare_conversation = AsyncMock()
    service._pending_known = True
    given_back, kept = [], []
    monkeypatch.setattr(voice_opening.logger, "warning", lambda *a, **_k: pytest.fail(f"it broke: {a}"))
    monkeypatch.setattr(voice_opening, "_WAIT_S", 0.6)
    monkeypatch.setattr(voice_opening, "_LOOK_S", 0.01)
    monkeypatch.setattr(voice_opening, "opening_for", lambda *_a, **_k: opening.VoiceOpening(choose, ("n1",), len("Ticket sync failed")) if choose else None)
    monkeypatch.setattr(voice_opening, "_give_back", lambda *a: given_back.append(a[-1].notification_ids))
    monkeypatch.setattr(assistant, "_persist_conversation_turn", lambda *_a, **k: kept.append((k["user_text"], k["assistant_text"], k["user_row_stored"])))
    return SimpleNamespace(service=service, session=session, said=said, given_back=given_back, kept=kept, say=lambda **k: voice_opening.say_voice_opening(service, **k))


async def _play(voice, sent_ms, played_ms, interrupted=False):
    while not voice.said:
        await asyncio.sleep(0.005)
    reply = voice.service._playback_tracker.reply(voice.session.reply_id)
    reply.draft = LINE
    reply.note_audio(int(sent_ms * 32), 16000)
    reply.apply_client_report({"played_ms": played_ms, "received_ms": sent_ms, "interrupted": interrupted})


def test_what_was_heard_joins_the_conversation(monkeypatch):
    voice = _voice(monkeypatch)

    async def run():
        heard, _ = await asyncio.gather(voice.say(), _play(voice, 2000, 2000))
        return heard

    assert asyncio.run(run()) == LINE
    assert "".join(t for _n, t in voice.said).strip() == LINE and voice.kept == [("", LINE, True)] and not voice.given_back


def test_a_gap_in_the_audio_is_not_the_end_and_nothing_was_put_up_for_a_yes(monkeypatch):
    voice = _voice(monkeypatch)
    voice.service._interrupt_reporter._bot_speaking = True

    async def run():
        task = asyncio.create_task(voice.say())
        await _play(voice, 2000, 2000)
        await asyncio.sleep(0.1)
        waiting = not task.done()
        voice.service._interrupt_reporter._bot_speaking = False
        return waiting, await task

    assert asyncio.run(run()) == (True, LINE)
    # A "yes" approves only a write read back on this connection. The opening reads none back.
    assert voice.session.pending_approval is None and voice.session.approval_read_back_id is None


def test_cut_off_keeps_only_what_was_heard_and_is_not_said_again(monkeypatch):
    voice = _voice(monkeypatch)

    async def run():
        return (await asyncio.gather(voice.say(), _play(voice, 2000, 1000, interrupted=True)))[0]

    heard = asyncio.run(run())
    assert heard and LINE.startswith(heard) and len(heard) < len(LINE)
    assert voice.kept == [("", heard, True)] and not voice.given_back


@pytest.mark.parametrize("case", ["never played", "connection dropped"])
def test_unheard_is_given_back_and_not_recorded(monkeypatch, case):
    voice = _voice(monkeypatch)

    async def run():
        task = asyncio.create_task(voice.say())
        while not voice.said:
            await asyncio.sleep(0.005)
        if case == "connection dropped":
            voice.session.client_connected = False
        return await task

    assert asyncio.run(run()) is None and voice.given_back == [("n1",)] and not voice.kept


def test_a_word_or_two_is_not_the_news_so_it_is_given_back(monkeypatch):
    voice = _voice(monkeypatch)

    async def run():
        return (await asyncio.gather(voice.say(), _play(voice, 2000, 300, interrupted=True)))[0]

    assert asyncio.run(run()) is None and voice.given_back == [("n1",)] and not voice.kept


@pytest.mark.parametrize("first", ["user_turn_starts", "superseded", "_turn_active", "_recovery_line", "pending_approval"])
def test_the_person_or_an_owed_result_goes_first(monkeypatch, first):
    voice = _voice(monkeypatch)
    setattr(voice.service if first.startswith("_") else voice.session, first, 1)
    assert asyncio.run(voice.say()) is None and not voice.said


@pytest.mark.parametrize("finds", ["a waiting write", "nothing in time", "the read failed"])
def test_it_waits_to_learn_whether_a_write_is_waiting_for_a_yes(monkeypatch, finds):
    from app.services.pipecat_voice import speculative_generation, voice_opening

    voice = _voice(monkeypatch)
    monkeypatch.setattr(voice_opening, "_RECOVERY_S", 0.05)

    async def recover():
        if finds == "the read failed":
            voice.service._conversation_id, voice.service._pending_known = "c1", True
            monkeypatch.setattr(speculative_generation, "load_revision_task_state", AsyncMock(return_value={"_unavailable": True}))
            await voice.service.prepare_connection_recovery()
            return
        await asyncio.sleep(0.01 if finds == "a waiting write" else 0.2)
        voice.session.pending_approval = object()

    async def run():
        return await voice.say(recovering=(asyncio.create_task(recover()),))

    assert asyncio.run(run()) is None and not voice.said


def test_with_nothing_to_say_the_connection_is_untouched(monkeypatch):
    voice = _voice(monkeypatch, choose=None)
    assert asyncio.run(voice.say()) is None and not voice.said and not voice.given_back and voice.session.reply_id == 0


PACE = {"windowStart": "2026-12-01", "windowEnd": "2026-12-31", "target": 100, "currency": "USD", "measured": 10, "even": 50, "evenBy": "2026-12-15"}


@pytest.fixture
def goals(world, monkeypatch):
    """Two workspaces whose Goals are measured as told here; everything about notices is real."""
    from app.services import goal_pace_notices as pace

    world.conn.execute("GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO reader")
    world.conn.execute("TRUNCATE goals, organization_members CASCADE")
    for org, user, role in ((ORG, ME, "owner"), (ORG, YOU, "member"), (OTHER, YOU, "admin")):
        world.conn.execute("INSERT INTO organization_members (org_id, user_id, role) VALUES (%s, %s, %s)", (org, user, role))
    state = {}

    def measure(_c, _org, goal, **_k):
        said, *changed = state.get(goal, ("fine",))
        return said, {"id": goal, "objective": f"Goal {goal[-1]}"}, {**PACE, **(changed[0] if changed else {})}

    monkeypatch.setattr(pace, "goal_pace", measure)
    monkeypatch.setattr(pace, "_left_at", {"goals": None, "notices": None})

    def add(number, said=None, *, org=ORG, kind="dated", status="active", category="objective"):
        gid = f"00000000-0000-0000-0000-{number:012d}"
        metrics = {"contract": {"target": {"value": 5, **({"window": {"kind": kind}} if kind else {})}}}
        world.conn.execute("INSERT INTO goals (id, org_id, category, status, success_metrics) VALUES (%s, %s, %s, %s, %s)",
                           (gid, org, category, status, __import__("json").dumps(metrics)))
        state[gid] = said or ("fine",)
        return gid

    def unread():
        return {(str(r[0]), str(r[1]), str(r[2])) for r in world.conn.execute(
            "SELECT org_id, user_id, entity_id FROM notifications WHERE NOT is_read").fetchall()}

    return SimpleNamespace(pace=pace, add=add, state=state, unread=unread)


def test_the_notice_reaches_the_real_inbox_once_and_settles_only_its_own(world, goals):
    mine, second, theirs = goals.add(1, ("behind",)), goals.add(2, ("behind",)), goals.add(3, ("behind",), org=OTHER)
    everyone = {(ORG, ME, mine), (ORG, ME, second), (OTHER, YOU, theirs)}  # Owners and admins, never the plain member.
    assert goals.pace.run_goal_pace_tick(world.client)["told"] == 3
    assert goals.pace.run_goal_pace_tick(world.client)["told"] == 0
    assert goals.unread() == everyone
    kinds = world.conn.execute("SELECT DISTINCT type, entity_type, url FROM notifications WHERE entity_id = %s", (mine,)).fetchall()
    assert [tuple(k) for k in kinds] == [("system", "goal", f"/goals/{mine}")]
    # Paused, so it is no longer among the active Goals: its own waiting notice is how it is found.
    world.conn.execute("UPDATE goals SET status = 'paused' WHERE id = %s", (mine,))
    goals.state[mine] = ("closed",)
    assert goals.pace.run_goal_pace_tick(world.client)["settled"] == 1 and goals.unread() == everyone - {(ORG, ME, mine)}


def test_many_waiting_notices_do_not_keep_a_later_one_from_settling(world, goals, monkeypatch):
    monkeypatch.setattr(goals.pace, "_PAGE", 5)
    stuck = [goals.add(n, ("behind",)) for n in range(10, 32)]
    for _ in range(12):
        goals.pace.run_goal_pace_tick(world.client)
    assert {g for _, _, g in goals.unread()} == set(stuck)
    world.conn.execute("UPDATE goals SET status = 'paused'")
    for g in stuck:
        goals.state[g] = ("unknown",)
    goals.state[stuck[7]] = ("closed",)
    for _ in range(6):
        goals.pace.run_goal_pace_tick(world.client)
    assert {g for _, _, g in goals.unread()} == set(stuck) - {stuck[7]}


def test_a_goal_behind_pace_is_said_only_while_a_new_measurement_agrees(world, goals):
    goal = goals.add(1, ("behind",))
    goals.pace.run_goal_pace_tick(world.client)
    world.prefer("details")
    said = world.choose()
    assert said.text == "Behind pace: Goal 1. Do you want to know more?" and len(said.notification_ids) == 1
    for changed in (("fine",), ("closed",), ("unknown",), ("behind", {"target": 200}), ("behind", {"windowEnd": "2027-01-31"})):
        goals.state[goal] = changed
        assert world.choose() is None
    goals.state[goal] = ("behind",)
    world.prefer("neutral")
    assert world.choose().text == "You have one new update in your notifications."
    world.prefer("details", bell_goal_behind_pace=False)
    assert world.choose() is None  # They switched this kind off.


def test_only_a_few_goals_are_measured_before_voice_opens(world, goals, monkeypatch):
    for n in range(1, 7):
        goals.add(n, ("behind",))
    goals.pace.run_goal_pace_tick(world.client)
    measured, real = [], goals.pace.goal_pace
    monkeypatch.setattr(goals.pace, "goal_pace", lambda c, o, g, **k: measured.append(g) or real(c, o, g, **k))
    world.prefer("details")
    assert world.choose().text.split(". ")[1] == "You also have several other updates" and len(measured) == 3
    world.prefer("neutral")
    assert world.choose().text == "You have several new updates in your notifications."  # Three were measured, but there may be more.


def test_other_system_notices_are_still_not_said(world):
    world.prefer("details")
    world.notice("system", "Your weekly summary", entity="workspace")
    assert world.choose() is None


def test_active_goals_with_a_dated_target_are_measured_in_turn(world, goals, monkeypatch):
    due = [(ORG, goals.add(n)) for n in (1, 2, 3)]
    goals.add(4, kind=None), goals.add(5, status="paused"), goals.add(6, category="other")
    monkeypatch.setattr(goals.pace, "_PAGE", 2)
    turn = lambda: list(goals.pace._in_turn(world.client, "goals"))  # noqa: E731
    assert turn() == due[:2] and turn() == due[2:] and turn() == due[:2]
    assert next(goals.pace._in_turn(world.client, "goals")) == due[2]  # Stopped early: only what was handed out is behind it.
