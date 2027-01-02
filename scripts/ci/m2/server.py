"""Run the real app.main:app with only the two speech providers replaced.

Deepgram becomes a scripted transcriber that speaks once enough real PCM has
arrived; ElevenLabs becomes a tone. The words come from the stub process, so the
app itself never knows it is under test. The clock of the Goal read can be moved: once the journey has measured a result as if
time had passed (measure_later.py), Goal progress is read as of that later time too. Everything between them (socket auth,
turn control, planner, write gate, Goal start, persistence, speech) is product code.
Every speech event is written with a wall-clock time to M2_SPEECH_LOG.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path

KEEP = {k: os.environ.get(k) for k in (
    "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_JWT_SECRET", "OPENAI_API_KEY",
    "REDIS_URL", "VOICE_DEEP_ACK_SECONDS", "VOYAGE_EMBEDDING_ENABLED", "VOYAGE_API_KEY")}
if os.environ.get("M2_TWO_STEP_PLAY"):  # Before anything has read the catalog.
    import two_step_play

    two_step_play.install()
from tests.e2e import pipecat_voice_harness_server as audio  # noqa: E402  (overwrites its own env values)

timed = lambda app: app  # noqa: E731
if os.environ.get("M2_STAGES"):  # Before the app has taken hold of what it times.
    import stages

    timed = stages.install(os.environ["M2_STAGES"])

for key, value in KEEP.items():
    os.environ.pop(key, None) if value is None else os.environ.__setitem__(key, value)

from app.services import objective_capability_composer, objective_run_readback  # noqa: E402
from app.services.pipecat_voice import pipeline  # noqa: E402
from app.services.pipecat_voice.stt_factory import STT_FLUX  # noqa: E402

OPENING = bool(os.environ.get("M2_OPENING"))  # opening.py: a silent person, and speech that takes as long as speech does
SENT_AT_ONCE: dict = {}
LOG = open(os.environ["M2_SPEECH_LOG"], "a", buffering=1)  # noqa: SIM115


def note(event: str, **fields) -> None:
    LOG.write(json.dumps({"at": time.time(), "event": event, **fields}) + "\n")


def take_turns() -> dict:
    """overtalk.py: every other reply is sent as fast as it plays, as it was before."""
    if not os.environ.get("M2_TAKE_TURNS"):
        return {}
    from app.services.pipecat_voice import browser_audio_pace as pace  # The build a rollback goes back to doesn't have it.

    SENT_AT_ONCE.setdefault("s", pace.HEAD_START_S)
    pace.HEAD_START_S = 0 if pace.HEAD_START_S else SENT_AT_ONCE["s"]
    return {"sent_at_once_s": pace.HEAD_START_S}


class SpokenText(audio.ScriptedFluxSTT):
    """The harness transcriber. The first utterance comes from the stub process when the session opens;
    a session that is kept open also says what is queued for it later, under "<conversation>:next"."""

    def __init__(self, conversation: str, user: str) -> None:
        try:
            self.text = self.words(conversation)
        except urllib.error.HTTPError:
            if not OPENING:  # Everywhere else, a session with nothing to say is a mistake in the journey.
                raise
            self.text = ""  # The person says nothing: Voice may speak first.
        self.conversation, self.user, self.looked = conversation, user, 0
        super().__init__(script={"mode": "m2"})

    @staticmethod
    def words(key: str) -> str:
        with urllib.request.urlopen(f"{os.environ['M2_STUB_URL']}/_m2/utterance?conversation={key}", timeout=5) as response:
            return json.loads(response.read())["text"]

    async def _run_script(self) -> None:
        await super()._run_script()
        if self._steps or self._bytes - self.looked < 16_000:  # half a second of audio
            return
        self.looked = self._bytes
        try:
            self.text = await asyncio.to_thread(self.words, f"{self.conversation}:next")
        except urllib.error.HTTPError:  # nothing more to say yet
            return
        now = (self._bytes - audio.START_AFTER_BYTES) / 32.0
        self._steps = [(now + at, event, text) for at, event, text in self._plan(None)]

    def _plan(self, script):  # noqa: D102 - speech starts, then the final transcript 750 ms of audio later
        return [(0.0, "start", ""), (0.0, "interim", self.text), (750.0, "final", self.text)] if self.text else []

    async def _emit(self, event, text, audio_ms):
        if OPENING:
            note(f"speech_{event}", conversation=self.conversation)
        if event == "final":
            note("request_accepted", conversation=self.conversation, text=text, **take_turns())
        audio.USER_ID = self.user
        await super()._emit(event, text, audio_ms)


class RecordedSpeech(SpokenText):
    """recorded.py: what is said is worked out from the microphone's own sound, by the recogniser in ears.py."""

    def __init__(self, conversation: str, user: str) -> None:
        self.text, self.conversation, self.user, self.sound = "", conversation, user, b""
        self.session = f"{conversation}-{time.time_ns()}"  # Each connection is heard afresh.
        audio.ScriptedFluxSTT.__init__(self, script={"mode": "m2"})

    async def process_frame(self, frame, direction):
        if isinstance(frame, audio.InputAudioRawFrame):
            self.sound += frame.audio
        await super().process_frame(frame, direction)

    def ask(self, sound: bytes) -> list:
        with urllib.request.urlopen(f"{os.environ['M2_EARS']}/hear?session={self.session}", data=sound, timeout=60) as response:
            return json.loads(response.read())["events"]

    async def _run_script(self) -> None:
        if len(self.sound) < 3_200:  # A tenth of a second.
            return
        sound, self.sound = self.sound, b""
        for event, text, took_s in await asyncio.to_thread(self.ask, sound):
            note(f"heard_{event}", conversation=self.conversation, text=text, took_s=took_s)
            if text or event == "start":
                await self._emit(event, text, self._bytes / 32.0)
            elif event == "final":  # Someone made a sound, and there were no words in it.
                await self.broadcast_frame(audio.ProposedUserStoppedSpeakingFrame)


