"""Backchannel-aware user turn start strategy for the live Pipecat voice path.

Conversational-realism Phase 1 (real, live implementation - not a stub).

Pipecat's turn-taking model separates "propose a turn boundary" (a service
with its own turn detection, e.g. Deepgram Flux, emits
``ProposedUserStartedSpeakingFrame`` / ``ProposedUserStoppedSpeakingFrame``)
from "resolve the proposal into a decision"
(``ExternalUserTurnStartStrategy``/``ExternalUserTurnStopStrategy``, which emit
the real ``UserStartedSpeakingFrame``/``UserStoppedSpeakingFrame`` and broadcast
the interruption). The stock strategy resolves a start proposal immediately -
this is the confirmed, live root cause of the "agent stops on every uh-huh"
bug: there is no room to look at the words before cutting the agent off.

This module subclasses that resolver so that, ONLY when the bot is currently
speaking, a proposed user-turn-start is held open for a short, bounded grace
window instead of being resolved instantly. During that window we watch for
the utterance's transcript. As soon as we have enough to classify it (or the
window times out), we resolve:

  - BACKCHANNEL  -> the turn opens with interruptions AND UserStartedSpeaking
                     frames disabled, and the just-buffered text is dropped
                     from the LLM context via trigger_reset_aggregation() so
                     "uh-huh" never becomes a fake user message. Agent audio
                     is never touched.
  - anything else (STOP_COMMAND / CORRECTION / NEW_QUESTION / INTERRUPTION)
                  -> the turn opens normally, with the real interruption
                     broadcast exactly as it always was. Genuine interruptions
                     are unaffected other than the bounded classification
                     delay inherent to needing the words first.

When the bot is NOT speaking, this strategy is a pass-through to the stock
``ExternalUserTurnStartStrategy`` behavior - there is nothing to protect, so
no delay is introduced on the common case of a normal, non-overlapping turn.
"""
from __future__ import annotations

import asyncio
import functools
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
)
from pipecat.turns.types import ProcessFrameResult
from pipecat.turns.user_start.external_user_turn_start_strategy import (
    ExternalUserTurnStartStrategy,
)

from app.services.pipecat_voice.conversational_turn_controller_v2 import ConversationalTurnControllerV2, TurnAction
from app.core.logging import get_logger
from app.services.pipecat_voice.text_turn_kick import is_typed
from app.services.pipecat_voice.backchannel_classifier import (
    BackchannelClassification,
    InterruptIntent,
    classify_interrupt_intent,
    classify_user_utterance,
    could_become_speech_stop,
    is_backchannel,
    is_resume_request,
)

logger = get_logger(__name__)

# Held words that end the running work: its writes are refused at once.
_CANCELS_RUNNING_WORK = frozenset(
    {InterruptIntent.TASK_CANCEL, InterruptIntent.STOP, InterruptIntent.CORRECTION}
)

# Bounded wait for a transcript before a still-unclassified, bot-speaking-
# overlapping turn start is forced to resolve as a real interruption (safe
# default: never let an unclassified utterance suppress agent audio
# indefinitely). Chosen to comfortably cover a short backchannel word's STT
# finalization time without adding perceptible extra latency to a genuine
# interruption - Phase 6 instruments the real, live distribution of this.
DEFAULT_GRACE_PERIOD_S = 0.6
# While the bot is talking, a start with no words yet keeps waiting up to this
# long before it counts as an interruption: the bot's own voice through a
# speaker trips the start detector before any transcript arrives.
MAX_WORDLESS_WAIT_WHILE_SPEAKING_S = 1.8
# After interim "stop" / "no", how long to wait for a next word that would make
# it "stop talking" / "no need to read it" before deciding on the words heard.
SPEECH_STOP_CONTINUATION_WAIT_S = 0.5
# voice_interrupt_intents_v1: a wordless start that ran out the wait above while
# a turn's work runs silences the reply but keeps the work; the decision waits
# this long for the final words, then falls back to an ordinary interruption.
WORDLESS_HOLD_MAX_S = 4.0

# While the brain is still working and nothing is playing, these never cancel
# the request in flight: hesitations, acknowledgements, presence checks and
# small talk. ("you there?" used to cancel the turn and get "Yes, I'm here!",
# and the original request never ran.)
_PRESENCE_RE = re.compile(
    r"(?i)^\s*(?:(?:hey|hi|hello|um+|uh+|hmm+|so|ok(?:ay)?)[,.!?\s]*)*"
    r"(?:hello|hey|hi|you\s+there|are\s+you\s+(?:still\s+)?there|still\s+there|anyone\s+there|"
    r"can\s+you\s+hear\s+me|still\s+(?:working|thinking)(?:\s+on\s+it)?|are\s+you\s+(?:working|thinking)|"
    r"take\s+your\s+time|no\s+rush|whenever)?[,.!?\s]*$"
)
_THINKING_HOLD_MAX_WORDS = 6


def is_hold_while_thinking(text: str) -> bool:
    """True when speech during the brain's thinking window must not cancel it."""
    stripped = (text or "").strip()
    if not stripped:
        return True
    if len(stripped.split()) > _THINKING_HOLD_MAX_WORDS:
        return False
    classification = classify_user_utterance(stripped)
    if classification in (
        BackchannelClassification.STOP_COMMAND,
        BackchannelClassification.CORRECTION,
    ):
        return False
    if is_backchannel(classification):
        return True
    if _PRESENCE_RE.match(stripped):
        return True
    from app.services.pipecat_voice.utterance_gate import is_filler_only

    if is_filler_only(stripped):
        return True
    try:
        from app.services.conversation_tier import _is_social_utterance

        return _is_social_utterance(stripped)
    except Exception:  # noqa: BLE001
        return False

# Interim text that is unambiguous enough to stop the bot before Flux finalizes.
_CLEAR_INTERRUPTIONS = frozenset(
    {
        BackchannelClassification.STOP_COMMAND,
        BackchannelClassification.CORRECTION,
        BackchannelClassification.NEW_QUESTION,
    }
)


