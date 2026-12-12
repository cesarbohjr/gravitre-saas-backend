"""Disposable HTTPS front on :443: 127.0.0.1 (qa-web.gravitre.app) -> :3000, 127.0.0.2 (qa-api.gravitre.app) -> :8000."""
import asyncio, ssl, sys
BY_IP = {"127.0.0.1": 3000, "127.0.0.2": 8000}
ROUTES = {"qa-web.gravitre.app": 3000, "qa-api.gravitre.app": 8000}
d = sys.argv[1]
ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
ctx.load_cert_chain(f"{d}/site.crt", f"{d}/site.key")
seen = {}
def sni(sock, name, _ctx):
    seen[id(sock)] = name
ctx.sni_callback = sni
async def pipe(r, w):
    try:
        while (b := await r.read(65536)):
            w.write(b); await w.drain()
    except Exception:
        pass
    finally:
        try: w.close()
        except Exception: pass
async def handle(cr, cw):
    port = BY_IP.get(cw.get_extra_info("sockname")[0])
    if not port:
        cw.close(); return
    ur, uw = await asyncio.open_connection("127.0.0.1", port)
    if port == 3000:
        # Next dev refuses its HMR websocket from a non-localhost Origin (allowedDevOrigins). Dev-only
        # harness shim: present a localhost Origin on that one upgrade request; nothing else is touched.
        try:
            head = await cr.readuntil(b"\r\n\r\n")
        except Exception:
            head = await cr.read(65536)
        if head.startswith(b"GET /_next/") and b"upgrade: websocket" in head.lower():
            lines = [l for l in head.split(b"\r\n")]
            lines = [b"Origin: http://localhost:3000" if l.lower().startswith(b"origin:") else l for l in lines]
            head = b"\r\n".join(lines)
        uw.write(head); await uw.drain()
    await asyncio.gather(pipe(cr, uw), pipe(ur, cw))
async def main():
    a = await asyncio.start_server(handle, "127.0.0.1", 443, ssl=ctx)
    b = await asyncio.start_server(handle, "127.0.0.2", 443, ssl=ctx)
    await asyncio.gather(a.serve_forever(), b.serve_forever())
asyncio.run(main())