class TimedTone(audio.ToneTTS):
    def __init__(self, conversation: str) -> None:
        self.conversation = conversation
        super().__init__(**({"push_text_frames": False} if OPENING else {}))

    async def _tones(self, text, context_id):
        if not OPENING:
            async for frame in super().run_tts(text, context_id):
                yield frame
            return
        # Being cut off halfway needs the pace of a person, eight times the tone's 40 ms a word, and each word's time, as real speech gives.
        for index, word in enumerate(text.split()):
            await self.add_word_timestamps([(word, index * 0.32)], context_id)
            async for frame in super().run_tts(" ".join([word] * 8), context_id):
                yield frame

    async def run_tts(self, text, context_id):
        first = True
        async for frame in self._tones(text, context_id):
            if first and frame is not None:
                # The first PCM frame exists here. Browser playback is not observed.
                note("first_audio_frame_ready", conversation=self.conversation, text=text)
                first = False
            yield frame


build = pipeline.build_pipecat_voice_task


def with_stand_in_speech(**kw):
    note("session", conversation=kw["conversation_id"], user=kw["user_id"], org=kw["org_id"])
    kw.pop("stt_provider", None)
    return build(**kw, stt_service=(RecordedSpeech if os.environ.get("M2_EARS") else SpokenText)(kw["conversation_id"], kw["user_id"]),
                 tts_service=TimedTone(kw["conversation_id"]),
                 stt_service_info={"stt_provider_key": STT_FLUX, "stt_provider": "m2_scripted"})


pipeline.build_pipecat_voice_task = with_stand_in_speech

CLOCK, right_now = Path(os.environ["M2_CLOCK"]), objective_capability_composer._now


def later():
    return right_now() + timedelta(minutes=int(CLOCK.read_text())) if CLOCK.exists() else right_now()


objective_capability_composer._now = objective_run_readback._now = later

if os.environ.get("M2_HUBSPOT"):  # events.py: a stand-in account. Its sign-in is taken as good; the rest is asked over HTTP as usual.
    from app.connectors import hubspot, hubspot_oauth

    hubspot.HUBSPOT_API_BASE = os.environ["M2_HUBSPOT"]
    hubspot_oauth.introspect_hubspot_access_token = lambda _token: {"hub_id": 1, "scopes": ["crm.objects.deals.read", "crm.objects.deals.write"], "expires_in": 1800}

    from app.services import web_research

    web_research.TAVILY_SEARCH_URL = os.environ["M2_HUBSPOT"].replace("/hubspot", "/web/search")

    from app.connectors import confluence

    confluence.confluence_api_base_url = lambda *, cloud_id: os.environ["M2_HUBSPOT"].replace("/hubspot", f"/confluence/{cloud_id}/wiki/api/v2")

    from app.connectors import google_ads

    google_ads.GOOGLE_ADS_API_BASE = os.environ["M2_HUBSPOT"].replace("/hubspot", "/google_ads")

    import stripe

    stripe.api_base = os.environ["M2_HUBSPOT"].replace("/hubspot", "/stripe")

    import types

    import httpx

    from app.connectors import notion, zendesk

    notion.NOTION_API_BASE = os.environ["M2_HUBSPOT"].replace("/hubspot", "/notion/v1")

    class Elsewhere(httpx.Client):
        """An account's address is made from its name, so the call is turned to the stand-in as it leaves."""

        def request(self, method, url, **kw):
            return super().request(method, str(url).replace("https://synthetic.zendesk.com", os.environ["M2_HUBSPOT"].replace("/hubspot", "/zendesk")), **kw)

    zendesk.httpx = types.SimpleNamespace(**{**vars(httpx), "Client": Elsewhere})

if __name__ == "__main__":
    import uvicorn

    if os.environ.get("M2_WATCH_LOOP"):
        import watch_loop
        from app.main import app

        watch_loop.install(uvicorn.Server)(uvicorn.Config(timed(app), host="127.0.0.1", port=int(sys.argv[1]), log_level="info")).run()
    else:
        uvicorn.run("app.main:app", host="127.0.0.1", port=int(sys.argv[1]), log_level="info")
