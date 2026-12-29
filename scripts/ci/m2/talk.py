"""journey.py talk: a person presses "Start voice" on the website and talks to the real API.

The website allows only encrypted connections, so this puts a small TLS door in front of the API, as a hosted address has.
Closing that door mid-conversation is the network going away. Speech in and out are the harness's stand-ins; the browser,
its Voice code, the connection, the checks of who may talk and the answers are the product's own.
"""
from __future__ import annotations

import asyncio
import json
import ssl
import subprocess
import threading

import __main__ as j
import websockets

DOOR = 8443  # NEXT_PUBLIC_VOICE_WS_BASE in run.sh


class Door:
    """TLS on this machine, passed on unchanged to the API. `slam` cuts everyone off without a goodbye."""

    def __init__(self) -> None:
        self.key, self.cert = j.OUT / "door.key", j.OUT / "door.crt"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost", "-keyout", str(self.key), "-out", str(self.cert)],
                       check=True, capture_output=True)
        self.open, self.loop = [], asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        asyncio.run_coroutine_threadsafe(self._serve(), self.loop).result(20)
        self.key.unlink()

    async def _serve(self) -> None:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(self.cert, self.key)
        self.server = await asyncio.start_server(self._through, "localhost", DOOR, ssl=tls)

    async def _through(self, reader, writer) -> None:
        inward, outward = await asyncio.open_connection("127.0.0.1", j.API_PORT)
        self.open.append(writer)

        async def copy(source, target) -> None:
            try:
                while data := await source.read(65_536):
                    target.write(data)
                    await target.drain()
            except (ConnectionError, ssl.SSLError):
                pass
            finally:
                target.close()

        await asyncio.gather(copy(reader, outward), copy(inward, writer))

    def slam(self) -> int:
        async def cut() -> int:
            cut_off = [w for w in self.open if not w.is_closing()]
            for writer in cut_off:
                writer.transport.abort()
            return len(cut_off)

        return asyncio.run_coroutine_threadsafe(cut(), self.loop).result(20)


def sessions(conversation: str) -> list[dict]:
    lines = [json.loads(line) for line in j.SPEECH.read_text().splitlines()] if j.SPEECH.exists() else []
    return [{k: e[k] for k in ("user", "org")} for e in lines if e["event"] == "session" and e["conversation"] == conversation]


async def knock(who: dict, org: str, conversation: str) -> list[dict]:
    """What the Voice address answers this person, until it closes."""
    trusted, said = ssl.create_default_context(cafile=str(j.OUT / "door.crt")), []
    url = f"wss://localhost:{DOOR}/api/voice/pipecat/ws?access_token={who['token']}&org_id={org}&conversation_id={conversation}"
    async with websockets.connect(url, ssl=trusted, proxy=None) as ws:
        try:
            while True:
                said.append(json.loads(await asyncio.wait_for(ws.recv(), 30)))
        except websockets.ConnectionClosed:
            return said


def talk() -> None:
    case, door = j.saved_goal(), Door()
    started = j.start_from_voice(case)
    j.check("one_run_waits_for_approval", len(started["runs"]) == 1 and started["runs"][0]["status"] == "pending_approval", started["runs"])
    run, conversation = started["runs"][0]["run_id"], case["conversation"]
    j.EVIDENCE["ids"] = {"run": run, "goal": case["goal"]}
    before = sessions(conversation)
    stranger = j.person("stranger")

    def say(key: str) -> None:
        j.http.post(f"{j.STUB}/_m2/say", json={"conversation": key, "text": j.ASK}).raise_for_status()

    say(conversation)
    page = j.browser({**case, "outsider": stranger}, "talk", run, background=True)
    try:
        j.until("the first spoken answer", 420, lambda: page.poll() is not None or (j.OUT / "web-talk.ready").exists())
        if page.poll() is not None:
            print((j.OUT / "browser-talk.log").read_text()[-4000:])
            raise SystemExit("FIRST_BREAK: the browser stopped before the first spoken answer")
        say(conversation)  # The next connection of this conversation asks again.
        cut = door.slam()
        (j.OUT / "web-talk.go").write_text("go")
        code = page.wait(300)
    finally:
        if page.poll() is None:
            page.kill()
    if code:
        print((j.OUT / "browser-talk.log").read_text()[-4000:])
        raise SystemExit(f"FIRST_BREAK: browser talk exited {code}")
    web = j.EVIDENCE["web"] = json.loads((j.OUT / "web-talk.json").read_text())
    talked = j.EVIDENCE["sessions"] = sessions(conversation)[len(before):]
    j.save()

    first, second = web["sockets"][0], web["sockets"][-1]
    address = {"origin": f"wss://localhost:{DOOR}", "path": "/api/voice/pipecat/ws", "org": case["org"], "conversation": conversation,
               "signed": True}
    j.check("the_page_calls_the_configured_address_for_this_workspace", all(s["address"] == address for s in web["sockets"]), web["sockets"])
    j.check("the_api_knows_who_is_talking", talked == [{"user": case["requester"]["id"], "org": case["org"]}] * len(web["sockets"]), talked)
    j.check("the_page_hears_and_shows_the_true_state", first["ready"] and first["audio"] and first["played"] and not first["errors"] and j.WAITING in first["said"]
            and j.WAITING in web["shown"], [first, web["shown"][-1500:]])
    j.check("after_a_drop_it_comes_back_to_the_same_conversation", cut >= 1 and len(web["sockets"]) == 2 and second["ready"] and second["audio"] and second["played"]
            and not second["errors"] and j.WAITING in second["said"], [cut, web["sockets"]])
    j.check("ending_it_ends_it", web["afterEnd"] == {"sockets": 2, "open": 0, "start": True}, web["afterEnd"])
    turn = web["turn"]
    # This route answers through the model, as Chat does, so the same state comes in the stand-in model's words.
    j.check("the_website_route_passes_the_turn_on", turn["status"] == 200 and turn["first"] == "voice.session.accepted"
            and "x-ndjson" in turn["type"] and j.CHAT_WAITING in turn["said"], turn)
    j.EVIDENCE["limits"] = ["The microphone and the speech are simulated, and the browser is told to accept this machine's own certificate.",
                            "The website route's spoken audio isn't proved: no speech provider is configured, and its text comes without sound."]
    j.check("the_website_route_refuses_others", web["refused"]["stranger"]["status"] == 403 and web["refused"]["nobody"]["status"] == 401
            and not any(words in r["body"] for words in (j.WAITING, j.CHAT_WAITING) for r in web["refused"].values()), web["refused"])
    answers = asyncio.run(knock(stranger, case["org"], conversation))
    j.check("a_stranger_is_refused_before_anything_is_said", [a["type"] for a in answers] == ["error"] and answers[0].get("error_class") == "forbidden"
            and len(sessions(conversation)) == len(before) + 2, answers)
    j.check("talking_changed_nothing", j.runs_of(case) == started["runs"] and not j.writes_of(case) and not j.receipts_of(case)
            and not j.approvals_of(case), [j.runs_of(case), j.writes_of(case)])
