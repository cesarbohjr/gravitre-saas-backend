"""P3 — PCM origin and turn-state so probe audio is not treated as user barge-in."""
from __future__ import annotations

import re
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

ORIGINS = frozenset({"user_mic", "probe_pcm", "tts_echo"})
TURN_STATES = frozenset({"listening", "committing_utterance", "speaking", "warming"})
WARMING = "warming"

USER_MIC = "user_mic"
PROBE_PCM = "probe_pcm"
TTS_ECHO = "tts_echo"

LISTENING = "listening"
COMMITTING = "committing_utterance"
SPEAKING = "speaking"

# The bot's own voice coming back through a phone or laptop speaker is
# transcribed like speech. Text the bot said this recently is compared with
# what the mic heard so the echo is not taken for the user cutting in.
ECHO_WINDOW_S = 15.0
_ECHO_MIN_OVERLAP = 0.6
# A two-word reply ("which pages", "the first") can reuse the bot's words on
# purpose, so it takes three words before a phrase can count as echo.
_ECHO_MIN_WORDS = 3


def _speech_words(text: str) -> list[str]:
    return re.sub(r"[^\w\s']", " ", (text or "").casefold()).split()


def is_echo_of(
    heard: str,
    spoken: list[str],
    *,
    min_words: int = _ECHO_MIN_WORDS,
    min_overlap: float = _ECHO_MIN_OVERLAP,
) -> bool:
    """True when ``heard`` is mostly a replay of the bot's recent ``spoken`` text."""
    words = _speech_words(heard)
    if len(words) < max(_ECHO_MIN_WORDS, min_words):
        return False
    # An explicit user correction must not be suppressed merely because it
    # repeats the assistant's words.
    if words[0] in {"actually", "no", "stop", "wait", "instead", "but"}:
        return False
    # A real echo reproduces a contiguous excerpt from one assistant segment;
    # unordered bigrams across segments cause false suppression.
    for segment in spoken:
        bot_words = _speech_words(segment)
        if len(bot_words) < 3:
            continue
        for start in range(len(bot_words)):
            matched = 0
            for left, right in zip(words, bot_words[start:]):
                if left != right:
                    break
                matched += 1
            if matched >= 3 and matched / len(words) >= max(min_overlap, 0.8):
                return True
    return False

_current_origin: ContextVar[str] = ContextVar("gravitre_audio_origin", default=USER_MIC)
_current_turn_state: ContextVar[str] = ContextVar("gravitre_turn_state", default=LISTENING)


@dataclass(frozen=True)
class ReplyRecoveryRecord:
    reply_id: int
    text: str
    completed_at: float


