"""QA HTTP adapter for a running, isolated witness exchange; no launcher."""
import json
import re
from uuid import UUID

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from reviewer_access import Denied, authorize
from review_exchange import OriginalPending

HEADERS = {"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff",
           "Referrer-Policy":"no-referrer", "Content-Security-Policy":"default-src 'none'"}

def create_connected_view(identity, exchange):
    async def handle(request: Request):
        return await handle_operation(request, refusal=False)

    async def refuse(request: Request):
        return await handle_operation(request, refusal=True)

    async def handle_operation(request: Request, *, refusal: bool):
        try:
            headers=request.headers.getlist("authorization")
            if request.url.query or len(headers)!=1 or not headers[0].startswith("Bearer "):
                raise Denied("unauthenticated")
            session=UUID(request.path_params["session"])
            phase=request.path_params["phase"]
            arm=request.path_params.get("arm")
            reviewer=await run_in_threadpool(identity.actor,headers[0].removeprefix("Bearer "))
            acknowledgment = arm is None and not refusal
            authorize(identity.binding,reviewer,session=session,
                      operation="refuse" if refusal else "acknowledge" if acknowledgment else "inspect",
                      phase=phase,current_phase=exchange.phase())
            if request.method in {"GET","HEAD"}:
                if request.method!="GET":
                    return Response(status_code=405,headers=HEADERS)
                packet=await run_in_threadpool(exchange.read_original,session,phase,arm,reviewer.subject,wait_s=3)
                return Response(packet.payload,media_type="application/json",headers={
                    **HEADERS,"X-Rehearsal-Original":packet.raw_digest,
                    "X-Rehearsal-Bundle":packet.bundle_digest})
            if request.headers.get("content-type")!="application/json":
                raise Denied("invalid content")
            raw=bytearray()
            async for part in request.stream():
                if len(raw)+len(part)>256:
                    raise Denied("invalid content")
                raw.extend(part)
            value=json.loads(raw)
            if refusal:
                if value is not None:
                    raise Denied("invalid refusal")
                exchange.refuse(session, phase, reviewer.subject)
            elif acknowledgment:
                if type(value) is not list or len(value)!=2 or not all(is_digest(x) for x in value):
                    raise Denied("invalid acknowledgment")
                exchange.acknowledge(session,phase,reviewer.subject,value)
            else:
                if not is_digest(value):
                    raise Denied("invalid inspection")
                exchange.inspect(session,phase,arm,reviewer.subject,value)
            return Response(status_code=204,headers=HEADERS)
        except OriginalPending:
            return Response(status_code=425,headers=HEADERS)
        except (PermissionError,ValueError,KeyError):
            return JSONResponse({"error":"reviewer access refused"},status_code=403,headers=HEADERS)
    prefix="/rehearsal/{session}/{phase}"
    return Starlette(debug=False,routes=[
        Route(prefix+"/{arm}/originals",handle,methods=["GET"]),
        Route(prefix+"/{arm}/inspect",handle,methods=["POST"]),
        Route(prefix+"/acknowledge",handle,methods=["POST"]),
        Route(prefix+"/refuse",refuse,methods=["POST"]),
    ])

def is_digest(value):
    return type(value) is str and bool(re.fullmatch(r"[a-f0-9]{64}",value))
