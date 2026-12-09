"""Opt-in, internal-only Voice Play handoff for disposable acceptance.

The normal PCM or browser entry point never installs this controller. It has no
route, model tool, feature flag, or client event. It submits for separate Core
approval; it never approves a workflow or asserts audio reached a listener.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import HTTPException

from app.services.governed_opportunity_handoff import (
    CurrentOpportunityAssessment,
    OpportunityReadback,
    OpportunityReviewRequired,
    submit_confirmed_opportunity,
)
from app.services.offline_play_submission import OfflinePlaySubmission, require_offline
from app.services.pipecat_voice.backchannel_classifier import is_bare_confirmation
from app.services.pipecat_voice.voice_audio_origin import USER_MIC

PENDING = "I submitted the Play for separate approval. It hasn't run."
UNRESOLVED = "I can't confirm the Play submission. I won't retry it automatically."
REVIEW = "I didn't submit the Play. Review the offer before confirming again."
READBACK_TTL_SECONDS = 30


@dataclass(frozen=True, slots=True)
class _Presented:
    reply_id: int
    connection: str
    turn_starts: int
    expires_at: float


@dataclass(frozen=True, slots=True)
class _HardFinal:
    text: str
    turn_starts: int
    generation: int


class OfflineVoicePlayOffer:
    def __init__(self, *, settings: Any, session: Any, submission: OfflinePlaySubmission,
                 reviewed_opportunity: OpportunityReadback, readback: str, expected_reply_id: int, environment_name: str,
                 resolve_member: Callable[[], tuple[dict[str, Any], str, str] | None],
                 assess_current: CurrentOpportunityAssessment,
                 agent_job_id: str | None = None, clock: Callable[[], float] = time.monotonic):
        require_offline(settings, environment_name)
        if (reviewed_opportunity.workflow_id != str(submission.workflow_id) or not readback.strip()
                or type(expected_reply_id) is not int or expected_reply_id <= 0):
            raise ValueError("server offer must have an opportunity and a specific reply")
        self._settings, self._session, self._submission = settings, session, submission
        self._reviewed, self._readback, self._env = reviewed_opportunity, readback, environment_name
        self._resolve_member, self._assess = resolve_member, assess_current
        self._expected_reply_id = expected_reply_id
        self._agent_job_id, self._clock = agent_job_id, clock
        self._presented: _Presented | None = None
        self._final: _HardFinal | None = None
        self._generation = 0
        self._retired = False

    @property
    def expects_confirmation(self) -> bool:
        return self._presented is not None and not self._retired

    def attest_readback(self) -> bool:
        """Pin the server-rendered reply revision, not client playback telemetry."""
        s = self._session
        record = s.recovery_record
        now = self._clock()
        if (s.offline_play_offer is not self or self._retired or self._presented is not None or record is None
                or record.reply_id != self._expected_reply_id or record.reply_id != s.reply_id
                or record.text != self._readback
                or not 0 <= now - record.completed_at < READBACK_TTL_SECONDS
                or not s.client_connected or s.superseded or s.user_speaking
                or s.pending_approval is not None or s.reply_audio_suppressed(record.reply_id)):
            return False
        self._presented = _Presented(record.reply_id, s.connection_token,
                                     s.user_turn_starts, record.completed_at + READBACK_TTL_SECONDS)
        return True

    def invalidate_final(self) -> None:
        self._generation += 1
        self._final = None

    def note_stable_release(self, finals: list[Any], stops: list[Any]) -> None:
        """Accept only one matching native final/stop after server stability."""
        self.invalidate_final()
        if not self.expects_confirmation or len(finals) != 1 or len(stops) != 1:
            return
        final = finals[0]
        native_turn = getattr(final, "gravitre_provider_turn", None)
        if (not isinstance(native_turn, tuple) or len(native_turn) != 2
                or not isinstance(native_turn[0], str) or not native_turn[0]
                or type(native_turn[1]) is not int or native_turn[1] < 0
                or native_turn != getattr(stops[0], "gravitre_provider_turn", None)
                or getattr(final, "finalized", False) is not True
                or getattr(final, "user_id", None) == "browser"
                or not is_bare_confirmation(final.text)):
            return
        self._final = _HardFinal(final.text.strip(), self._session.user_turn_starts, self._generation)

    def _matches(self, *, text: str, org_id: str, actor_id: str,
                 conversation_id: str | None, has_pending_task: bool) -> bool:
        s, p, f = self._session, self._presented, self._final
        scope = self._submission
        return (
            s.offline_play_offer is self and not self._retired and p is not None and f is not None
            and not has_pending_task and s.pending_approval is None and not s.user_speaking
            and s.origin == USER_MIC
            and s.client_connected and not s.superseded and p.connection == s.connection_token
            and not s.reply_audio_suppressed(p.reply_id) and s.reply_id == p.reply_id + 1
            and self._clock() < p.expires_at and p.turn_starts + 1 == s.user_turn_starts == f.turn_starts
            and f.generation == self._generation and text.strip() == f.text
            and (org_id, actor_id, conversation_id) == (scope.org_id, scope.actor_id, str(scope.conversation_id))
            and not bool(getattr(s.turn_cancellation, "cancelled", False))
        )

    async def submit_final(self, *, text: str, org_id: str, actor_id: str, conversation_id: str | None,
                           has_pending_task: bool) -> str:
        require_offline(self._settings, self._env)
        if not self._matches(text=text, org_id=org_id, actor_id=actor_id,
                             conversation_id=conversation_id, has_pending_task=has_pending_task):
            self._retired = True
            return REVIEW
        # Mark spent before any external await. A lost reply is not a new offer.
        self._retired = True
        try:
            member = self._resolve_member()
            if not member or (member[0].get("user_id"), member[1], member[2]) != (
                self._submission.actor_id, self._submission.org_id, self._submission.role,
            ):
                return REVIEW
            result = await submit_confirmed_opportunity(
                opportunity_id=self._reviewed.opportunity_id, confirmed_submission=True, agent_job_id=self._agent_job_id,
                member=member, environment_name=self._env, settings=self._settings, assess_current=self._assess,
                offline_submission=self._submission, reviewed_opportunity=self._reviewed,
            )
        except OpportunityReviewRequired:
            return REVIEW
        except (HTTPException, TimeoutError, ConnectionError):
            return UNRESOLVED
        canonical = result.get("canonicalPlayResult") if isinstance(result, dict) else None
        if not isinstance(canonical, dict):
            return UNRESOLVED
        runs = canonical.get("workflowRuns")
        if (canonical.get("playRunId") != str(self._submission.play_run_id)
                or canonical.get("status") != "awaiting_approval"
                or not isinstance(runs, list) or len(runs) != 1 or not isinstance(runs[0], dict)
                or runs[0].get("workflowId") != str(self._submission.workflow_id)
                or not isinstance(runs[0].get("runId"), str) or not runs[0]["runId"]
                or runs[0].get("status") != "pending_approval" or runs[0].get("approvalRequired") is not True
                or result.get("approvalGrantedByIntelligence") is not False
                or result.get("businessOutcome") != "NOT_MEASURED"):
            return UNRESOLVED
        try:
            if str(UUID(runs[0]["runId"])) != runs[0]["runId"]:
                return UNRESOLVED
        except ValueError:
            return UNRESOLVED
        return PENDING