@dataclass
class VoicePipelineSession:
    """Process-shared origin/turn state for one Pipecat websocket.

    ContextVars do not survive Pipecat processor task hops. Every processor
    on this session must read/write this object, not the ContextVar.
    """

    origin: str = USER_MIC
    turn_state: str = LISTENING
    # Identifies this connection. Stop markers it arms carry it, so releasing
    # them (barge-in settled, socket closed) never clears a marker that a newer
    # connection on the same conversation armed.
    connection_token: str = field(default_factory=lambda: uuid.uuid4().hex)
    # Set when a newer connection took over this conversation: this one's
    # output is obsolete and is not delivered. Uncommitted work is fenced;
    # an already-dispatched effect can still settle for the new owner to read.
    superseded: bool = False
    # False once the client socket disconnected (the work may still be running).
    client_connected: bool = True
    # Approval contract (approval_expectation): the staged write waiting on a
    # go-ahead (PendingApproval or None), the version of it that was read back
    # on THIS connection, and the reply that read it. A "yes" approves only the
    # version read back here; answer expectation comes from this, not from
    # how the last sentence ends.
    pending_approval: Any = None
    approval_read_back_id: str | None = None
    approval_readback_reply_id: int | None = None
    # voice_pause_gate: "hold on" paused this reply ({"reply_id", "heard_chars"}),
    # and the reporter / brain handlers that pause and resume it.
    paused_reply: Any = None
    pause_handler: Any = None
    resume_handler: Any = None
    tts_warming: bool = False
    # Zero-arg callable set by the interrupt reporter: True once the bot has
    # spoken a question that is still waiting for the user's answer. A short
    # "yes"/"sure" then is that answer, not a backchannel to ignore.
    answer_expected: Any = None
    # (monotonic time, text) of what the bot recently said, newest last.
    recent_bot_speech: list[tuple[float, str]] = field(default_factory=list)
    typed_lines: list[str] = field(default_factory=list)  # Typed, and not yet taken up by a turn.
    # Increases once per answered user turn. Outbound audio and the
    # interruption event carry it, so the browser can drop the cancelled
    # reply's late frames by identity instead of by a timer.
    reply_id: int = 0
    recovery_record: ReplyRecoveryRecord | None = None
    recovery_settled: bool = False
    recovery_pcm_seen: bool = False
    recovery_attempted: bool = False
    recovery_retired_contexts: set[str] = field(default_factory=set)

    def remember_completed_reply(self, reply_id: int, text: str) -> None:
        if (type(reply_id) is int and reply_id == self.reply_id
                and not self.reply_audio_suppressed(reply_id)
                and self.client_connected and 0 < len(text.strip()) <= 8192):
            self.recovery_record = ReplyRecoveryRecord(reply_id, text, time.monotonic())

    def recovery_dispatch_allowed(self, reply_id: int) -> bool:
        return (self.recovery_attempted and reply_id == self.reply_id
                and self.client_connected and not self.reply_audio_suppressed(reply_id)
                and not self.user_speaking and not self.work_active)

    def reserve_reply_recovery(self, reply_id: int, connection_token: str) -> str | None:
        record = self.recovery_record
        if (record is None or type(reply_id) is not int
                or reply_id != record.reply_id or reply_id != self.reply_id
                or connection_token != self.connection_token
                or not self.client_connected or self.reply_audio_suppressed(reply_id)
                or self.user_speaking or self.work_active or not self.recovery_settled
                or self.recovery_pcm_seen or self.recovery_attempted
                or time.monotonic() - record.completed_at > 30):
            return None
        self.recovery_attempted = True
        self.recovery_record = None
        # Add, never replace: a context retired earlier must stay retired.
        self.recovery_retired_contexts |= {
            key for key, value in self.audio_context_replies.items() if value == reply_id
        }
        return record.text

    # Audio identity is bound when the audio is generated, never read from
    # ``reply_id`` at send time: the TTS context that produced a frame maps to
    # the reply that opened it, so a late frame of a cancelled reply keeps its
    # own (old) id after the next reply has begun.
    audio_context_replies: dict[str, int] = field(default_factory=dict)
    # Every reply up to and including this id was cut off by a barge-in
    # (-1: none yet; reply 0 is audio sent before the first answer).
    cancelled_through_reply_id: int = -1
    # Replies whose speech was silenced while their work goes on ("stop
    # talking, keep working"); their text and completion still go out.
    muted_reply_ids: set[int] = field(default_factory=set)
    # Muted replies that already showed the "still working" note (once each).
    muted_notice_sent: set[int] = field(default_factory=set)
    # Set by the interrupt reporter: silence the current reply without
    # cancelling its work. Zero-arg coroutine function.
    speech_stop_handler: Any = None
    # The same, without the "I'll stop talking" note: an explain aside is
    # about to answer instead.
    speech_aside_handler: Any = None
    # Set by the interrupt reporter (voice_overlap_duck_v1): tell the client to
    # duck (True) or restore (False) the current reply's audio while an
    # overlapping user turn is classified. Coroutine function (ducked: bool).
    speech_duck_handler: Any = None
    # voice_onset_hold_v1: the reply's outgoing audio is held on local speech
    # onset; the release handler sends it on (backchannel, echo, no interruption).
    onset_hold_active: bool = False
    onset_release_handler: Any = None
    onset_settled_handler: Any = None
    # Final transcripts the utterance gate dropped as filler ("mm-hmm", "uh").
    # The turn strategy compares counts: a held start whose only words were
    # dropped filler was a backchannel, not an interruption.
    filler_finals_dropped: int = 0
    # User turn starts the turn strategy has seen (any start, held or not).
    user_turn_starts: int = 0
    # Between a proposed user turn start and its proposed stop (Flux StartOfTurn
    # .. EndOfTurn): the user is mid-utterance.
    user_speaking: bool = False
    # Utterances first held while the brain was working (no words yet, or
    # hold-worthy words) whose final words turned out to be a real turn.
    held_speech_escalations: int = 0
    # turn_cancellation.TurnCancellation of the turn whose work is current.
    turn_cancellation: Any = None
    # Muted reply -> user_turn_starts when it was muted: a later start means
    # the user moved on, so the reply's result is shown instead of spoken.
    muted_at_turn_starts: dict[int, int] = field(default_factory=dict)
    # Replies muted only because an explain aside ran over them (never by the
    # user's "stop talking"): their result is still spoken after the aside.
    aside_muted_reply_ids: set[int] = field(default_factory=set)
    # voice_explain_aside_v1 (with voice_interrupt_intents_v1).
    explain_aside_enabled: bool = False
    # Set by the cognitive LLM service: True while a confirmed turn runs.
    work_active: bool = False
    # Set by the cognitive LLM service: start an explain aside for this text.
    # One-arg callable returning True when the aside was started.
    aside_handler: Any = None

    def note_filler_dropped(self) -> None:
        self.filler_finals_dropped += 1

    def note_user_turn_start(self) -> None:
        self.user_turn_starts += 1
        self.user_speaking = True
        self.recovery_record = None
        if self.recovery_attempted:
            self.cancel_reply_audio(self.reply_id)

    def note_user_turn_stop(self) -> None:
        self.user_speaking = False

    def note_held_speech_escalated(self) -> None:
        self.held_speech_escalations += 1

    def bind_turn_work(self, token: Any) -> None:
        """The turn whose work a stop, cancel or correction now cancels."""
        self.turn_cancellation = token
        # Ownership can move while the response-start frame is awaited, before
        # the old turn gets a token. Never bind a live token to that connection.
        if self.superseded:
            self.cancel_turn_work("connection_superseded")

    def cancel_turn_work(self, reason: str) -> bool:
        """Cancel the current turn's work at once (no I/O, safe on the loop).

        Its writes are refused from here on, by any worker still holding it,
        whatever later turns do to the conversation stop marker.
        """
        token = self.turn_cancellation
        if token is None:
            return False
        return bool(token.cancel(reason))

    def explain_aside_applies(self, text: str) -> bool:
        """True when ``text`` asks to explain while a turn's work is running.

        The turn strategy and the transcript relay both decide with this, so
        the browser and the server agree that the words are an aside, not a
        new turn.
        """
        if not self.explain_aside_enabled or not callable(self.aside_handler):
            return False
        if not self.work_active:
            return False
        from app.services.pipecat_voice.backchannel_classifier import (
            InterruptIntent,
            classify_interrupt_intent,
        )

        return classify_interrupt_intent(text or "") is InterruptIntent.EXPLAIN

    def start_explain_aside(self, text: str) -> bool:
        handler = self.aside_handler
        if not callable(handler):
            return False
        try:
            return bool(handler(text))
        except Exception:  # noqa: BLE001 - fall back to an ordinary turn
            return False

    def user_started_since_mute(self, reply_id: int) -> bool:
        """True when a user turn started after ``reply_id`` was silenced."""
        at = self.muted_at_turn_starts.get(int(reply_id))
        return at is None or self.user_turn_starts > at

    def begin_reply(self) -> int:
        if self.recovery_attempted:
            self.cancel_reply_audio(self.reply_id)
        self.recovery_record = None
        self.recovery_settled = False
        self.recovery_pcm_seen = False
        self.recovery_attempted = False
        self.recovery_retired_contexts.clear()
        self.reply_id += 1
        return self.reply_id

    def bind_audio_context(self, context_id: str | None, reply_id: int) -> int:
        """Bind a TTS context to the reply that generated it; first binding wins."""
        if not context_id:
            return reply_id
        bound = self.audio_context_replies.get(context_id)
        if bound is not None:
            return bound
        if len(self.audio_context_replies) >= 256:
            # Contexts are per reply segment; old ones are long finished.
            for stale in list(self.audio_context_replies)[:128]:
                self.audio_context_replies.pop(stale, None)
        self.audio_context_replies[context_id] = reply_id
        return reply_id

    def cancel_reply_audio(self, reply_id: int | None = None) -> int:
        """A barge-in cut off ``reply_id`` (default: the latest reply) and everything before it."""
        through = self.reply_id if reply_id is None else int(reply_id)
        if through >= self.reply_id:
            self.recovery_record = None
        self.cancelled_through_reply_id = max(self.cancelled_through_reply_id, through)
        return self.cancelled_through_reply_id

    def mute_reply(self, reply_id: int | None = None) -> int:
        rid = self.reply_id if reply_id is None else int(reply_id)
        # A silence asked for (or any ordinary mute) is never aside-only.
        self.aside_muted_reply_ids.discard(rid)
        if rid == self.reply_id:
            self.recovery_record = None
        self.muted_reply_ids.add(rid)
        self.muted_at_turn_starts.setdefault(rid, self.user_turn_starts)
        if len(self.muted_at_turn_starts) > 16:
            for stale in sorted(self.muted_at_turn_starts)[:-16]:
                self.muted_at_turn_starts.pop(stale, None)
        # Only the most recent few can still be producing audio.
        if len(self.muted_reply_ids) > 16:
            self.muted_reply_ids = set(sorted(self.muted_reply_ids)[-16:])
        return rid

    def mute_reply_for_aside(self, reply_id: int) -> int:
        """Mute the task's reply reopened behind an explain aside (not a silence the user asked for)."""
        rid = self.mute_reply(reply_id)
        self.aside_muted_reply_ids.add(rid)
        if len(self.aside_muted_reply_ids) > 16:
            self.aside_muted_reply_ids = set(sorted(self.aside_muted_reply_ids)[-16:])
        return rid

    def reply_muted_for_aside_only(self, reply_id: int) -> bool:
        return int(reply_id) in self.aside_muted_reply_ids

    def reply_muted(self, reply_id: int | None = None) -> bool:
        rid = self.reply_id if reply_id is None else int(reply_id)
        return rid in self.muted_reply_ids

    def reply_audio_suppressed(self, reply_id: int) -> bool:
        """True when audio of ``reply_id`` must not reach the listener any more."""
        return (
            self.superseded
            or reply_id <= self.cancelled_through_reply_id
            or reply_id in self.muted_reply_ids
        )

    def note_bot_speech(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        now = time.monotonic()
        self.recent_bot_speech = [
            (at, said) for at, said in self.recent_bot_speech if now - at <= ECHO_WINDOW_S
        ][-20:]
        self.recent_bot_speech.append((now, text))

    def is_echo_of_bot(self, heard: str, *, strict: bool = False) -> bool:
        """``strict`` is for a finished turn, where the bot may be silent: a
        person can quote a few of the bot's words back, so it takes a longer,
        near-verbatim replay to call it echo."""
        now = time.monotonic()
        recent = [said for at, said in self.recent_bot_speech if now - at <= ECHO_WINDOW_S]
        if strict:
            return is_echo_of(heard, recent, min_words=6, min_overlap=0.85)
        return is_echo_of(heard, recent)

    def expects_answer(self) -> bool:
        probe = self.answer_expected
        if probe is None:
            return False
        try:
            return bool(probe())
        except Exception:  # noqa: BLE001
            return False

    def set_origin(self, origin: str) -> None:
        self.origin = normalize_origin(origin)
        set_session_origin(self.origin)

    def set_turn_state(self, state: str) -> None:
        value = str(state or LISTENING).strip().lower()
        self.turn_state = value if value in TURN_STATES else LISTENING
        set_turn_state(self.turn_state)
        if self.turn_state == SPEAKING:
            self.tts_warming = False

    def mark_tts_warming(self) -> None:
        self.tts_warming = True


def set_session_origin(origin: str) -> None:
    _current_origin.set(normalize_origin(origin))


def get_session_origin(session: VoicePipelineSession | None = None) -> str:
    if session is not None:
        return normalize_origin(session.origin, default=USER_MIC)
    return normalize_origin(_current_origin.get(), default=USER_MIC)


def set_turn_state(state: str) -> None:
    value = str(state or LISTENING).strip().lower()
    _current_turn_state.set(value if value in TURN_STATES else LISTENING)


def get_turn_state(session: VoicePipelineSession | None = None) -> str:
    if session is not None:
        value = str(session.turn_state or LISTENING)
        return value if value in TURN_STATES else LISTENING
    value = str(_current_turn_state.get() or LISTENING)
    return value if value in TURN_STATES else LISTENING


def p3_origin_policy_enabled(settings: Any | None) -> bool:
    if settings is None:
        return True
    return bool(getattr(settings, "convergence_p3_pcm_origin_v1", True))


def normalize_origin(raw: Any, *, default: str = USER_MIC) -> str:
    value = str(raw or "").strip().lower()
    if value in ORIGINS:
        return value
    if value in {"probe", "sapi", "harness", "synthetic"}:
        return PROBE_PCM
    if value in {"echo", "tts", "loopback"}:
        return TTS_ECHO
    return default if default in ORIGINS else USER_MIC


def should_suppress_interrupt(
    *,
    origin: str,
    turn_state: str,
    settings: Any | None = None,
) -> bool:
    """True → do not treat this as user barge-in.

    Real `user_mic` during `speaking` stays live. Probe/TTS echo never barge-in.
    Never globally holds until STT final.
    """
    if not p3_origin_policy_enabled(settings):
        return False
    origin_n = normalize_origin(origin)
    if origin_n != USER_MIC:
        return True
    return False


def should_drop_barge_in_broadcast(
    *,
    origin: str,
    turn_state: str,
    bot_speaking: bool = False,
    tts_warming: bool = False,
    settings: Any | None = None,
) -> bool:
    """True when this origin must not send InterruptionFrame (warmup or probe TTS)."""
    if not should_suppress_interrupt(origin=origin, turn_state=turn_state, settings=settings):
        return False
    state = str(turn_state or "").strip().lower()
    return bool(bot_speaking or tts_warming or state in {SPEAKING, WARMING})


def should_honor_user_mic_barge_in(*, origin: str, turn_state: str) -> bool:
    return normalize_origin(origin) == USER_MIC and str(turn_state or "") in {
        SPEAKING,
        COMMITTING,
        LISTENING,
    }
