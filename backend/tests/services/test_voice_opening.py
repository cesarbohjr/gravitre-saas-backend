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


def test_a_finished_briefing_is_said_until_a_newer_one_is_asked_for(world, monkeypatch):
    bosses = [ME]
    monkeypatch.setattr("app.services.ops_notifications.org_member_user_ids", lambda _c, org, roles: bosses if (org, roles) == (ORG, ["owner", "admin"]) else [])
    world.conn.execute("CREATE TABLE IF NOT EXISTS intelligence_overview_sweeps (id uuid PRIMARY KEY, org_id uuid, created_at timestamptz); "
                       "GRANT SELECT ON intelligence_overview_sweeps TO reader; NOTIFY pgrst, 'reload schema'")
    world.prefer("details")
    _, sweep = world.notice("system", "Your business briefing is ready", entity="business_briefing")
    world.conn.execute("INSERT INTO intelligence_overview_sweeps VALUES (%s, %s, now())", (sweep, ORG))
    for _ in range(100):
        if world.choose():
            break
        time.sleep(0.1)
    assert world.choose().text == "Your business briefing is ready. It's on the Business briefing page."
    bosses.clear()  # No longer an owner or admin: they couldn't open it.
    assert world.choose() is None
    bosses.append(ME)
    assert world.choose()
    world.conn.execute("INSERT INTO intelligence_overview_sweeps VALUES (%s, %s, now() + interval '1 minute')", (str(uuid4()), ORG))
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


def _place(org, number):
    return f"{org[:-2]}{number}{org[-1]}"


@pytest.fixture
def sales(world, goals, monkeypatch):
    """Research records made by the planner's own comparison and saved by the real audit writer."""
    from app.services import sales_change_notices as change
    from app.services.objective_research_evidence import Observation, recovery_proposal
    from app.workflows import audit

    world.conn.execute(re.search(r"CREATE TABLE IF NOT EXISTS public\.audit_logs \(.*?\n\);",
                                 (MIGRATIONS / "20260424_gravitre_frontend_contract_schema.sql").read_text(), re.S).group(0)
                       .replace("REFERENCES auth.users(id) ON DELETE SET NULL", ""))
    world.conn.execute("""CREATE TABLE IF NOT EXISTS connectors (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, type text, status text,
                          environment text, created_at timestamptz, deleted_at timestamptz)""")
    world.conn.execute("GRANT SELECT, INSERT ON audit_logs TO reader; GRANT SELECT ON connectors TO reader; NOTIFY pgrst, 'reload schema'")
    world.conn.execute("TRUNCATE audit_logs, connectors, environments")
    for org in (ORG, OTHER):
        for number, name in ((1, "production"), (2, "staging")):
            world.conn.execute("INSERT INTO environments (id, org_id, name) VALUES (%s, %s, %s)", (_place(org, number), org, name))
            world.conn.execute("INSERT INTO connectors (org_id, type, status, environment, created_at) VALUES (%s, 'hubspot', 'active', %s, %s)",
                               (org, name, NOW - timedelta(days=90)))
    for _ in range(100):
        try:
            world.client.table("audit_logs").select("id").limit(0).execute()
            world.client.table("connectors").select("id").limit(0).execute()
            break
        except Exception:  # noqa: BLE001 - not reloaded yet
            time.sleep(0.1)
    privacy = {"mode": "standard"}
    monkeypatch.setattr(audit, "_get_org_pii_mode", lambda *_: privacy["mode"])
    monkeypatch.setattr(audit, "_schedule_siem_dispatch", lambda *_: None)
    today = NOW.date()

    def research(goal, before, after, *, org=ORG, days=31, age=0, currency="USD", complete=True, place=1, **also):
        ended = today - timedelta(days=age)
        start = today + timedelta(days=5)
        contract = {"metricKey": "won_revenue", "unit": "currency", "direction": "increase", "definitionSource": "platform", "environmentId": "ws",
                    "sourceSystem": "hubspot", "verificationRecipe": "crm-deal-progress",
                    "target": {"window": {"kind": "dated", "timezone": "UTC", "start": str(start), "end": str(start + timedelta(days=days - 1))}}}
        deals = [Observation(str(i), "c", "a", "won", "success", str(ended - timedelta(days=ago)), amount, currency)
                 for i, (ago, amount) in enumerate(((days + 1, before), (1, after)))]
        found = recovery_proposal(contract=contract, org=org, workspace="ws", connector="c", account="a", recipe="crm-deal-progress",
                                  source="hubspot", observations=deals, complete=complete, as_of=ended)
        run = str(uuid4())
        audit.write_audit_event(world.client, org, str(uuid4()), "objective.approved_research", "workflow_run", run,
                                {"objectiveId": goal, "environmentId": _place(org, place), "targetResearch": found, "targetProposal": None, **also})
        world.conn.execute("UPDATE audit_logs SET created_at = %s WHERE resource_id = %s", (datetime.now(timezone.utc) - timedelta(days=age), run))
        return found

    return SimpleNamespace(change=change, research=research, tick=lambda: change.run_sales_change_tick(world.client), today=today, privacy=privacy)


