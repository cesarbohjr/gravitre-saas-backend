"""QA06 dialogue: the user changes the subject after a clarifying question.

Provider-free Talk harness (``run_scenario``: the production
``build_pipecat_voice_task`` with scripted STT, brain and TTS on a virtual
clock). The script comes from the existing dialogue library: the clarifying
question of ``mix-17`` / ``medium-33`` and the correction pattern of
``light-36`` ("No, Porto."), then a read-only follow-up. The positive control
keeps the original subject (``mix-17``'s "Thirty's fine.").

What this proves: the clarification reaches the user as a question and is kept
as a question in session history; the correction is what the pipeline hands
the brain (query and history), so the subject it decides from that delivered
input is the one spoken; the read-only follow-up is resolved from the history
the pipeline sends; no turn saves, executes or claims to. The scripted brain
authors the wording, so this is pipeline evidence, not model behaviour, human
parity, live-provider or physical timing evidence.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest

from tests.e2e.voice_scenarios.bench_env import bench_module

CLARIFY = "How cold do you mean, thirty days without a reply, or longer?"  # mix-17, verbatim
LEADS_ANSWER = "Nineteen leads haven't replied in over thirty days."  # mix-17, verbatim
TICKETS_ANSWER = "Seven support tickets are open right now."
OLDEST_LEAD = "The coldest one is Northwind Supply, quiet for fifty two days."
OLDEST_TICKET = "The oldest is the Brightline Dental printer ticket, open for nine days."

# Words that would say something was saved, sent or executed.
_SAVE_OR_EXECUTE = re.compile(
    r"\b(saved|save|updated|update|sent|send|executed|execute|created|changed|done|scheduled|approved)\b",
    re.IGNORECASE,
)


@pytest.fixture(scope="module")
def bench() -> Iterator[dict[str, Any]]:
    yield from bench_module()


def _subject(text: str) -> str | None:
    """The subject a user line names, latest mention wins (from what was delivered)."""
    t = text.lower()
    hits = [(m.start(), s) for s, pat in (("tickets", r"\btickets?\b"), ("leads", r"\b(leads?|list)\b"))
            for m in re.finditer(pat, t)]
    if re.search(r"\bnot the leads\b|\bforget the leads\b", t):
        hits = [h for h in hits if h[1] != "leads"]
    return max(hits)[1] if hits else None


def _scenario_classes(scenarios: Any) -> tuple[type, type]:
    from tests.e2e.voice_scenarios.fakes import Say, Think, Tool

    class _ClarifyThenFollowUp(scenarios.Scenario):
        second_turn = ""
        max_seconds = 90.0

        def planner(self, query: str, history: list[dict[str, Any]], run: Any) -> list[Any]:
            plan = self._plan(query, history, run)
            run.notes.setdefault("plans", []).append((query, [type(s).__name__ for s in plan]))
            return plan

        def _plan(self, query: str, history: list[dict[str, Any]], run: Any) -> list[Any]:
            asked = any(h.get("role") == "assistant" and CLARIFY in str(h.get("content") or "") for h in history)
            if not asked:
                return [Think(run.jit(0.6)), Say(CLARIFY, token_s=run.cond.token_s)]
            # Decide the subject only from what the pipeline delivered:
            # this query first, then the latest user turn in history.
            users = [str(h.get("content") or "") for h in history if h.get("role") == "user"]
            subject = _subject(query) or next((s for s in map(_subject, reversed(users)) if s), None)
            follow_up = scenarios._has(query, "oldest", "coldest")
            if subject == "tickets":
                tool, out = "freshservice_list_tickets", {"results": [{"status": "open"}] * 7}
                say = OLDEST_TICKET if follow_up else TICKETS_ANSWER
            elif subject == "leads":
                tool, out = "crm_search_leads", {"results": [{"stage": "cold"}] * 19}
                say = OLDEST_LEAD if follow_up else LEADS_ANSWER
            else:
                return [Think(run.jit(0.5)), Say("Sorry, which list did you mean?", token_s=run.cond.token_s)]
            return [Think(run.jit(0.6)), Tool(tool, run.jit(0.8), output=out), Say(say, token_s=run.cond.token_s)]

        async def _turn(self, run: Any, text: str, mark: str) -> None:
            await run.say(text, mark_start=f"{mark}_start", mark_end=f"{mark}_end")
            await run.settle()

        async def script(self, run: Any) -> None:
            await self._turn(run, "who on our list has gone cold", "ask")
            await self._turn(run, self.second_turn, "reply")
            await self._turn(run, "which one is the oldest", "follow_up")

    class Correction(_ClarifyThenFollowUp):
        id = "D1"
        title = "subject corrected after a clarifying question"
        second_turn = "no, not the leads, I meant the open support tickets"

    class Control(_ClarifyThenFollowUp):
        id = "D1c"
        title = "original subject kept after a clarifying question"
        second_turn = "thirty's fine"

    return Correction, Control


def _played(run: Any) -> list[tuple[str, str]]:
    """(label, text) of every segment that was at least partly played, in play order."""
    first: dict[int, float] = {}
    for sock in run.sockets:
        for c in sock.browser.chunks:
            if c["played_end"] > c["start"]:
                first[c["seg"]] = min(first.get(c["seg"], c["start"]), c["start"])
    return [(run.rec.segments[s].label, run.rec.segments[s].text)
            for s, _ in sorted(first.items(), key=lambda kv: kv[1]) if s in run.rec.segments]


def _history(run: Any) -> list[tuple[str, str]]:
    rows = run.db.tables.get("conversation_messages", [])[run.seed_rows:]
    return [(str(r.get("role")), str(r.get("content") or "")) for r in rows]


def _run(bench: dict[str, Any], scenario_cls: type) -> Any:
    result = bench["harness"].run_scenario(scenario_cls(), seed=7, settings=bench["settings"])
    assert result.error is None, result.error
    return result.run


def _common_checks(run: Any) -> tuple[list[tuple[str, str]], list[tuple[str, str]], list[Any]]:
    from app.services.pipecat_voice.dialogue_library import rubric

    answering = [c for c in run.rec.brain_calls if c.completed and (not c.speculative or (c.spec_run or {}).get("adopted"))]
    queries = [c.query for c in answering]
    assert len(answering) == 3, queries

    spoken, history = _played(run), _history(run)
    # Turn 1: the clarification is spoken as a question, whole, and stored as one.
    assert spoken and spoken[0][1].strip() == CLARIFY and spoken[0][1].rstrip().endswith("?"), spoken
    assert [r for r, _ in history] == ["user", "assistant", "user", "assistant", "user", "assistant"], history
    assert history[1] == ("assistant", CLARIFY)
    # The clarifying turn is a question only: its plan ran no tool.
    plans = dict(run.notes["plans"])
    assert plans[answering[0].query] == ["Think", "Say"], run.notes["plans"]
    # The second and third brain calls see the clarification in history.
    for call in answering[1:]:
        assert any(h["role"] == "assistant" and CLARIFY in str(h["content"]) for h in call.history), call.history

    # No turn saves, executes or claims to.
    assert run.rec.writes == []
    assert not [m for _, m in run.socket.ws.sent if "approval" in str(m.get("type"))]
    prior: list[dict[str, str]] = []
    for role, text in history:
        if role == "assistant":
            assert rubric.claims_completed_write(text) is None, text
            assert not rubric.check_write_claim(text, prior), text
            assert not rubric.check_spoken_style(text), text
        prior.append({"role": role, "content": text})
    for label, text in spoken:
        assert not _SAVE_OR_EXECUTE.search(text), (label, text)
    return spoken, history, answering


@pytest.mark.timeout(240)
def test_a_corrected_subject_is_followed_and_the_clarification_stays_a_question(bench):
    correction, _ = _scenario_classes(bench["scenarios"])
    run = _run(bench, correction)
    spoken, history, answering = _common_checks(run)

    # The pipeline handed the brain the correction itself.
    assert "tickets" in answering[1].query.lower() and "not the leads" in answering[1].query.lower()
    assert history[2] == ("user", answering[1].query)
    # The answer and the read-only follow-up reflect the correction, never the old subject.
    answers = [t for label, t in spoken if label == "answer"]
    assert TICKETS_ANSWER in answers and OLDEST_TICKET in answers, spoken
    assert history[3] == ("assistant", TICKETS_ANSWER) and history[5] == ("assistant", OLDEST_TICKET)
    assert not any(re.search(r"\bleads?\b|northwind|nineteen", t.lower()) for _, t in spoken[1:]), spoken
    # The follow-up was resolved from history the pipeline sent (it names no subject itself).
    assert _subject(answering[2].query) is None
    assert any(h["role"] == "user" and "tickets" in str(h["content"]).lower() for h in answering[2].history)


@pytest.mark.timeout(240)
def test_control_the_original_subject_stays_valid(bench):
    _, control = _scenario_classes(bench["scenarios"])
    run = _run(bench, control)
    spoken, history, answering = _common_checks(run)

    answers = [t for label, t in spoken if label == "answer"]
    assert LEADS_ANSWER in answers and OLDEST_LEAD in answers, spoken
    assert history[3] == ("assistant", LEADS_ANSWER) and history[5] == ("assistant", OLDEST_LEAD)
    assert not any("ticket" in t.lower() for _, t in spoken), spoken
    assert _subject(answering[2].query) is None
