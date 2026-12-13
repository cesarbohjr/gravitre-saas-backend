"""S2 check 3c only: a labelled, deterministic stand-in for the analysis step's model (harness only).

Owner decision #638 7680610686. Disposable stack only, loopback only, no credential, egress 0. It is not a
provider in the runtime: the backend's existing OpenAI client is pointed here for one driver process with the
SDK's own environment settings (``OPENAI_BASE_URL`` to this server, ``OPENAI_API_KEY`` to a placeholder string
that is not a key). No app code changes.

Fixed selection rule (posted on #638 before any run):
  R1. Answer only a chat request whose messages contain Core's selection instruction
      "End your answer with one JSON object with exactly these keys: K1, K2, ...". Every other request, and
      every other endpoint (embeddings included), gets HTTP 503, so all other model use behaves as with no
      provider configured.
  R2. Candidate records are the JSON objects in that request's messages that have an "id" and a "properties"
      object (the shape the run's own CRM read returns). Nothing else is a source.
  R3. The chosen record is the candidate with the smallest id (numeric order when every id is digits, else
      string order).
  R4. Each requested key: a key ending in "_id" takes the chosen record's id; "properties" takes
      {name: value} for the alphabetically first property of the chosen record whose value is non-empty and
      whose name does not start with "hs_" (the write restates a value the read returned); any other key takes
      the chosen record's property of the same name when non-empty, else it is left out.
  R5. The reply is one labelled sentence plus exactly one JSON object. With the instruction but no candidate
      record, the reply has no JSON object (the run then stops on its own unresolved-input refusal).
No record id, field value, expected answer or provider name is written in this file.
"""
from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

INSTRUCTION = re.compile(r"End your answer with one JSON object with exactly these keys: ([^.\n]+)\.")
LABEL = "Harness stand-in model (S2 check 3c mechanics only; not a real model's judgement)."


def _objects(text: str):
    decoder, i = json.JSONDecoder(), text.find("{")
    while i != -1:
        try:
            value, end = decoder.raw_decode(text, i)
        except ValueError:
            i = text.find("{", i + 1)
            continue
        yield value
        i = text.find("{", end)


def _records(node, out):
    if isinstance(node, dict):
        if node.get("id") not in (None, "") and isinstance(node.get("properties"), dict):
            out.setdefault(str(node["id"]), node)
        for v in node.values():
            _records(v, out)
    elif isinstance(node, list):
        for v in node:
            _records(v, out)


def _text(messages) -> str:
    parts = []
    for m in messages or []:
        c = m.get("content") if isinstance(m, dict) else None
        if isinstance(c, str):
            parts.append(c)
        elif isinstance(c, list):
            parts += [p.get("text", "") for p in c if isinstance(p, dict)]
    return "\n".join(parts)


def select(messages) -> str | None:
    """The reply for one chat request, or None when R1 says decline (HTTP 503)."""
    text = _text(messages)
    found = INSTRUCTION.findall(text)
    if not found:
        return None
    keys = [k.strip() for k in found[-1].split(",") if k.strip()]
    recs: dict[str, dict] = {}
    for obj in _objects(text):
        _records(obj, recs)
    if not recs:
        return f"{LABEL} No record from this run's read was in the request, so nothing is selected."
    ids = list(recs)
    chosen = recs[min(ids, key=int) if all(i.isdigit() for i in ids) else min(ids)]
    props = {k: v for k, v in chosen["properties"].items() if v not in (None, "") and not str(k).startswith("hs_")}
    answer = {}
    for key in keys:
        if key.endswith("_id"):
            answer[key] = str(chosen["id"])
        elif key == "properties" and props:
            name = min(props)
            answer[key] = {name: props[name]}
        elif chosen["properties"].get(key) not in (None, ""):
            answer[key] = chosen["properties"][key]
    return f"{LABEL} Rule: smallest record id among those this run read.\n{json.dumps(answer, sort_keys=True)}"


class StandIn:
    """Loopback server; counts only (answered / declined), no prompt or record content kept."""

    def __init__(self):
        self.counts = {"answered": 0, "declined": 0, "other_endpoint": 0}
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                if not self.path.rstrip("/").endswith("/chat/completions"):
                    outer.counts["other_endpoint"] += 1
                    return self._send(503, {"error": {"message": "stand-in: unavailable", "type": "unavailable"}})
                reply = select(body.get("messages"))
                if reply is None:
                    outer.counts["declined"] += 1
                    return self._send(503, {"error": {"message": "stand-in: unavailable", "type": "unavailable"}})
                outer.counts["answered"] += 1
                return self._send(200, {
                    "id": f"standin-{int(time.time() * 1000)}", "object": "chat.completion", "created": int(time.time()),
                    "model": str(body.get("model") or ""),
                    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": reply}}],
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})

            do_GET = do_POST

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"
