"""Acceptance-only read bridge for a synthetic witness inside a network namespace."""
import json
import os
import socket
import socketserver
from pathlib import Path
from threading import Thread
from uuid import UUID
from dataclasses import asdict

import httpx
from acceptance_auth import CurrentMembership
from reviewer_access import ACCEPTANCE_ISSUER, Denied

LIMIT = 12000


def serve(path, reader):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(10)
            answer = None
            try:
                raw = self.rfile.readline(LIMIT + 1)
                if len(raw) > LIMIT:
                    raise ValueError()
                data = json.loads(raw)
                if set(data) == {"bearer"}:
                    answer = reader.identity(data["bearer"])
                elif set(data) == {"subject", "workspace"}:
                    member = reader.membership(UUID(data["workspace"]), UUID(data["subject"]))
                    if member:
                        answer = {**asdict(member), "workspace": str(member.workspace), "subject": str(member.subject)}
            except (OSError, ValueError, TypeError, Denied):
                pass
            self.wfile.write(json.dumps(answer, separators=(",", ":")).encode() + b"\n")
    server = socketserver.UnixStreamServer(path, Handler)
    os.chmod(path, 0o660)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


class CheckpointReads:
    def __init__(self, path):
        self._path = path

    def read(self, value):
        try:
            with socket.socket(socket.AF_UNIX) as conn:
                conn.settimeout(8)
                conn.connect(self._path)
                conn.sendall(json.dumps(value).encode() + b"\n")
                with conn.makefile("rb") as stream:
                    raw = stream.readline(LIMIT + 1)
                if len(raw) <= LIMIT:
                    return json.loads(raw)
        except (OSError, ValueError):
            pass
        return None

    def transport(self, req):
        if req.method != "GET" or str(req.url) != ACCEPTANCE_ISSUER + "/user":
            return httpx.Response(403)
        header = req.headers.get("authorization", "")
        if not header.startswith("Bearer "):
            return httpx.Response(403)
        result = self.read({"bearer": header[7:]})
        return httpx.Response(200, json=result) if type(result) is dict else httpx.Response(403)

    def membership(self, workspace, subject):
        result = self.read({"workspace": str(workspace), "subject": str(subject)})
        if result:
            return CurrentMembership(UUID(result["workspace"]), UUID(result["subject"]),
                                     result["active"], result["role"], result["privileged"])
        return None
