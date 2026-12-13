"""HARNESS-SIDE network redirect for S2: HubSpot's API host -> the loopback S2 fixture.

Disposable qualification only. The product code is unchanged: it still builds
``https://api.hubapi.com/...`` URLs (CRM, OAuth token exchange, token introspection). This hook
rewrites only requests whose host is ``api.hubapi.com`` to the fixture's loopback base before
httpx selects a transport, so every other host still goes through the deny-all egress proxy.

Each rewrite is counted in ``REDIRECTS`` (host and path only) so the evidence can show which
calls were redirected. Activate in every Python process of the run by putting this folder on
``PYTHONPATH`` together with ``S2_HUBSPOT_FIXTURE=<base url>`` (``sitecustomize.py`` calls
``install``), or call ``install(base)`` directly.
"""
from __future__ import annotations

import os
from urllib.parse import urlparse

HOSTS = {"api.hubapi.com"}
REDIRECTS: list[dict[str, str]] = []
_installed = {"base": None}


def _rewrite(request, base: str) -> None:
    if request.url.host not in HOSTS:
        return
    target = urlparse(base)
    REDIRECTS.append({"host": request.url.host, "path": request.url.path})
    request.url = request.url.copy_with(scheme=target.scheme, host=target.hostname, port=target.port)
    request.headers["Host"] = f"{target.hostname}:{target.port}"


def install(base: str | None = None) -> bool:
    base = base or os.environ.get("S2_HUBSPOT_FIXTURE")
    if not base or _installed["base"]:
        return bool(_installed["base"])
    parsed = urlparse(base)
    if parsed.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError("the S2 HubSpot redirect only targets a loopback fixture")
    import httpx
    orig_send, orig_async_send = httpx.Client.send, httpx.AsyncClient.send

    def send(self, request, *a, **k):
        _rewrite(request, base)
        return orig_send(self, request, *a, **k)

    async def async_send(self, request, *a, **k):
        _rewrite(request, base)
        return await orig_async_send(self, request, *a, **k)

    httpx.Client.send, httpx.AsyncClient.send = send, async_send
    _installed["base"] = base
    return True
