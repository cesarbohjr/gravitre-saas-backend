"""Preserve Flux native turn detection while exposing its partial words.

Pipecat 1.12 sends Flux StartOfTurn/Update text to callbacks only. Gravitre's
backchannel strategy consumes InterimTranscriptionFrame, so without this bridge
an unambiguous stop waits for EndOfTurn. These ordered hooks emit interims only;
the SDK retains sole ownership of final transcription and turn commitment.
"""
import time
from uuid import uuid4

from pipecat.frames.frames import InterimTranscriptionFrame, ProposedUserStartedSpeakingFrame
from pipecat.services.deepgram.flux.stt import DeepgramFluxSTTService
from pipecat.utils.time import time_now_iso8601
from websockets.protocol import State

from app.services.pipecat_voice.backchannel_classifier import InterruptIntent, classify_interrupt_intent


class InterimAwareFluxSTTService(DeepgramFluxSTTService):
    """Ordered adapter for the pinned SDK's native Flux protocol hooks."""

    partial_control_enabled = staticmethod(lambda: True)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._provider_connection_id = uuid4().hex
        self._early_control_turn_index = None
        self._dispatch_turn_index = None
        self._committed_turn_index = -1
        # Sanitized monotonic timing markers, scoped to this socket/session.
        # Neither raw transcripts nor user audio are retained here.
        self.control_timing = None

    async def _connect_websocket(self):
        # SDK send_with_retry reconnects at this lower-level hook without
        # invoking _connect. Reset before the new receiver can dispatch a
        # connection-scoped index; an already-open connection is a no-op.
        if not self._websocket or self._websocket.state is not State.OPEN:
            self._provider_connection_id = uuid4().hex
            self._early_control_turn_index = None
            self._dispatch_turn_index = None
            self._committed_turn_index = -1
            self.control_timing = None
        await super()._connect_websocket()

    async def _handle_turn_info(self, data):
        index = data.get('turn_index')
        self._dispatch_turn_index = index if type(index) is int and index >= 0 else None
        event, transcript = data.get('event'), data.get('transcript', '')
        if self._dispatch_turn_index is not None and index <= self._committed_turn_index:
            # Provider replay cannot create another final, stop or speculative candidate.
            return
        if (event in ('Update', 'StartOfTurn') and isinstance(transcript, str)
                and classify_interrupt_intent(transcript) is InterruptIntent.TASK_CANCEL
                and self.partial_control_enabled()
                and (self._dispatch_turn_index is None or index > self._committed_turn_index)):
            if self.control_timing is None or self.control_timing.get('turn_index') != self._dispatch_turn_index:
                self.control_timing = {'turn_index': self._dispatch_turn_index,
                                       'provider_cancel_received_ns': time.monotonic_ns(),
                                       'control_partial_dispatched_ns': None,
                                       'pre_start_proposal_dispatched_ns': None}

        if (event == 'Update' and not self._user_is_speaking
                and self.partial_control_enabled()
                and self._dispatch_turn_index is not None
                and index > self._committed_turn_index
                and isinstance(transcript, str) and transcript.strip()
                and classify_interrupt_intent(transcript) is InterruptIntent.TASK_CANCEL):
            # Measured Flux Updates can contain a clear cancel before native
            # StartOfTurn. Propose only that explicit intent to the existing
            # echo/origin/backchannel/turn authority. This never commits text,
            # approves work, starts inference, or treats bare "stop" as cancel.
            if self._early_control_turn_index != index:
                self._early_control_turn_index = index
                await self.broadcast_frame(ProposedUserStartedSpeakingFrame)
                if self.control_timing is not None:
                    self.control_timing['pre_start_proposal_dispatched_ns'] = time.monotonic_ns()
            await self._push_partial(transcript, before_native_start=True)
        await super()._handle_turn_info(data)
        if event == 'EndOfTurn':
            if self._dispatch_turn_index is not None:
                self._committed_turn_index = max(self._committed_turn_index, index)
            self._early_control_turn_index = None

    async def push_frame(self, frame, *args, **kwargs):
        from pipecat.frames.frames import (EagerTranscriptionFrame, EagerEndOfTurnCancelFrame,
                                           TranscriptionFrame, ProposedUserStoppedSpeakingFrame,
                                           ProposedUserStartedSpeakingFrame)
        if isinstance(frame, (EagerTranscriptionFrame, EagerEndOfTurnCancelFrame,
                              TranscriptionFrame, ProposedUserStoppedSpeakingFrame,
                              ProposedUserStartedSpeakingFrame)) and self._dispatch_turn_index is not None:
            frame.gravitre_provider_turn = (self._provider_connection_id, self._dispatch_turn_index)
        await super().push_frame(frame, *args, **kwargs)

    async def _push_partial(self, transcript: str, *, before_native_start=False) -> None:
        if ((self._user_is_speaking or before_native_start) and self.partial_control_enabled()
                and isinstance(transcript, str) and transcript.strip()):
            frame = InterimTranscriptionFrame(
                text=transcript, user_id="", timestamp=time_now_iso8601(),
            )
            # This bridge supplies overlap classification, not a new source
            # of speculative generation or retrieval during ordinary listening.
            frame.gravitre_turn_control_only = True
            await self.push_frame(frame)
            if (classify_interrupt_intent(transcript) is InterruptIntent.TASK_CANCEL
                    and self.control_timing is not None):
                if self.control_timing['control_partial_dispatched_ns'] is None:
                    self.control_timing['control_partial_dispatched_ns'] = time.monotonic_ns()

    async def _handle_start_of_turn(self, transcript: str):
        if (self._dispatch_turn_index is not None
                and self._early_control_turn_index == self._dispatch_turn_index):
            # Preserve the pinned SDK's speaking state and callback, without a
            # second start proposal for the same provider turn. Its EOT/final
            # transcription path remains entirely SDK-owned.
            self._user_is_speaking = True
            await self._call_event_handler('on_start_of_turn', transcript)
        else:
            await super()._handle_start_of_turn(transcript)
        await self._push_partial(transcript)

    async def _handle_update(self, transcript: str):
        # The SDK's on_update callback can perform arbitrary asynchronous work.
        # For an explicit cancel, deliver the control-only partial to the
        # existing turn/authorization authority BEFORE that callback. This
        # changes neither the provider recognition timestamp nor the write
        # fence and must not be counted as a passed 500 ms audio gate.
        urgent = (self._user_is_speaking and self.partial_control_enabled()
                  and isinstance(transcript, str)
                  and classify_interrupt_intent(transcript) is InterruptIntent.TASK_CANCEL)
        if urgent:
            await self._push_partial(transcript)
        await super()._handle_update(transcript)
        if not urgent:
            await self._push_partial(transcript)
