"""Relay only the reviewer's four existing operations to one private socket."""
import json
from pathlib import Path
from uuid import UUID

import httpx
from websockets.asyncio.client import connect

from witness_relay import MAX_ORIGINAL, TOKEN, operation, payload_valid, relay_origin


class NoRedirectConnect(connect):
    def process_redirect(self, exc):
        return exc


async def native_response(client, session, packet):
    fields = {"id","method","phase","arm","action","bearer","payload"}
    if type(packet) is not dict or set(packet) != fields:
        raise ValueError("witness request schema")
    request_id = str(UUID(packet["id"]))
    method, phase, arm, action, token, value = (
        packet[k] for k in ("method","phase","arm","action","bearer","payload"))
    if not (all(type(x) is str for x in (method,phase,action,token))
            and (arm is None or type(arm) is str)
            and operation(phase,arm,action,method) and payload_valid(action,value)
            and len(token)<=8192 and TOKEN.fullmatch(token)):
        raise ValueError("witness request rejected")
    path = f"/rehearsal/{session}/{phase}/" + (f"{arm}/" if arm else "") + action
    headers = {"Authorization":"Bearer "+token}
    body = {}
    if method == "POST":
        headers["Content-Type"] = "application/json"
        body["content"] = json.dumps(value,separators=(",",":"))
    async with client.stream(method,path,headers=headers,**body) as response:
        result = {"id":request_id,"status":response.status_code}
        if method=="GET" and response.status_code==200:
            raw=bytearray()
            async for part in response.aiter_bytes():
                if len(raw)+len(part)>MAX_ORIGINAL:
                    raise ValueError("witness response too large")
                raw.extend(part)
            result.update(body=raw.decode(), original=response.headers.get("x-rehearsal-original"),
                          bundle=response.headers.get("x-rehearsal-bundle"))
        return result


async def relay_worker(session: UUID, socket_path: Path, oidc: str, origin=None):
    """Connect outbound once; the caller must cancel the native run on loss."""
    if len(oidc)>8192 or not TOKEN.fullmatch(oidc):
        raise ValueError("workflow identity required")
    if not socket_path.is_absolute() or not socket_path.is_socket():
        raise ValueError("private native socket required")
    host = relay_origin(session, origin).removeprefix("https://")
    async with NoRedirectConnect(f"wss://{host}/internal/witness/{session}",
            additional_headers={"Authorization":"Bearer "+oidc}, proxy=None,
            open_timeout=7,max_size=12000,compression=None) as pipe:
        async with httpx.AsyncClient(base_url="http://native",
                transport=httpx.AsyncHTTPTransport(uds=str(socket_path)),
                follow_redirects=False,trust_env=False,timeout=6) as client:
            async for raw in pipe:
                result = await native_response(client,session,json.loads(raw))
                await pipe.send(json.dumps(result,separators=(",",":")))