@dataclass
class BackchannelDecision:
    """One classified turn-start decision, for logging / Phase 6 metrics."""

    classification: BackchannelClassification
    text: str
    bot_was_speaking: bool
    decision_latency_ms: float
    resolved_by_timeout: bool
    # Monotonic time of the opening start-of-turn proposal, so a timing sink
    # can measure the latency at the moment it stamps (Core V4).
    pending_started_at: float | None = None


ClassificationCallback = Callable[[BackchannelDecision], Awaitable[None] | None]


class BackchannelAwareUserTurnStartStrategy(ExternalUserTurnStartStrategy):
    """Delays interruption on backchannel-shaped speech overlapping agent audio."""

    def __init__(
        self,
        *,
        enable_interruptions: bool = True,
        grace_period_s: float = DEFAULT_GRACE_PERIOD_S,
        max_wordless_wait_s: float = MAX_WORDLESS_WAIT_WHILE_SPEAKING_S,
        on_classification: ClassificationCallback | None = None,
        gravitre_settings: Any | None = None,
        gravitre_org_id: str | None = None,
        gravitre_user_id: str | None = None,
        gravitre_conversation_id: str | None = None,
        voice_session: Any | None = None,
        **kwargs,
    ):
        super().__init__(enable_interruptions=enable_interruptions, **kwargs)
        self._grace_period_s = grace_period_s
        self._max_wordless_wait_s = max(grace_period_s, max_wordless_wait_s)
        self._on_classification = on_classification
        self._gravitre_settings = gravitre_settings
        self._gravitre_org_id = gravitre_org_id
        self._gravitre_user_id = gravitre_user_id
        self._gravitre_conversation_id = gravitre_conversation_id
        self._voice_session = voice_session

        self._turn_controller_v2 = ConversationalTurnControllerV2() if getattr(gravitre_settings, 'voice_conversational_turn_v2', False) else None
        self._bot_speaking = False
        self._pending = False
        self._buffer_text = ""
        self._pending_started_at = 0.0
        self._grace_task = None
        # The pending classification started while the brain was thinking
        # (generating, nothing playing) rather than while audio played.
        self._pending_thinking = False
        # A turn we opened without interruption and whose text we dropped:
        # later transcripts of the same utterance are dropped too while they
        # stay hold-worthy, so "you there?" never becomes a queued turn.
        self._held_turn = False
        self._held_text = ""
        self._held_thinking = False
        # voice_interrupt_intents_v1: the held utterance asked to silence
        # speech only ("stop talking, keep working").
        self._held_speech_stop = False
        # The held utterance paused the reply ("hold on"): later words resume
        # it, keep it paused, or become a turn of their own.
        self._held_pause = False
        # voice_explain_aside_v1: the held utterance asks to explain while the
        # work runs; its final words start the aside (or, if they turn out to
        # be something else, an ordinary turn).
        self._held_aside = False
        # The held aside began while the brain was thinking (nothing playing).
        self._held_aside_thinking = False
        # voice_interrupt_intents_v1: the held start had no words when its wait
        # ran out while work ran; the reply is silenced, the work goes on, and
        # the final words decide (bounded by WORDLESS_HOLD_MAX_S).
        self._held_wordless = False
        self._wordless_hold_task = None
        # The pending classification is being resolved by a final transcript.
        self._resolved_on_final = False
        # Speech began and its final words haven't come. When a typed line takes the turn meanwhile, those words get their own.
        self._speech_open = False
        self._speech_waiting = False
        # Latest interim text of the pending utterance (finals go to _buffer_text).
        self._interim_text = ""
        self._interim_at = 0.0
        # voice_session.filler_finals_dropped when the pending start opened.
        self._filler_drops_at_start = 0
        # voice_overlap_duck_v1: the client was told to duck the reply's audio
        # while this pending start is classified.
        self._ducked = False
        if voice_session is not None:
            # voice_onset_hold_v1: the hold gate reports when a hold ends.
            voice_session.onset_settled_handler = self._on_onset_settled

    def _onset_holding(self) -> bool:
        return bool(getattr(self._voice_session, "onset_hold_active", False))

    def _reply_playing(self) -> bool:
        """The reply is playing, or held on onset (its gap is not a real stop)."""
        return self._bot_speaking or self._onset_holding()

    def _on_onset_settled(self) -> None:
        if not self._bot_speaking and self._voice_session is not None:
            from app.services.pipecat_voice.voice_audio_origin import LISTENING

            self._voice_session.set_turn_state(LISTENING)

    async def _release_onset_hold(self) -> None:
        release = getattr(self._voice_session, "onset_release_handler", None)
        if callable(release) and self._onset_holding():
            try:
                await release("no_interruption")
            except Exception as exc:  # noqa: BLE001 - the gate's own timeout releases it
                logger.warning("voice_onset_hold_release_failed error=%s", exc)

    def _intents_enabled(self) -> bool:
        return bool(getattr(self._gravitre_settings, "voice_interrupt_intents_v1", False))

    async def cleanup(self):
        await self._cancel_grace_task()
        await self._cancel_wordless_hold()
        await super().cleanup()

    async def handle_user_turn_started(self):
        """A turn just opened (resolved by us or adopted elsewhere) - clear per-turn state."""
        if self._ducked:
            # Adopted elsewhere while ducked: never leave the reply ducked.
            await self._send_duck(False)
        await self._cancel_grace_task()
        self._pending = False
        self._buffer_text = ""
        await super().handle_user_turn_started()

    async def process_frame(self, frame: Frame) -> ProcessFrameResult:
        if isinstance(frame, BotStartedSpeakingFrame):
            self._bot_speaking = True
            if self._voice_session is not None:
                from app.services.pipecat_voice.voice_audio_origin import SPEAKING

                self._voice_session.set_turn_state(SPEAKING)
            return ProcessFrameResult.CONTINUE

        if isinstance(frame, BotStoppedSpeakingFrame):
            self._bot_speaking = False
            if self._onset_holding():
                # The output went quiet because the reply is held, not because
                # it ended; the hold gate restores LISTENING when it settles.
                return ProcessFrameResult.CONTINUE
            if self._voice_session is not None:
                from app.services.pipecat_voice.voice_audio_origin import LISTENING

                self._voice_session.set_turn_state(LISTENING)
            return ProcessFrameResult.CONTINUE

        if isinstance(frame, ProposedUserStoppedSpeakingFrame):
            note_stop = getattr(self._voice_session, "note_user_turn_stop", None)
            if callable(note_stop):
                note_stop()

        if isinstance(frame, ProposedUserStartedSpeakingFrame):
            self._speech_open, self._speech_waiting = True, False
            note_start = getattr(self._voice_session, "note_user_turn_start", None)
            if callable(note_start):
                note_start()
            from app.services.pipecat_voice.voice_audio_origin import (
                SPEAKING,
                WARMING,
                get_session_origin,
                get_turn_state,
                should_drop_barge_in_broadcast,
            )

            origin = get_session_origin(self._voice_session)
            warming = bool(getattr(self._voice_session, "tts_warming", False))
            turn_state = get_turn_state(self._voice_session)
            playing = self._reply_playing()
            if should_drop_barge_in_broadcast(
                origin=origin,
                turn_state=turn_state or (WARMING if warming else SPEAKING),
                bot_speaking=playing,
                tts_warming=warming,
                settings=self._gravitre_settings,
            ):
                # Probe/TTS echo during warmup or TTS: open the user turn for STT
                # without broadcasting InterruptionFrame.
                await self.trigger_user_turn_started(
                    enable_interruptions=False, enable_user_speaking_frames=True
                )
                return ProcessFrameResult.STOP
            if self._pending:
                # Already holding one open - don't restart the window.
                return ProcessFrameResult.STOP
            self._held_turn = False
            self._held_text = ""
            self._held_speech_stop = False
            self._held_pause = False
            self._held_aside = False
            self._held_wordless = False
            await self._cancel_wordless_hold()
            # The brain mid-turn with nothing playing is protected too: Pipecat
            # would otherwise cancel the in-flight request on any sound.
            thinking = not playing and self._assistant_thinking()
            if not playing and not thinking:
                # Nothing to protect; behave exactly like the stock strategy.
                return await super().process_frame(frame)
            await self._begin_pending_classification(thinking=thinking)
            return ProcessFrameResult.STOP

        if is_typed(frame):
            await self._take_typed_line(str(frame.text or ""))
            return ProcessFrameResult.CONTINUE

        if isinstance(frame, TranscriptionFrame):
            waiting, self._speech_open, self._speech_waiting = self._speech_waiting, False, False
            if waiting and not self._pending:
                await self._take_words_that_waited(str(frame.text or ""))
                return ProcessFrameResult.CONTINUE

        if isinstance(frame, TranscriptionFrame) and self._held_turn and not self._pending:
            # The aggregator has already appended this text; drop it again
            # while the held utterance is still only filler / small talk, so
            # "you there?" never becomes a queued turn of its own.
            self._held_text = f"{self._held_text} {frame.text}".strip()
            if self._held_wordless:
                await self._finish_wordless_hold()
                return ProcessFrameResult.CONTINUE
            if self._held_aside:
                await self._finish_held_aside(str(frame.text or "").strip() or self._held_text)
                return ProcessFrameResult.CONTINUE
            if self._held_pause:
                await self._continue_held_pause(str(frame.text or "").strip())
                return ProcessFrameResult.CONTINUE
            if self._held_speech_stop:
                # A silenced reply's work keeps running only while the words
                # still ask for silence alone. "...and cancel it" (or any real
                # request) turns into an ordinary interruption after all.
                if classify_interrupt_intent(self._held_text) in (
                    InterruptIntent.SPEECH_STOP,
                    InterruptIntent.BACKCHANNEL,
                ):
                    await self.trigger_reset_aggregation()
                else:
                    self._held_turn = False
                    self._held_speech_stop = False
                    logger.info(
                        "voice_turn_taking_speech_stop_escalated chars=%s", len(self._held_text)
                    )
                    await self.broadcast_frame(InterruptionFrame)
                return ProcessFrameResult.CONTINUE
            still_hold = (
                is_hold_while_thinking(self._held_text)
                if self._held_thinking
                else is_backchannel(classify_user_utterance(self._held_text))
                or self._is_bot_echo(self._held_text)
                or (
                    self._intents_enabled()
                    and classify_interrupt_intent(self._held_text) is InterruptIntent.BACKCHANNEL
                )
            )
            if still_hold:
                await self.trigger_reset_aggregation()
            elif self._held_thinking and await self._try_start_aside(self._held_text):
                # "What does that mean?" while the work runs: answered as an
                # aside, the work goes on, and the words never queue a turn.
                self._held_turn = False
                self._held_thinking = False
                await self.trigger_reset_aggregation()
            else:
                self._held_turn = False
                if self._held_thinking:
                    # The hold was decided before these words arrived (often on
                    # a wordless start whose grace window ran out: Flux sends
                    # the words only at EndOfTurn). They are a stop, correction
                    # or request after all, so they stay in the aggregation and
                    # become the next turn. Recorded so a turn waiting on the
                    # user (the confirmation hold in cognitive_llm) yields to
                    # it instead of going ahead. No interruption is broadcast
                    # here: queued behind this transcript it would reach the
                    # LLM after the new turn's context and flush it.
                    self._held_thinking = False
                    self._cancel_work_they_stopped(self._held_text)
                    note = getattr(self._voice_session, "note_held_speech_escalated", None)
                    if callable(note):
                        note()
                    logger.info(
                        "voice_turn_taking_thinking_hold_escalated chars=%s", len(self._held_text)
                    )
            return ProcessFrameResult.CONTINUE

        if isinstance(frame, TranscriptionFrame) and self._pending:
            self._buffer_text = f"{self._buffer_text} {frame.text}".strip()
            classification = classify_user_utterance(self._buffer_text)
            # Resolve as soon as we have a CONFIDENT read - a real
            # classification (not the "no text yet" empty-string fallback).
            if self._buffer_text:
                self._resolved_on_final = True
                try:
                    await self._resolve(classification, resolved_by_timeout=False)
                finally:
                    self._resolved_on_final = False
            return ProcessFrameResult.CONTINUE

        if isinstance(frame, InterimTranscriptionFrame) and self._pending:
            # Interim text is unstable, so it never decides "backchannel". It
            # can decide "real interruption" though: Flux only finalizes at end
            # of turn, so waiting for the final kept the bot talking over a
            # new request for the whole grace window.
            interim = f"{self._buffer_text} {frame.text}".strip()
            # V2 is the single classification authority when enabled.
            # With the flag off, retain the existing legacy decision path.
            decision = (
                self._turn_controller_v2.decide(
                    interim,
                    bot_speaking=self._reply_playing(),
                    assistant_thinking=self._pending_thinking,
                    final=False,
                    expects_answer=bool(
                        self._voice_session is not None
                        and self._voice_session.expects_answer()
                    ),
                )
                if self._turn_controller_v2 is not None and interim
                else None
            )
            interim_class = (
                decision.classification
                if decision is not None
                else classify_user_utterance(interim)
            )
            if decision is not None and decision.action is TurnAction.WAIT:
                # Only new words extend the semantic continuation window.
                # Repeated STT interim frames must not keep an unfinished
                # utterance waiting forever or delay interruption handling.
                if interim != self._interim_text:
                    self._interim_at = time.monotonic()
                self._interim_text = interim
                return ProcessFrameResult.CONTINUE
            if self._is_bot_echo(interim):
                # voice_onset_hold_v1: the mic heard the reply itself.
                await self._release_onset_hold()
                return ProcessFrameResult.CONTINUE
            if interim and is_backchannel(interim_class) and self._onset_holding():
                # voice_onset_hold_v1: the first words read as "uh-huh". The
                # hold is only a pause, so resume the reply now instead of at
                # the final transcript. Nothing is decided: the classification
                # stays open, and words that turn into an interruption still
                # cut the reply as they would with no hold at all.
                await self._release_onset_hold()
            if self._intents_enabled() and interim:
                if interim != self._interim_text:
                    self._interim_at = time.monotonic()
                self._interim_text = interim
                if (
                    (decision is not None and decision.action is TurnAction.SPEECH_ONLY_STOP)
                    or (decision is None and classify_interrupt_intent(interim) is InterruptIntent.SPEECH_STOP)
                ):
                    # "stop talking" is unambiguous: silence now, keep the work.
                    self._buffer_text = interim
                    await self._resolve(interim_class, resolved_by_timeout=False)
                    return ProcessFrameResult.CONTINUE
                if could_become_speech_stop(interim):
                    # "stop" may still become "stop talking, keep working";
                    # cancelling the work on the first word would be wrong.
                    return ProcessFrameResult.CONTINUE
            if interim and (
                interim_class in _CLEAR_INTERRUPTIONS
                or (not is_backchannel(interim_class) and len(interim.split()) > 3)
            ):
                self._buffer_text = interim
                await self._resolve(interim_class, resolved_by_timeout=False)
            return ProcessFrameResult.CONTINUE

        if isinstance(frame, ProposedUserStoppedSpeakingFrame) and self._pending:
            # The utterance is definitely over. Force a decision now with
            # whatever transcript we have rather than waiting out the full
            # grace window - short backchannel utterances end fast, and this
            # keeps the common case snappy.
            classification = self._classify_pending_turn(self._buffer_text, final=True)
            await self._resolve(classification, resolved_by_timeout=False)
            return ProcessFrameResult.CONTINUE

        if isinstance(frame, UserStartedSpeakingFrame):
            from app.services.pipecat_voice.voice_audio_origin import (
                SPEAKING,
                WARMING,
                get_session_origin,
                get_turn_state,
                should_drop_barge_in_broadcast,
            )

            origin = get_session_origin(self._voice_session)
            warming = bool(getattr(self._voice_session, "tts_warming", False))
            if should_drop_barge_in_broadcast(
                origin=origin,
                turn_state=get_turn_state(self._voice_session) or (WARMING if warming else SPEAKING),
                bot_speaking=self._reply_playing(),
                tts_warming=warming,
                settings=self._gravitre_settings,
            ):
                await self.trigger_user_turn_started(
                    enable_interruptions=False, enable_user_speaking_frames=True
                )
                return ProcessFrameResult.STOP
            return await super().process_frame(frame)

        return ProcessFrameResult.CONTINUE

    async def _take_typed_line(self, text: str) -> None:
        """A typed line is a question, whole when it arrives: never a murmur, an echo, or part of what is being said.

        Two sent together arrive after both of their turn signals, so the second finds no turn open and gets its own.
        """
        self._held_turn = self._held_wordless = self._held_aside = self._held_pause = self._held_speech_stop = False
        self._held_text = ""
        typed = getattr(self._voice_session, "typed_lines", None)
        if isinstance(typed, list):
            typed.append(text.strip())  # So the brain doesn't take their words for the bot's own voice.
        await self._cancel_wordless_hold()
        self._speech_waiting = self._speech_open
        await self.trigger_user_turn_started(enable_interruptions=False, enable_user_speaking_frames=False)

    async def _take_words_that_waited(self, text: str) -> None:
        """What was being said when a typed line was answered: its own turn now, never glued to the next question."""
        expects_answer = bool(self._voice_session is not None and self._voice_session.expects_answer())
        if self._is_bot_echo(text) or (not expects_answer and is_backchannel(classify_user_utterance(text))):
            await self.trigger_reset_aggregation()
            return
        if self._assistant_thinking():
            self._cancel_work_they_stopped(text)
        await self.trigger_user_turn_started(enable_interruptions=False, enable_user_speaking_frames=False)

    def _cancel_work_they_stopped(self, text: str) -> None:
        """The stop must not wait behind the work it stops: the running turn's token is cancelled now, before this
        transcript is queued, so a write of that work still on its way to the provider is refused and the turn ends at
        once. A new request leaves the work running."""
        intent = classify_interrupt_intent(text)
        cancel_work = getattr(self._voice_session, "cancel_turn_work", None)
        if intent in _CANCELS_RUNNING_WORK and callable(cancel_work):
            cancel_work(f"held_{intent.value}")

    def _is_bot_echo(self, text: str) -> bool:
        probe = getattr(self._voice_session, "is_echo_of_bot", None)
        if probe is None or not text:
            return False
        try:
            return bool(probe(text))
        except Exception:  # noqa: BLE001
            return False

    def _aside_applies(self, text: str) -> bool:
        probe = getattr(self._voice_session, "explain_aside_applies", None)
        try:
            return bool(self._intents_enabled() and callable(probe) and probe(text))
        except Exception:  # noqa: BLE001 - an ordinary turn instead
            return False

    async def _try_start_aside(self, text: str) -> bool:
        """Start the explain aside for ``text`` when it applies. False: nothing started."""
        if not text or not self._aside_applies(text):
            return False
        start = getattr(self._voice_session, "start_explain_aside", None)
        started = bool(callable(start) and start(text))
        if started:
            logger.info("voice_turn_taking_explain_aside chars=%s", len(text))
        return started

    async def _finish_held_aside(self, final_text: str) -> None:
        """The held aside's final words arrived: start the aside, or let them be a turn."""
        thinking = self._held_aside_thinking
        self._held_turn = False
        self._held_aside = False
        self._held_aside_thinking = False
        if await self._try_start_aside(final_text):
            await self.trigger_reset_aggregation()
            return
        # Something else after all ("what does that mean, actually cancel
        # it"): the words stay in the aggregation and become the next turn.
        logger.info("voice_turn_taking_explain_aside_escalated chars=%s", len(final_text))
        if thinking:
            # As for any held-while-thinking utterance: no interruption
            # broadcast (it would flush the queued turn), but a stop or
            # correction cancels the running work now.
            intent = classify_interrupt_intent(final_text)
            if intent in _CANCELS_RUNNING_WORK:
                cancel_work = getattr(self._voice_session, "cancel_turn_work", None)
                if callable(cancel_work):
                    cancel_work(f"held_{intent.value}")
            note = getattr(self._voice_session, "note_held_speech_escalated", None)
            if callable(note):
                note()
            return
        # The reply was silenced for the aside: now it is a real interruption.
        await self.broadcast_frame(InterruptionFrame)

    async def _hold_wordless_start(self, decision_latency_ms: float) -> bool:
        """A wordless start ran out its wait while a turn's work runs: silence, don't cancel.

        Flux sends the words only at EndOfTurn, so "why is it taking so long"
        had no text when the wait ran out and was taken for an interruption,
        which cancelled the running task. The reply is silenced now, as fast
        as that interruption stopped it, and the work keeps running until the
        final words decide (``_finish_wordless_hold``). False: nothing held.
        """
        if not self._intents_enabled() or not getattr(self._voice_session, "work_active", False):
            return False
        if not await self._silence_reply(notice=False):
            return False
        logger.info(
            "voice_turn_taking_wordless_hold decision_latency_ms=%.1f bot_speaking=%s",
            decision_latency_ms,
            self._bot_speaking,
        )
        await self.trigger_user_turn_started(
            enable_interruptions=False, enable_user_speaking_frames=False
        )
        self._held_turn = True
        self._held_text = ""
        self._held_thinking = False
        self._held_wordless = True
        await self._cancel_wordless_hold()
        self._wordless_hold_task = self.create_task(
            self._wordless_hold_timeout(), f"{self}::wordless_hold"
        )
        return True

    async def _wordless_hold_timeout(self) -> None:
        try:
            await asyncio.sleep(WORDLESS_HOLD_MAX_S)
        except asyncio.CancelledError:
            return
        self._wordless_hold_task = None
        if not self._held_wordless:
            return
        # No words ever came: what a wordless start always was, an interruption.
        self._held_wordless = False
        self._held_turn = False
        logger.info("voice_turn_taking_wordless_hold_expired")
        await self.broadcast_frame(InterruptionFrame)

    async def _cancel_wordless_hold(self) -> None:
        task, self._wordless_hold_task = self._wordless_hold_task, None
        if task is not None and task is not asyncio.current_task():
            await self.cancel_task(task)

    async def _finish_wordless_hold(self) -> None:
        """The wordless start's final words arrived: decide what they are."""
        self._held_wordless = False
        await self._cancel_wordless_hold()
        text = self._held_text
        if await self._try_start_aside(text):
            # "Why is it taking so long?": answered as an aside, the work goes on.
            self._held_turn = False
            await self.trigger_reset_aggregation()
            return
        intent = classify_interrupt_intent(text)
        if intent is InterruptIntent.SPEECH_STOP:
            # "Stop talking": already silent, and the work goes on.
            self._held_speech_stop = True
            await self.trigger_reset_aggregation()
            return
        if (
            intent is InterruptIntent.BACKCHANNEL
            or is_backchannel(classify_user_utterance(text))
            or self._is_bot_echo(text)
        ):
            # "Mm-hmm": nothing was asked. The work goes on and its result is
            # spoken when it is ready; the words never become a turn.
            await self.trigger_reset_aggregation()
            return
        # A stop, cancel, correction or new request: today's interruption,
        # decided on the words. The words stay in the aggregation as the turn.
        self._held_turn = False
        if intent in _CANCELS_RUNNING_WORK:
            cancel_work = getattr(self._voice_session, "cancel_turn_work", None)
            if callable(cancel_work):
                cancel_work(f"held_{intent.value}")
        logger.info(
            "voice_turn_taking_wordless_hold_escalated chars=%s intent=%s", len(text), intent.value
        )
        await self.broadcast_frame(InterruptionFrame)

    async def _pause_reply(self) -> bool:
        handler = getattr(self._voice_session, "pause_handler", None)
        if not callable(handler):
            return False
        try:
            return bool(await handler())
        except Exception as exc:  # noqa: BLE001 - fall back to an ordinary interruption
            logger.warning("voice_turn_taking_pause_failed error=%s", exc)
            return False

    async def _try_resume(self, text: str) -> bool:
        """Resume a paused reply on "go on" / "continue". False: nothing was paused."""
        if getattr(self._voice_session, "paused_reply", None) is None or not is_resume_request(text):
            return False
        handler = getattr(self._voice_session, "resume_handler", None)
        if not callable(handler):
            return False
        try:
            resumed = bool(await handler())
        except Exception as exc:  # noqa: BLE001 - the words become an ordinary turn
            logger.warning("voice_turn_taking_resume_failed error=%s", exc)
            return False
        if resumed:
            logger.info("voice_turn_taking_resume chars=%s", len(text))
        return resumed

    async def _continue_held_pause(self, words: str) -> None:
        """Words after "hold on": resume, stay paused, explain aside, or a turn of their own."""
        if await self._try_resume(words):
            self._held_turn = False
            self._held_pause = False
            await self.trigger_reset_aggregation()
            return
        intent = classify_interrupt_intent(words) if words else InterruptIntent.BACKCHANNEL
        if intent in (InterruptIntent.PAUSE, InterruptIntent.BACKCHANNEL):
            await self.trigger_reset_aggregation()
            return
        if intent is InterruptIntent.EXPLAIN and await self._try_start_aside(words):
            # "Why?" while paused is answered; the pause (and its held writes) stays.
            await self.trigger_reset_aggregation()
            return
        self._held_turn = False
        self._held_pause = False
        if intent in _CANCELS_RUNNING_WORK:
            cancel_work = getattr(self._voice_session, "cancel_turn_work", None)
            if callable(cancel_work):
                cancel_work(f"paused_{intent.value}")
        logger.info("voice_turn_taking_pause_escalated chars=%s intent=%s", len(words), intent.value)
        await self.broadcast_frame(InterruptionFrame)

    async def _silence_reply(self, *, notice: bool = True) -> bool:
        """Ask the interrupt reporter to silence the current reply. False: nothing silenced."""
        handler = getattr(self._voice_session, "speech_stop_handler", None)
        if not notice:
            # An aside follows at once: no "I'll stop talking" note.
            handler = getattr(self._voice_session, "speech_aside_handler", None) or handler
        if not callable(handler):
            return False
        try:
            return bool(await handler())
        except Exception as exc:  # noqa: BLE001 - fall back to an ordinary interruption
            logger.warning("voice_turn_taking_speech_stop_failed error=%s", exc)
            return False

    def _filler_drop_count(self) -> int:
        try:
            return int(getattr(self._voice_session, "filler_finals_dropped", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def _only_filler_heard(self) -> bool:
        """The held utterance's only final was filler the utterance gate dropped.

        The gate sits before this strategy, so "Mm-hmm." never arrives as text:
        without this, the start resolved with no words at all and counted as
        an interruption.
        """
        return (
            not self._buffer_text
            and not self._interim_text
            and self._filler_drop_count() > self._filler_drops_at_start
        )

    def _assistant_thinking(self) -> bool:
        return bool(getattr(self._voice_session, "assistant_generating", False))

    async def _send_duck(self, ducked: bool) -> None:
        """voice_overlap_duck_v1: tell the client to duck / restore the reply's audio."""
        self._ducked = ducked
        handler = getattr(self._voice_session, "speech_duck_handler", None)
        if not callable(handler):
            return
        try:
            await handler(ducked)
        except Exception as exc:  # noqa: BLE001 - ducking is cosmetic; never block the turn
            logger.warning("voice_turn_taking_duck_failed ducked=%s error=%s", ducked, exc)

    async def trigger_user_turn_started(
        self,
        *,
        enable_interruptions: bool | None = None,
        enable_user_speaking_frames: bool | None = None,
    ):
        interrupts = (
            self._enable_interruptions if enable_interruptions is None else enable_interruptions
        )
        if not interrupts:
            # voice_onset_hold_v1: not an interruption, so the held reply goes on.
            await self._release_onset_hold()
        if self._ducked:
            if interrupts:
                # speech.interrupted cuts the reply and resets the client's gain.
                self._ducked = False
            else:
                # Backchannel, echo, speech-hold: the reply goes on at full level.
                await self._send_duck(False)
        await super().trigger_user_turn_started(
            enable_interruptions=enable_interruptions,
            enable_user_speaking_frames=enable_user_speaking_frames,
        )

    async def _begin_pending_classification(self, *, thinking: bool = False):
        self._pending = True
        self._pending_thinking = thinking
        self._buffer_text = ""
        self._interim_text = ""
        self._filler_drops_at_start = self._filler_drop_count()
        self._pending_started_at = time.monotonic()
        if (
            self._reply_playing()
            and not self._ducked
            and getattr(self._gravitre_settings, "voice_overlap_duck_v1", False) is True
        ):
            # Lower the reply while the overlap is classified instead of
            # playing it at full level for the whole wordless wait.
            await self._send_duck(True)
        await self._cancel_grace_task()
        self._grace_task = self.create_task(
            self._grace_timeout_handler(), f"{self}::backchannel_grace_window"
        )

    def _classify_pending_turn(self, text: str, *, final: bool = False) -> BackchannelClassification:
        """Use V2 consistently at turn-end and timeout; legacy stays flag-gated."""
        if self._turn_controller_v2 is None or not text:
            return classify_user_utterance(text)
        return self._turn_controller_v2.decide(
            text,
            bot_speaking=self._reply_playing(),
            assistant_thinking=self._pending_thinking,
            final=final,
            expects_answer=bool(
                self._voice_session is not None
                and self._voice_session.expects_answer()
            ),
        ).classification

    async def _grace_timeout_handler(self):
        try:
            await asyncio.sleep(self._grace_period_s)
            while (
                self._pending
                and (self._bot_speaking or self._pending_thinking)
                and (
                    (self._bot_speaking and not self._buffer_text)
                    or (
                        self._intents_enabled()
                        and not self._buffer_text
                        and could_become_speech_stop(self._interim_text)
                    )
                    or (
                        self._turn_controller_v2 is not None
                        and self._turn_controller_v2.hold_incomplete_interim(
                            self._interim_text,
                            elapsed_s=time.monotonic() - self._pending_started_at,
                            max_wait_s=self._max_wordless_wait_s,
                            since_last_word_s=(
                                time.monotonic() - self._interim_at
                                if self._interim_at > 0
                                else None
                            ),
                        )
                    )
                )
                and not self._bare_stop_settled()
                and time.monotonic() - self._pending_started_at < self._max_wordless_wait_s
            ):
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            return
        if self._pending:
            # Timed out without a confident classification. Safe default:
            # treat as a real interruption, never suppress on ambiguity.
            if (
                (self._intents_enabled() or self._turn_controller_v2 is not None)
                and not self._buffer_text
                and self._interim_text
            ):
                # Preserve the partial transcript after a bounded semantic
                # wait. Without this, V2's WAIT decision could expire into
                # an empty interruption, losing the user's actual words.
                self._buffer_text = self._interim_text
            classification = self._classify_pending_turn(self._buffer_text, final=False)
            await self._resolve(classification, resolved_by_timeout=True)

    def _bare_stop_settled(self) -> bool:
        """Interim "stop" / "no" with no next word for a moment: decide on it (IT-5).

        It may still become "stop talking"; waiting the whole wordless window
        for that kept the reply playing for up to 1.8 s after a plain "stop".
        """
        return bool(
            self._intents_enabled()
            and not self._buffer_text
            and self._interim_text
            and could_become_speech_stop(self._interim_text)
            and time.monotonic() - self._interim_at >= SPEECH_STOP_CONTINUATION_WAIT_S
        )

    async def _cancel_grace_task(self):
        if self._grace_task is not None:
            task, self._grace_task = self._grace_task, None
            await self.cancel_task(task)

    async def _resolve(
        self, classification: BackchannelClassification, *, resolved_by_timeout: bool
    ):
        if not self._pending:
            return
        self._pending = False
        # Read this turn's opening time before any await: a proposal handled
        # in between starts a new pending turn and overwrites it (Core V4 re-review).
        pending_started_at = self._pending_started_at
        await self._cancel_grace_task()

        decision_latency_ms = (time.monotonic() - pending_started_at) * 1000.0
        if self._intents_enabled() and self._buffer_text:
            if await self._try_resume(self._buffer_text):
                # "Go on" after "hold on": the reply resumes; the words are no turn.
                await self.trigger_user_turn_started(
                    enable_interruptions=False, enable_user_speaking_frames=False
                )
                await self.trigger_reset_aggregation()
                return
            pause_text = self._buffer_text
            if classify_interrupt_intent(pause_text) is InterruptIntent.PAUSE and await self._pause_reply():
                # "Hold on": speech stops, the work and the request are kept,
                # and an unsent write waits for "go on" (voice_pause_gate).
                logger.info(
                    "voice_turn_taking_pause chars=%s decision_latency_ms=%.1f",
                    len(self._buffer_text),
                    decision_latency_ms,
                )
                await self.trigger_user_turn_started(
                    enable_interruptions=False, enable_user_speaking_frames=False
                )
                await self.trigger_reset_aggregation()
                self._held_turn = True
                self._held_text = pause_text
                self._held_thinking = False
                self._held_pause = True
                return
        if self._pending_thinking and is_hold_while_thinking(self._buffer_text):
            # Nothing is playing and the brain is mid-turn: a cough, "hmm" or
            # "you there?" must not cancel the request. Open the turn without
            # interrupting and drop its text (the deep/medium acknowledgement
            # already told the user we are working on it).
            logger.info(
                "voice_turn_taking_thinking_hold chars=%s decision_latency_ms=%.1f resolved_by_timeout=%s",
                len(self._buffer_text),
                decision_latency_ms,
                resolved_by_timeout,
            )
            await self.trigger_user_turn_started(
                enable_interruptions=False, enable_user_speaking_frames=False
            )
            if self._buffer_text:
                await self.trigger_reset_aggregation()
            # Held even when no words arrived yet (the grace window ran out on
            # a wordless start; Flux sends the words only at EndOfTurn): the
            # utterance's transcript is still checked when it lands: filler is
            # dropped, and a stop / correction / request is kept as the next
            # turn and recorded as an escalation (see the held-turn branch).
            self._held_turn = True
            self._held_text = self._buffer_text
            self._held_thinking = True
            return
        if self._buffer_text and self._is_bot_echo(self._buffer_text):
            # The mic heard the bot's own voice. Not the user: keep talking
            # and drop the text so it never becomes a turn of its own.
            logger.info(
                "voice_turn_taking_echo_ignored chars=%s decision_latency_ms=%.1f",
                len(self._buffer_text),
                decision_latency_ms,
            )
            await self.trigger_user_turn_started(
                enable_interruptions=False, enable_user_speaking_frames=False
            )
            await self.trigger_reset_aggregation()
            self._held_turn = True
            self._held_text = self._buffer_text
            self._held_thinking = False
            return
        if self._buffer_text and self._aside_applies(self._buffer_text):
            # Kept before opening the turn: that clears the buffer, and the
            # aside then started on "" and escalated to an interruption that
            # cancelled the running task (bench S13b/S14).
            aside_text = self._buffer_text
            # voice_explain_aside_v1: "what does that mean?" while the work
            # runs. Silence what is playing (the work keeps going) and open the
            # user turn without an interruption. On a final transcript the
            # aside starts now; on interim words it starts on the final.
            logger.info(
                "voice_turn_taking_explain_aside_hold chars=%s decision_latency_ms=%.1f on_final=%s",
                len(self._buffer_text),
                decision_latency_ms,
                self._resolved_on_final,
            )
            if self._bot_speaking:
                await self._silence_reply(notice=False)
            await self.trigger_user_turn_started(
                enable_interruptions=False, enable_user_speaking_frames=False
            )
            if self._resolved_on_final:
                if await self._try_start_aside(aside_text):
                    await self.trigger_reset_aggregation()
                    return
                logger.info("voice_turn_taking_explain_aside_escalated chars=%s", len(aside_text))
                if self._bot_speaking or not self._pending_thinking:
                    await self.broadcast_frame(InterruptionFrame)
                return
            await self.trigger_reset_aggregation()
            self._held_turn = True
            self._held_text = aside_text
            self._held_thinking = False
            self._held_aside = True
            self._held_aside_thinking = not self._bot_speaking
            return
        backchannel = is_backchannel(classification)
        if (
            not backchannel
            and self._intents_enabled()
            and classify_interrupt_intent(self._buffer_text) is InterruptIntent.BACKCHANNEL
        ):
            # "mm-hmm" (normalized "mm hmm") is outside the closed set above.
            backchannel = True
            classification = BackchannelClassification.BACKCHANNEL
        if backchannel and self._voice_session is not None and self._voice_session.expects_answer():
            # The bot just asked something; "yes" / "sure" is the answer.
            backchannel = False
            classification = BackchannelClassification.INTERRUPTION
        if not backchannel and self._only_filler_heard():
            # "Mm-hmm." while the bot talks: the gate dropped it as filler, so
            # nothing was asked. Keep talking; it never becomes a turn.
            backchannel = True
            classification = BackchannelClassification.BACKCHANNEL

        logger.info(
            "voice_turn_taking_classification classification=%s backchannel=%s "
            "chars=%s decision_latency_ms=%.1f resolved_by_timeout=%s",
            classification.value,
            backchannel,
            len(self._buffer_text),
            decision_latency_ms,
            resolved_by_timeout,
        )

        from app.services.pipecat_voice.voice_audio_origin import (
            SPEAKING,
            get_session_origin,
            should_suppress_interrupt,
        )

        if should_suppress_interrupt(
            origin=get_session_origin(self._voice_session),
            turn_state=SPEAKING,
            settings=self._gravitre_settings,
        ):
            await self.trigger_user_turn_started(
                enable_interruptions=False, enable_user_speaking_frames=False
            )
            return

        if (
            not backchannel
            and self._intents_enabled()
            and classify_interrupt_intent(self._buffer_text) is InterruptIntent.SPEECH_STOP
            and await self._silence_reply()
        ):
            # "Stop talking (, keep working)": silence the reply, never cancel
            # the work. No interruption goes upstream, so the brain's turn and
            # its authorized tools keep running, and the words never become a
            # turn of their own.
            logger.info(
                "voice_turn_taking_speech_stop chars=%s decision_latency_ms=%.1f",
                len(self._buffer_text),
                decision_latency_ms,
            )
            await self.trigger_user_turn_started(
                enable_interruptions=False, enable_user_speaking_frames=False
            )
            await self.trigger_reset_aggregation()
            self._held_turn = True
            self._held_text = self._buffer_text
            self._held_thinking = False
            self._held_speech_stop = True
            return

        if backchannel:
            # Open the turn silently: no UserStartedSpeakingFrame, no
            # interruption. Then drop the buffered text from the LLM context
            # so "uh-huh" never becomes a fake user message that could kick
            # off an unwanted LLM turn while the agent is still talking.
            await self.trigger_user_turn_started(
                enable_interruptions=False, enable_user_speaking_frames=False
            )
            await self.trigger_reset_aggregation()
            self._held_turn = True
            self._held_text = self._buffer_text
            self._held_thinking = False
        else:
            if (
                resolved_by_timeout
                and not self._buffer_text
                and await self._hold_wordless_start(decision_latency_ms)
            ):
                return
            await self.trigger_user_turn_started(
                enable_interruptions=self._enable_interruptions,
                enable_user_speaking_frames=True,
            )

        if self._on_classification is not None:
            decision = BackchannelDecision(
                classification=classification,
                text=self._buffer_text,
                bot_was_speaking=True,
                decision_latency_ms=decision_latency_ms,
                resolved_by_timeout=resolved_by_timeout,
                pending_started_at=pending_started_at,
            )
            result = self._on_classification(decision)
            if result is not None:
                await result
        try:
            from app.services.voice_interrupt_outcome import record_interrupt_outcome

            settings = getattr(self, "_gravitre_settings", None)
            org_id = str(getattr(self, "_gravitre_org_id", "") or "")
            user_id = getattr(self, "_gravitre_user_id", None)
            conversation_id = getattr(self, "_gravitre_conversation_id", None)
            if settings is not None and org_id:
                # Audit write in a worker thread, not awaited: it is a blocking
                # Supabase insert and this runs while the bot is mid-sentence.
                asyncio.get_running_loop().run_in_executor(
                    None,
                    functools.partial(
                        record_interrupt_outcome,
                        settings,
                        org_id=org_id,
                        user_id=str(user_id) if user_id else None,
                        conversation_id=str(conversation_id) if conversation_id else None,
                        classification=classification,
                        text=self._buffer_text,
                        decision_latency_ms=decision_latency_ms,
                        resolved_by_timeout=resolved_by_timeout,
                    ),
                )
        except Exception:  # noqa: BLE001
            pass
