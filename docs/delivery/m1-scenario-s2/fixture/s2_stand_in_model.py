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
  R4. Each requested key: a key ending in "_id" takes the chosen record's id; "properties" takes {name: value}
      from the first pair, in this fixed order, where another candidate's value differs from the chosen
      record's current value: property names of the chosen record not starting with "hs_", alphabetically;
      for each name, the other candidates in the R3 order; the other candidate's value must be non-empty.
      (Nexus change, #638 7680683127: the write must change the record, so readback can tell it happened.)
      Any other key takes the chosen record's property of the same name when non-empty, else it is left out.
  R5. The reply is one labelled sentence plus exactly one JSON object. With the instruction but no candidate
      record, or with "properties" requested and no differing pair under R4, the reply has no JSON object (the
      run then stops on its own unresolved-input refusal).
Readback (graded by the driver with grade_readback): for each sealed property, post-write value == sealed value
AND post-write value != pre-write value.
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
    ordered = sorted(ids, key=int) if all(i.isdigit() for i in ids) else sorted(ids)
    chosen, others = recs[ordered[0]], [recs[i] for i in ordered[1:]]
    answer = {}
    for key in keys:
        if key.endswith("_id"):
            answer[key] = str(chosen["id"])
        elif key == "properties":
            pair = _differing_pair(chosen, others)
            if pair is None:
                return f"{LABEL} No other record read in this run has a different value, so nothing is selected."
            answer[key] = {pair[0]: pair[1]}
        elif chosen["properties"].get(key) not in (None, ""):
            answer[key] = chosen["properties"][key]
    return (f"{LABEL} Rule: smallest record id among those this run read; value from the next record that differs."
            f"\n{json.dumps(answer, sort_keys=True)}")


def _differing_pair(chosen, others):
    """R4: (name, value) of the first property, in the fixed order, where another candidate's value differs."""
    for name in sorted(k for k in chosen["properties"] if not str(k).startswith("hs_")):
        current = chosen["properties"].get(name)
        for other in others:
            value = other["properties"].get(name)
            if value not in (None, "") and value != current:
                return name, value
    return None


def grade_readback(pre: dict, sealed: dict, post: dict) -> dict:
    """Readback for one write: every sealed property reads back as sealed and differs from before the write."""
    fields = [{"name": k, "pre": pre.get(k), "sealed": v, "post": post.get(k),
               "ok": post.get(k) == v and post.get(k) != pre.get(k)} for k, v in sorted((sealed or {}).items())]
    return {"fields": fields, "pass": bool(fields) and all(f["ok"] for f in fields)}


def _first(d: dict, *keys):
    return next((d[k] for k in keys if isinstance(d, dict) and d.get(k) is not None), None)


def grade_sweep_reconciliation(result, sealed_record_id, sealed: dict) -> dict:
    """Nexus 17f56a87c: the sweep's own evidence, from the settled receipt's result.data.reconciliation, must show
    every sealed field compared and matched on the sealed record id. Core has not fixed the shape yet, so a field
    entry may be a list item ({name|field|property, sealed|expected, observed|actual|post, match|matched}) or a
    name -> entry / value mapping; an explicit match false anywhere fails. The fixture readback is graded apart."""
    data = (result or {}).get("data") if isinstance(result, dict) else None
    recon = (data or {}).get("reconciliation") if isinstance(data, dict) else None
    if not isinstance(recon, dict):
        return {"pass": False, "reason": "no result.data.reconciliation on the receipt", "fields": []}
    rid = _first(recon, "record_id", "object_id", "deal_id", "id")
    raw = _first(recon, "fields", "compared", "compared_fields")
    entries: dict = {}
    if isinstance(raw, list):
        for e in raw:
            if isinstance(e, dict) and _first(e, "name", "field", "property") is not None:
                entries[str(_first(e, "name", "field", "property"))] = e
    elif isinstance(raw, dict):
        entries = {str(k): (v if isinstance(v, dict) else {"observed": v}) for k, v in raw.items()}
    fields = []
    for name, want in sorted((sealed or {}).items()):
        e = entries.get(name)
        exp = _first(e or {}, "sealed", "expected")
        obs = _first(e or {}, "observed", "actual", "post")
        flag = _first(e or {}, "match", "matched")
        ok = (e is not None and obs is not None and str(obs) == str(want)
              and (exp is None or str(exp) == str(want)) and flag is not False)
        fields.append({"name": name, "sealed": want, "reported_sealed": exp, "observed": obs, "match": flag, "ok": ok})
    same_record = rid is not None and sealed_record_id is not None and str(rid) == str(sealed_record_id)
    overall = _first(recon, "matched", "match")
    ok = bool(fields) and all(f["ok"] for f in fields) and same_record and overall is not False
    return {"pass": ok, "record_id": rid, "same_record_as_sealed": same_record, "fields": fields,
            "reason": None if ok else ("record id differs from the sealed record" if not same_record
                                       else "a sealed field was not compared or did not match")}


class StandIn:
    """Loopback server; counts only (answered / declined, 503s per endpoint), no prompt or record content kept."""

    def __init__(self):
        self.counts = {"answered": 0, "declined": 0, "other_endpoint": 0, "unavailable_503_by_endpoint": {}}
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

            def _decline(self, kind):
                outer.counts[kind] += 1
                path = self.path.split("?", 1)[0].rstrip("/") or "/"
                by = outer.counts["unavailable_503_by_endpoint"]
                by[path] = by.get(path, 0) + 1
                return self._send(503, {"error": {"message": "stand-in: unavailable", "type": "unavailable"}})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                if not self.path.rstrip("/").endswith("/chat/completions"):
                    return self._decline("other_endpoint")
                reply = select(body.get("messages"))
                if reply is None:
                    return self._decline("declined")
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
