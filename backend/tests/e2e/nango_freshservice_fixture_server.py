"""Loopback stand-in for Nango in front of Freshservice, for disposable M1 acceptance.

Provider-free. The backend talks to it exactly as it talks to Nango, through the
existing ``NANGO_API_BASE_URL`` setting; no product code or flag changes. It never
holds or forwards credentials and binds to 127.0.0.1 only.

Run (disposable stack only)::

    python tests/e2e/nango_freshservice_fixture_server.py \\
        --port 18555 --secret <disposable NANGO_SECRET_KEY> \\
        --signing-key <disposable NANGO_WEBHOOK_SIGNING_KEY> \\
        --webhook-url http://127.0.0.1:8000/api/connectors/managed-auth/webhook/nango

and start the backend with ``NANGO_API_BASE_URL=http://127.0.0.1:18555`` and the
same two disposable keys. Contract and expected readback:
``docs/delivery/m1-acceptance-fixture.md``.

Nango surface served (what ``app.connectors.nango_client`` and ``managed_setup`` call):

* ``GET /integrations``: ``{"data": [{"unique_key", "provider", "missing_fields"}]}``
  for ``freshservice``, the three fields ``managed_setup.integration_inventory``
  reads. Other inventory fields are not reproduced.

* ``POST /connect/sessions`` (and ``/reconnect``): records the session tags and
  returns ``{"data": {"token", "expires_at"}}``. Only ``data.token`` is read by
  Gravitre; ``expires_at`` is passed through. Other fields of Nango's response are
  not reproduced.
* ``GET /connections/{id}?provider_config_key=``: the Freshservice connection body
  from ``tests/services/fixtures/freshservice/nango_connection.json`` with the tags
  of the session that authorized it. Like Nango's connection read, it also carries
  ``credentials`` (BASIC: the API key as ``username``, password ``X`` per Nango's
  providers.yaml). The value is a synthetic sentinel (``--credential-sentinel``) so a
  test can prove it never leaves Gravitre's connector code.
* ``GET|PUT /proxy/api/v2/tickets/{id}``: Freshservice API v2 "View a Ticket" /
  "Update a Ticket" from ``ticket_view.json``. Requires ``Connection-Id`` and
  ``Provider-Config-Key`` of an authorized connection.
* ``GET /proxy/api/v2/tickets/{id}/activities``: Freshservice API v2 "View all Ticket
  Activities", the fixed synthetic body in ``ticket_activities.json`` (step 1 of the
  SLA Rescue Play). Same connection checks; read-only.

Every provider read is recorded in ``reads`` as ``{connection_id, ticket_id, resource}``
with ``resource`` ``"ticket"`` or ``"activities"``.

Operator surface (the test driver, never the backend):

* ``POST /_fixture/authorize {"token", "subdomain"?}``: stands in for the end user
  finishing Nango Connect. Creates the connection and delivers a signed
  ``type=auth, operation=creation`` webhook (HMAC-SHA256 hex of the raw body in
  ``X-Nango-Hmac-Sha256``) to ``--webhook-url``. Returns the delivery status and,
  with no webhook URL, the payload and signature to deliver yourself.
* ``POST /_fixture/mutate {"ticket"?, "subdomain"?, "tags"?}``: moves provider
  state after approval, for the refusal cases.
* ``GET /_fixture/state``: provider-side readback (writes, reads, connections).
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import json
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

FIXTURES = Path(__file__).resolve().parents[1] / "services" / "fixtures" / "freshservice"
INTEGRATION = "freshservice"
_TICKET_PATH = re.compile(r"^/proxy/api/v2/tickets/(\d+)$")
_ACTIVITIES_PATH = re.compile(r"^/proxy/api/v2/tickets/(\d+)/activities$")


def _load(name: str) -> dict[str, Any]:
    body = json.loads((FIXTURES / name).read_text())
    body.pop("_source", None)
    return body


class FixtureState:
    def __init__(self, *, secret: str, signing_key: str, webhook_url: str | None,
                 credential_sentinel: str = "fixture-api-key-not-a-secret"):
        self.secret, self.signing_key, self.webhook_url = secret, signing_key, webhook_url
        self.credential_sentinel = credential_sentinel
        self.lock = threading.Lock()
        self.sessions: dict[str, dict[str, Any]] = {}
        self.connections: dict[str, dict[str, Any]] = {}
        self.ticket = _load("ticket_view.json")
        self.activities = _load("ticket_activities.json")
        self.writes: list[dict[str, Any]] = []
        self.reads: list[dict[str, Any]] = []

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return copy.deepcopy({"writes": self.writes, "reads": self.reads,
                                  "connections": list(self.connections.values()), "ticket": self.ticket})


def _handler(state: FixtureState):
    class Handler(BaseHTTPRequestHandler):
        server_version = "nango-freshservice-fixture"

        def log_message(self, *_args):  # keep CI output to the assertions
            return

        def _json(self, status: int, body: Any) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            data = json.loads(self.rfile.read(length) or b"{}")
            return data if isinstance(data, dict) else {}

        def _authorized(self) -> bool:
            if self.headers.get("Authorization") == f"Bearer {state.secret}":
                return True
            self._json(401, {"error": {"code": "unauthorized"}})
            return False

        def _connection(self) -> dict[str, Any] | None:
            conn = state.connections.get(self.headers.get("Connection-Id") or "")
            if conn is None or conn["provider_config_key"] != self.headers.get("Provider-Config-Key"):
                self._json(404, {"error": {"code": "unknown_connection"}})
                return None
            return conn

        def do_POST(self):  # noqa: N802
            path = urlparse(self.path).path
            if path.startswith("/_fixture/"):
                return self._operator(path, self._body())
            if not self._authorized():
                return None
            if path in ("/connect/sessions", "/connect/sessions/reconnect"):
                body = self._body()
                with state.lock:
                    token = f"fixture-session-{len(state.sessions) + 1}"
                    state.sessions[token] = {"tags": dict(body.get("tags") or {}),
                                             "connection_id": body.get("connection_id"),
                                             "integrations": body.get("allowed_integrations")
                                             or [body.get("integration_id")]}
                return self._json(201, {"data": {"token": token, "expires_at": "2099-01-01T00:00:00Z"}})
            return self._json(404, {"error": {"code": "not_found"}})

        def do_GET(self):  # noqa: N802
            url = urlparse(self.path)
            if url.path == "/_fixture/state":
                return self._json(200, state.snapshot())
            if not self._authorized():
                return None
            if url.path == "/integrations":
                return self._json(200, {"data": [
                    {"unique_key": INTEGRATION, "provider": INTEGRATION, "missing_fields": []}]})
            if url.path.startswith("/connections/"):
                conn = state.connections.get(unquote(url.path[len("/connections/"):]))
                key = (parse_qs(url.query).get("provider_config_key") or [""])[0]
                if conn is None or conn["provider_config_key"] != key:
                    return self._json(404, {"error": {"code": "unknown_connection"}})
                return self._json(200, conn)
            for pattern, resource in ((_TICKET_PATH, "ticket"), (_ACTIVITIES_PATH, "activities")):
                match = pattern.match(url.path)
                if match is None:
                    continue
                if (conn := self._connection()) is None:
                    return None
                with state.lock:
                    state.reads.append({"connection_id": conn["connection_id"], "ticket_id": int(match[1]),
                                        "resource": resource})
                    if int(match[1]) != state.ticket["ticket"]["id"]:
                        return self._json(404, {"fixture": "ticket not in this fixture; error body not modeled"})
                    return self._json(200, state.ticket if resource == "ticket" else state.activities)
            return self._json(404, {"error": {"code": "not_found"}})

        def do_PUT(self):  # noqa: N802
            if not self._authorized():
                return None
            match = _TICKET_PATH.match(urlparse(self.path).path)
            if not match or (conn := self._connection()) is None:
                return None if match else self._json(404, {"error": {"code": "not_found"}})
            body = self._body()
            with state.lock:
                if int(match[1]) != state.ticket["ticket"]["id"]:
                    return self._json(404, {"fixture": "ticket not in this fixture; error body not modeled"})
                state.ticket["ticket"].update({k: v for k, v in body.items() if k == "status"})
                state.ticket["ticket"]["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                state.writes.append({"connection_id": conn["connection_id"], "ticket_id": int(match[1]),
                                     # Bind the effect to the account at dispatch, not a later connection lookup.
                                     "account": conn["connection_config"].get("subdomain"), "body": body})
                return self._json(200, {"ticket": copy.deepcopy(state.ticket["ticket"])})

        def _operator(self, path: str, body: dict[str, Any]):
            if path == "/_fixture/authorize":
                session = state.sessions.get(str(body.get("token") or ""))
                if session is None:
                    return self._json(404, {"error": "unknown session"})
                connection = _load("nango_connection.json")
                connection_id = session["connection_id"] or f"nango-connection-{len(state.connections) + 1}"
                connection.update({"connection_id": connection_id, "provider_config_key": INTEGRATION,
                                   "tags": dict(session["tags"])})
                connection["credentials"] = {"type": "BASIC", "username": state.credential_sentinel,
                                             "password": "X"}
                connection["connection_config"]["subdomain"] = str(body.get("subdomain")
                                                                   or connection["connection_config"]["subdomain"])
                with state.lock:
                    state.connections[connection_id] = connection
                payload = {"type": "auth", "operation": "override" if session["connection_id"] else "creation",
                           "success": True, "connectionId": connection_id, "providerConfigKey": INTEGRATION,
                           "provider": INTEGRATION, "authMode": "BASIC", "tags": dict(session["tags"])}
                raw = json.dumps(payload).encode()
                signature = hmac.new(state.signing_key.encode(), raw, hashlib.sha256).hexdigest()
                delivered = None
                if state.webhook_url:
                    request = urllib.request.Request(state.webhook_url, data=raw, method="POST", headers={
                        "Content-Type": "application/json", "X-Nango-Hmac-Sha256": signature})
                    try:
                        with urllib.request.urlopen(request, timeout=30) as response:
                            delivered = response.status
                    except urllib.error.HTTPError as exc:
                        delivered = exc.code
                return self._json(200, {"connection_id": connection_id, "delivered": delivered,
                                        "payload": payload, "signature": signature})
            if path == "/_fixture/mutate":
                with state.lock:
                    state.ticket["ticket"].update(body.get("ticket") or {})
                    for conn in state.connections.values():
                        if body.get("subdomain"):
                            conn["connection_config"]["subdomain"] = body["subdomain"]
                        conn["tags"].update(body.get("tags") or {})
                return self._json(200, state.snapshot())
            return self._json(404, {"error": "not_found"})

    return Handler


def start(*, secret: str, signing_key: str, webhook_url: str | None = None,
          port: int = 0, credential_sentinel: str = "fixture-api-key-not-a-secret") -> tuple[ThreadingHTTPServer, FixtureState]:
    """Start on 127.0.0.1 in a daemon thread; ``server.server_address[1]`` is the port."""
    state = FixtureState(secret=secret, signing_key=signing_key, webhook_url=webhook_url,
                         credential_sentinel=credential_sentinel)
    server = ThreadingHTTPServer(("127.0.0.1", port), _handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--port", type=int, default=18555)
    parser.add_argument("--secret", required=True)
    parser.add_argument("--signing-key", required=True)
    parser.add_argument("--webhook-url")
    parser.add_argument("--credential-sentinel", default="fixture-api-key-not-a-secret")
    args = parser.parse_args()
    server, _ = start(secret=args.secret, signing_key=args.signing_key, webhook_url=args.webhook_url,
                      port=args.port, credential_sentinel=args.credential_sentinel)
    print(f"nango-freshservice fixture on http://127.0.0.1:{server.server_address[1]}", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