def test_a_measured_fall_in_sales_is_told_once_with_its_figures_and_said_by_voice(world, goals, sales):
    goal = goals.add(1)
    sales.research(goal, 1234567890.5, 802469000.25)
    assert sales.tick() == {"checked": 1, "told": 1, "settled": 0} and sales.tick()["told"] == 0
    day = lambda ago: sales.today - timedelta(days=ago)  # noqa: E731
    title, body, url, user = world.conn.execute("SELECT title, body, url, user_id::text FROM notifications").fetchall()[0]
    assert (title, url, user) == (f"HubSpot showed won sales down 35% in the 31 days to {day(1).day} {day(1):%B}, compared with the 31 days before",
                                  f"/goals/{goal}", ME)
    assert body == (f"802,469,000.25 USD won from {day(31)} through {day(1)}, down from 1,234,567,890.50 USD from {day(62)} through {day(32)}. "
                    "Every won deal in both periods was counted. This doesn't show why, and it isn't a forecast.")
    world.prefer("details")
    assert world.choose().text == f"{title}. Want to talk about what you could do next?"
    world.prefer("neutral")
    assert world.choose().text == "You have one new update in your notifications."
    world.prefer("details", bell_sales_down=False)
    assert world.choose() is None


@pytest.mark.parametrize("before,after,more", [
    (100, 100, {}), (100, 140, {}), (0, 50, {}),  # Steady, up, nothing to compare with.
    (100, 91, {}), (100, 10, {"days": 6}),  # Too small, too short.
    (100, 10, {"complete": False}), (100, 10, {"currency": None}),  # Not every deal, or no currency.
    (100, 10, {"age": 8}),  # Old.
])
def test_sales_that_held_up_or_are_uncertain_are_not_news(world, goals, sales, before, after, more):
    sales.research(goals.add(1), before, after, **more)
    assert sales.tick()["told"] == 0
    assert not world.conn.execute("SELECT 1 FROM notifications").fetchall()


def test_a_workspace_that_keeps_no_numbers_in_its_records_hears_nothing(world, goals, sales):
    sales.privacy["mode"] = "strict"
    sales.research(goals.add(1), 100, 50)
    assert sales.tick() == {"checked": 0, "told": 0, "settled": 0}


def test_a_newer_reading_decides_whether_the_fall_is_still_said(world, goals, sales):
    goal = goals.add(1)
    world.prefer("details")
    sales.research(goal, 100, 50, age=2)
    sales.tick()
    assert world.choose()
    # Two readings in one record that disagree: nothing certain, so it isn't said, and the notice isn't called settled.
    other = sales.research(goal, 100, 90)
    world.conn.execute("DELETE FROM audit_logs WHERE created_at > now() - interval '1 day'")
    sales.research(goal, 100, 50, age=1, targetProposal=other)
    assert world.choose() is None and sales.tick() == {"checked": 1, "told": 0, "settled": 0} and goals.unread()
    sales.research(goal, 100, 40)  # Fell further: the new figures replace the old notice, which isn't said meanwhile.
    assert world.choose() is None
    assert sales.tick() == {"checked": 1, "told": 1, "settled": 1}
    assert "down 60%" in world.choose().text and len(goals.unread()) == 1
    sales.research(goal, 100, 120)  # Recovered. Another workspace's identical fall doesn't keep this one alive.
    sales.research(goals.add(2), 100, 40, org=OTHER)
    assert world.choose() is None and sales.tick()["settled"] == 1 and not goals.unread()


