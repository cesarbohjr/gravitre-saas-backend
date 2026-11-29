"""Bind the pinned Pipecat turn context before provider synthesis."""
from pipecat.frames.frames import LLMFullResponseStartFrame, TTSSpeakFrame
from pipecat.processors.frame_processor import FrameDirection


def install_generation_binding(tts, session):
    """Install once on either adapter; preserve its provider lifecycle hooks."""
    original_process = tts.process_frame
    original_created = tts.on_turn_context_created
    pending_reply = None

    async def process(frame, direction):
        nonlocal pending_reply
        if direction != FrameDirection.DOWNSTREAM or not isinstance(
            frame, (LLMFullResponseStartFrame, TTSSpeakFrame)
        ):
            return await original_process(frame, direction)
        reply = getattr(frame, "gravitre_reply_id", None)
        if type(reply) is not int or not 0 <= reply <= session.reply_id:
            raise RuntimeError("TTS response missing authoritative reply ID")
        if session.reply_audio_suppressed(reply):
            return
        previous = pending_reply
        pending_reply = reply
        try:
            return await original_process(frame, direction)
        finally:
            pending_reply = previous

    async def created(context_id):
        if pending_reply is None or session.reply_audio_suppressed(pending_reply):
            raise RuntimeError("TTS context has no active originating reply")
        # No eviction or reassignment: retain immutable ownership for this
        # connection, including retired contexts. Disconnect frees the map.
        if not isinstance(context_id, str) or not context_id:
            raise RuntimeError("Invalid TTS context ID")
        bound = session.audio_context_replies.setdefault(context_id, pending_reply)
        if bound != pending_reply:
            raise RuntimeError("TTS context ownership conflict")
        await original_created(context_id)

    tts.process_frame = process
    tts.on_turn_context_created = created
