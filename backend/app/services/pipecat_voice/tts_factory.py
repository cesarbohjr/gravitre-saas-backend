"""Use the provider protocol required by the selected synthesis model."""
from typing import Any

from websockets.exceptions import ConnectionClosed

from app.services.tier1_voice_service import CONVERSATIONAL_VOICE_SETTINGS, replace_missing_voice, voice_stability_for_tier


def _speaks_when_the_voice_is_gone(settings: Any) -> type:
    """The Flash socket. If the provider says the voice doesn't exist, reconnect with the default one."""
    from pipecat.services.elevenlabs.tts import ElevenLabsTTSService

    class LiveTTSService(ElevenLabsTTSService):
        _listen = False

        async def _receive_messages(self) -> None:
            self._listen = True
            await super()._receive_messages()

        def _get_websocket(self) -> Any:
            socket = super()._get_websocket()
            if not self._listen:
                return socket
            self._listen = False
            return self._until_the_voice_is_gone(socket)

        async def _until_the_voice_is_gone(self, socket: Any) -> Any:
            """Its messages. A reader's error makes Pipecat connect again, with the voice named here."""
            try:
                async for message in socket:
                    if isinstance(message, str) and '"error"' in message:
                        self._change_voice(message)
                    yield message
            except ConnectionClosed as closed:
                self._change_voice(str(closed))
                raise

        def _change_voice(self, provider_said: str) -> None:
            if other := replace_missing_voice(settings, str(self._settings.voice), provider_said):
                self._settings.voice = other
                raise ConnectionError("The voice doesn't exist; connecting again with the default one")

    return LiveTTSService


def build_live_tts_service(
    *, api_key: str, voice_id: str, model: str, sample_rate: int, delivery_tier: str | None = None, app_settings: Any = None,
) -> Any:
    if model.startswith("eleven_v3"):
        from pipecat.services.elevenlabs.dialogue.tts import ElevenLabsDialogueTTSService

        # v3 must use Text-to-Dialogue, not the Flash Text-to-Speech socket.
        # Only stability is supported by this protocol.
        return ElevenLabsDialogueTTSService(
            api_key=api_key, sample_rate=sample_rate,
            settings=ElevenLabsDialogueTTSService.Settings(
                model=model, voice=voice_id,
                stability=float(CONVERSATIONAL_VOICE_SETTINGS["stability"]),
            ),
        )
    from pipecat.services.elevenlabs.tts import ElevenLabsTTSService

    # Only the Flash/TTS protocol supports the full conversational settings.
    # Keep v3 Dialogue on its supported baseline stability value.
    params = dict(CONVERSATIONAL_VOICE_SETTINGS)
    if delivery_tier is not None:
        params["stability"] = voice_stability_for_tier(delivery_tier)
    service = _speaks_when_the_voice_is_gone(app_settings) if app_settings is not None else ElevenLabsTTSService
    return service(
        api_key=api_key, voice_id=voice_id, model=model, sample_rate=sample_rate,
        auto_mode=True,
        params=ElevenLabsTTSService.InputParams(**params),
    )