def test_a_fall_is_told_only_in_its_own_workspace_while_its_goal_is_pursued(world, goals, sales, monkeypatch):
    monkeypatch.setattr(sales.change, "_PAGE", 2)
    mine, theirs = goals.add(1), goals.add(2, org=OTHER)
    sales.research(mine, 100, 50, age=3)
    for _ in range(5):  # A busy workspace doesn't hide another's.
        sales.research(theirs, 100, 20, org=OTHER)
    assert sales.tick()["told"] == 2
    assert {(o, u) for o, u, _ in goals.unread()} == {(ORG, ME), (OTHER, YOU)}
    world.prefer("details")
    assert "down 50%" in world.choose().text
    world.members.discard((ORG, ME))
    assert world.choose() is None
    world.members.add((ORG, ME))
    world.conn.execute("UPDATE goals SET status = 'archived' WHERE id = %s", (mine,))
    assert world.choose() is None and sales.tick()["settled"] == 1


def test_the_planners_other_record_of_a_change_reads_the_same(sales):
    from decimal import Decimal

    from app.services.objective_observed_baseline import verified_baseline_proposal

    def packet(before, after):
        day = lambda ago: sales.today - timedelta(days=ago)  # noqa: E731
        source = {"recipe": "crm-deal-progress", "metricKey": "won_revenue", "system": "hubspot", "recordType": "deal"}
        rows = [{"record": str(i), "connector": "c", "decision": "success", "value": v, "evidence": {
            "record_id": str(i), "system": "hubspot", "record_type": "deal", "stage_outcome": "won", "closedate": str(day(ago)), "amount": v,
            "currency": "USD"}} for i, (ago, v) in enumerate(((31, before), (1, after)))]
        return verified_baseline_proposal(source=source, observations=rows, complete=True, scope="o/w", connector="c", as_of=sales.today, contract={
            "metricKey": "won_revenue", "direction": "increase", "measurement": {"recipe": "crm-deal-progress", "sourceSystem": "hubspot"},
            "target": {"window": {"start": str(sales.today), "end": str(sales.today + timedelta(days=29))}}})

    read = lambda *v: sales.change.sales_finding({"objectiveId": "g", "environmentId": "w", "targetProposal": packet(*v)})  # noqa: E731
    fell, rose = read(100, 60), read(60, 100)
    assert fell["down"] is True and fell["drop"] == Decimal("0.4") and rose["down"] is False


def test_a_yes_to_the_sales_line_is_a_conversation_and_acting_on_it_is_an_ordinary_goal(world, goals, sales):
    from app.services.conversation_tier import classify_conversation_tier
    from app.services.objective_capability_composer import looks_like_objective
    from app.services.offered_action_continuation import resolve_offered_action_turn

    sales.research(goals.add(1), 100, 50)
    sales.tick()
    world.prefer("details")
    heard = [{"role": "assistant", "content": world.choose().text}]
    for reply in ("Yes", "yes please", "sure, go ahead"):
        assert resolve_offered_action_turn(reply, task_state=None, conversation_history=heard).kind == "none"  # Starts nothing.
    assert classify_conversation_tier("Yes", history=heard).tier == "deep"  # Answered with evidence, not small talk.
    assert looks_like_objective("Yes, increase sales next month") and not looks_like_objective("Yes")


def test_the_same_fall_measured_every_day_is_told_once_even_after_it_is_read(world, goals, sales):
    world.prefer("details")
    goal = goals.add(1)
    for ago, after in ((4, 65), (3, 65), (2, 64), (1, 70)):
        sales.research(goal, 100, after, age=ago)
        assert sales.tick()["told"] == (1 if ago == 4 else 0)
        assert "down 35%" in world.choose().text  # Unread, it is still true: said with its own dates.
    world.conn.execute("UPDATE notifications SET is_read = true")
    sales.research(goal, 100, 66)
    assert sales.tick()["told"] == 0 and world.choose() is None
    sales.research(goal, 100, 50)  # Clearly worse: news again.
    assert world.choose() is None and sales.tick()["told"] == 1 and "down 50%" in world.choose().text


@pytest.mark.parametrize("told_ago,told", [("30 days", 0), ("32 days", 1)])
def test_a_fall_that_lasts_is_told_again_after_a_whole_period(world, goals, sales, told_ago, told):
    goal = goals.add(1)
    sales.research(goal, 100, 60, age=1)
    sales.tick()
    world.conn.execute("UPDATE notifications SET is_read = true, created_at = now() - %s::interval", (told_ago,))
    sales.research(goal, 100, 60)
    assert sales.tick()["told"] == told


