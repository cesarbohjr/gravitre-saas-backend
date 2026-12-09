import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http"
import type { AddressInfo } from "node:net"

import { NextRequest } from "next/server"
import { afterEach, describe, expect, it, vi } from "vitest"

import { POST } from "@/app/api/voice/session/turn/route"

/**
 * DEC-016 over a real loopback HTTP server (no fetch double): the Voice session turn proxy must
 * never hand the browser a 200 with nothing in it, must not lose the first NDJSON frame while it
 * checks, and must not retry. Every case counts the upstream requests.
 */
type Handler = (req: IncomingMessage, res: ServerResponse) => void
let server: Server | null = null
afterEach(async () => {
  vi.unstubAllEnvs()
  server?.closeAllConnections()
  await new Promise<void>((r) => (server ? server.close(() => r()) : r()))
  server = null
})

async function upstream(handler: Handler) {
  const seen = { requests: 0, closed: 0, bodies: [] as string[], auth: [] as (string | undefined)[] }
  server = createServer((req, res) => {
    seen.requests += 1
    seen.auth.push(req.headers.authorization)
    let b = ""
    req.on("data", (c) => (b += c))
    req.on("end", () => { seen.bodies.push(b); handler(req, res) })
    res.on("close", () => (seen.closed += 1))
  })
  await new Promise<void>((r) => server!.listen(0, "127.0.0.1", () => r()))
  const { port } = server.address() as AddressInfo
  vi.stubEnv("FASTAPI_BASE_URL", `http://127.0.0.1:${port}`)
  return seen
}

const turn = (signal?: AbortSignal) =>
  new NextRequest("https://gravitre.app/api/voice/session/turn", {
    method: "POST", body: JSON.stringify({ text: "hi" }), signal,
    headers: { authorization: "Bearer t", "x-org-id": "org_a", "x-environment": "production" },
  })
const ndjson = { "content-type": "application/x-ndjson" }
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms))
const F1 = '{"type":"transcript","text":"Checking"}\n'
const F2 = '{"type":"final","text":"Done"}\n'

describe("DEC-016: an upstream 200 with zero bytes is unavailable, not an empty answer", () => {
  it("200 with content-length 0", async () => {
    const seen = await upstream((_q, res) => { res.writeHead(200, { ...ndjson, "content-length": "0" }); res.end() })
    const res = await POST(turn())
    expect(res.status).toBe(502)
    expect(await res.json()).toMatchObject({ error: "Voice service unavailable" })
    expect(seen.requests).toBe(1)
  })
  it("200, chunked, closed without a frame", async () => {
    const seen = await upstream((_q, res) => { res.writeHead(200, { ...ndjson, "transfer-encoding": "chunked" }); res.flushHeaders(); setTimeout(() => res.end(), 50) })
    const res = await POST(turn())
    expect(res.status).toBe(502)
    expect(await res.json()).toMatchObject({ error: "Voice service unavailable" })
    expect(seen.requests).toBe(1)
  })
  it("200, then the connection drops before any byte", async () => {
    const seen = await upstream((_q, res) => { res.writeHead(200, ndjson); res.flushHeaders(); setTimeout(() => res.socket?.destroy(), 50) })
    const res = await POST(turn())
    expect(res.status).toBe(502)
    expect(seen.requests).toBe(1)
  })
  it("the backend doesn't answer at all", async () => {
    await upstream(() => undefined)
    const port = new URL(process.env.FASTAPI_BASE_URL!).port
    await new Promise<void>((r) => server!.close(() => r())); server = null
    vi.stubEnv("FASTAPI_BASE_URL", `http://127.0.0.1:${port}`)
    const res = await POST(turn())
    expect(res.status).toBe(502)
  })
})

describe("DEC-016: streamed output is passed on whole", () => {
  it("a first frame that arrives late is still the first thing the caller reads", async () => {
    const seen = await upstream((_q, res) => { res.writeHead(200, ndjson); res.flushHeaders(); setTimeout(() => res.write(F1), 300); setTimeout(() => res.end(F2), 400) })
    const res = await POST(turn())
    expect(res.status).toBe(200)
    expect(res.headers.get("content-type")).toBe("application/x-ndjson")
    expect(await res.text()).toBe(F1 + F2)
    expect(seen.requests).toBe(1)
  })
  it("many frames, in order, nothing dropped or repeated", async () => {
    const frames = Array.from({ length: 20 }, (_, i) => `{"type":"delta","i":${i}}\n`)
    const seen = await upstream(async (_q, res) => { res.writeHead(200, ndjson); for (const f of frames) { res.write(f); await wait(5) } res.end() })
    const res = await POST(turn())
    expect(await res.text()).toBe(frames.join(""))
    expect(seen.requests).toBe(1)
    expect(seen.auth).toEqual(["Bearer t"])
  })
  it("a refusal keeps its status and is not retried", async () => {
    const seen = await upstream((_q, res) => { res.writeHead(403, { "content-type": "application/json" }); res.end('{"detail":"forbidden"}') })
    const res = await POST(turn())
    expect(res.status).toBe(403)
    expect(await res.json()).toMatchObject({ detail: '{"detail":"forbidden"}' })
    expect(seen.requests).toBe(1)
  })
  it("the caller cancelling mid-stream closes the upstream request, once, with no retry", async () => {
    const seen = await upstream((_q, res) => { res.writeHead(200, ndjson); res.write(F1); /* never ends on its own */ })
    const ac = new AbortController()
    const res = await POST(turn(ac.signal))
    const reader = res.body!.getReader()
    const first = new TextDecoder().decode((await reader.read()).value)
    expect(first).toBe(F1)
    await reader.cancel()
    ac.abort()
    await expect.poll(() => seen.closed, { timeout: 2000 }).toBe(1)
    await wait(100)
    expect(seen.requests).toBe(1)
  })
})
