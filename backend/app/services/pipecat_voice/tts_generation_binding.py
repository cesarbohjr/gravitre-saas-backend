"""Bind the pinned Pipecat turn context before provider synthesis."""
from pipecat.frames.frames import LLMFullResponseStartFrame, TTSSpeakFrame
from pipecat.processors.frame_processor import FrameDirection


def install_generation_binding(tts, session):
    """Install once on either adapter; preserve its provider lifecycle hooks."""
    original_process = tts.process_frame
    original_created = tts.on_turn_context_created
    pending_reply = None
    pending_recovery = False

    async def process(frame, direction):
        nonlocal pending_reply, pending_recovery
        if direction != FrameDirection.DOWNSTREAM or not isinstance(
            frame, (LLMFullResponseStartFrame, TTSSpeakFrame)
        ):
            return await original_process(frame, direction)
        reply = getattr(frame, "gravitre_reply_id", None)
        if type(reply) is not int or not 0 <= reply <= session.reply_id:
            raise RuntimeError("TTS response missing authoritative reply ID")
        # Older bound PCM retains its identity, but an old queued opening
        # must not create a new provider context after a newer reply begins.
        if reply != session.reply_id or not session.client_connected or session.reply_audio_suppressed(reply):
            return
        recovery = getattr(frame, "gravitre_pcm_recovery", False)
        if recovery and not session.recovery_dispatch_allowed(reply):
            return
        previous = pending_reply
        previous_recovery = pending_recovery
        pending_reply = reply
        pending_recovery = recovery
        try:
            return await original_process(frame, direction)
        finally:
            pending_reply = previous
            pending_recovery = previous_recovery

    async def created(context_id):
        if pending_reply is None or not session.client_connected or session.reply_audio_suppressed(pending_reply):
            raise RuntimeError("TTS context has no active originating reply")
        # No eviction or reassignment: retain immutable ownership for this
        # connection, including retired contexts. Disconnect frees the map.
        if not isinstance(context_id, str) or not context_id:
            raise RuntimeError("Invalid TTS context ID")
        if pending_recovery and not session.recovery_dispatch_allowed(pending_reply):
            raise RuntimeError("Recovery generation is no longer active")
        if context_id in session.recovery_retired_contexts:
            raise RuntimeError("Retired TTS context cannot be reused")
        bound = session.audio_context_replies.setdefault(context_id, pending_reply)
        if bound != pending_reply:
            raise RuntimeError("TTS context ownership conflict")
        await original_created(context_id)

    tts.process_frame = process
    tts.on_turn_context_created = created