def test_an_owner_who_was_missed_is_told_and_the_others_are_not_told_twice(world, goals, sales, monkeypatch):
    from app.services import notification_emitter as emitter

    real, down = emitter.emit_notification, [True]
    monkeypatch.setattr(emitter, "emit_notification", lambda *a, **k: None if k["user_id"] == YOU and down[0] else real(*a, **k))
    goal = goals.add(1)
    world.conn.execute("UPDATE organization_members SET role = 'admin' WHERE org_id = %s AND user_id = %s", (ORG, YOU))
    sales.research(goal, 100, 60, age=1)
    assert sales.tick()["told"] == 1  # The other person's notice couldn't be saved.
    down[0] = False
    sales.research(goal, 100, 60)  # The next day's figures, for the same fall.
    assert sales.tick() == {"checked": 1, "told": 1, "settled": 0}
    assert sales.tick() == {"checked": 1, "told": 0, "settled": 0}
    found = world.conn.execute("SELECT user_id::text, is_read FROM notifications WHERE org_id = %s", (ORG,)).fetchall()
    assert sorted(tuple(r.values()) if isinstance(r, dict) else tuple(r) for r in found) == sorted([(ME, False), (YOU, False)])


def test_corrected_figures_for_the_same_days_replace_the_notice(world, goals, sales):
    world.prefer("details")
    goal = goals.add(1)
    sales.research(goal, 100, 60)
    sales.tick()
    sales.research(goal, 100, 65)
    assert world.choose() is None and sales.tick() == {"checked": 1, "told": 1, "settled": 1}
    assert "down 35%" in world.choose().text


def test_one_measurement_never_settles_another(world, goals, sales):
    first, second = goals.add(1), goals.add(2)
    sales.research(first, 100, 60, age=3)
    assert sales.tick()["told"] == 1
    sales.research(second, 100, 105, days=7)  # Another length of period.
    sales.research(second, 100, 120, place=2)  # Another environment.
    sales.research(second, 100, 55, age=1)  # The same measurement, for a Goal that is then stopped.
    world.conn.execute("UPDATE goals SET status = 'archived' WHERE id = %s", (second,))
    world.prefer("details")
    assert sales.tick() == {"checked": 1, "told": 0, "settled": 0} and "down 40%" in world.choose().text
    world.conn.execute("UPDATE goals SET status = 'active'")
    assert sales.tick() == {"checked": 3, "told": 0, "settled": 0} and "down 40%" in world.choose().text


@pytest.mark.parametrize("change", [
    "UPDATE connectors SET status = 'disconnected'", "UPDATE connectors SET deleted_at = now()", "UPDATE connectors SET type = 'salesforce'",
    "UPDATE connectors SET environment = 'staging'", "UPDATE connectors SET created_at = now()",  # Connected again since: maybe another account.
    "UPDATE environments SET is_active = false", f"UPDATE connectors SET org_id = '{OTHER}'",
    "UPDATE audit_logs SET created_at = now() - interval '8 days'",  # No longer recent.
])
def test_a_fall_is_not_said_once_its_source_is_gone_or_it_is_old(world, goals, sales, change):
    world.prefer("details")
    sales.research(goals.add(1), 100, 60, age=1)
    assert sales.tick()["told"] == 1 and world.choose()
    world.conn.execute(change)
    assert world.choose() is None
    assert sales.tick()["settled"] == 1 and not goals.unread()


def test_a_scan_that_stopped_early_settles_nothing_it_did_not_see(world, goals, sales, monkeypatch):
    sales.research(goals.add(1), 100, 60, age=2)
    sales.tick()
    monkeypatch.setattr(sales.change, "_PAGE", 1)
    monkeypatch.setattr(sales.change, "_MOST_PAGES", 1)
    sales.research(goals.add(2, org=OTHER), 100, 100, org=OTHER)
    assert sales.tick()["settled"] == 0 and len(goals.unread()) == 1


@pytest.mark.parametrize("spoil", [
    lambda f: f["targetResearch"]["referencePeriod"].update(endExclusive="2026-01-01", start="2025-12-01"),  # Not one after the other.
    lambda f: f["targetResearch"]["referencePeriod"].update(start="2020-01-01"),  # Not the same length.
    lambda f: f.pop("environmentId"),
])
def test_periods_that_do_not_compare_say_nothing(sales, goals, spoil):
    row = {"objectiveId": "g", "environmentId": "e", "targetResearch": sales.research(goals.add(1), 100, 60)}
    assert sales.change.sales_finding(row)["down"]
    spoil(row)
    assert sales.change.sales_finding(row) is None


def test_a_period_that_ended_long_ago_is_not_news_however_new_its_record(world, goals, sales):
    sales.research(goals.add(1), 100, 60, age=9)
    world.conn.execute("UPDATE audit_logs SET created_at = now()")
    assert sales.tick()["told"] == 0
