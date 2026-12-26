import { readdirSync, readFileSync, statSync } from "node:fs"
import path from "node:path"
import { afterEach, describe, expect, it, vi } from "vitest"
import { NextRequest } from "next/server"
import { PRODUCTION_BACKEND_URL } from "@/lib/public-urls"

/**
 * DEC-017: a deployed build must never send a request to its own localhost because FASTAPI_BASE_URL
 * is absent. The shared voice and backend proxies were repaired; three routes kept private
 * resolvers that still fell back to localhost:8000 in production (Voice TTS, Voice STT, the public
 * OpenAPI export). Every server-side caller now goes through the one resolver.
 */
afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.resetModules()
})

function captureFetch(reply: () => Response) {
  const urls: string[] = []
  vi.stubGlobal("fetch", vi.fn(async (url: string | URL) => { urls.push(String(url)); return reply() }))
  return urls
}
const json = (body: unknown) => () => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } })
const post = (url: string, body: BodyInit) => new NextRequest(url, { method: "POST", body, headers: { authorization: "Bearer t", "x-org-id": "org", "x-environment": "production", "content-type": "application/json" } })

const callers = [
  { name: "Voice TTS", run: async () => (await import("@/app/api/voice/tts/route")).POST(post("https://gravitre.app/api/voice/tts", JSON.stringify({ text: "hi" }))), reply: () => new Response(new Blob(["mp3"]), { status: 200, headers: { "content-type": "audio/mpeg" } }) },
  { name: "Voice STT", run: async () => (await import("@/app/api/voice/stt/route")).POST(post("https://gravitre.app/api/voice/stt", "audio")), reply: json({ transcript: "hi" }) },
  { name: "OpenAPI export", run: async () => (await import("@/app/(marketing)/docs/api/openapi.json/route")).GET(), reply: json({ openapi: "3.1.0", paths: {} }) },
]

describe("DEC-017: no server-side caller reaches localhost in a deployed build", () => {
  for (const caller of callers) {
    it(`${caller.name}: deployed without FASTAPI_BASE_URL uses the canonical backend`, async () => {
      vi.stubEnv("NODE_ENV", "production")
      vi.stubEnv("FASTAPI_BASE_URL", "")
      const urls = captureFetch(caller.reply)
      await caller.run()
      expect(urls).toHaveLength(1)
      expect(urls[0].startsWith(`${PRODUCTION_BACKEND_URL}/`)).toBe(true)
    })

    it(`${caller.name}: the not-yet-live api.gravitre.app alias resolves to the canonical backend`, async () => {
      vi.stubEnv("NODE_ENV", "production")
      vi.stubEnv("FASTAPI_BASE_URL", "https://api.gravitre.app")
      const urls = captureFetch(caller.reply)
      await caller.run()
      expect(urls[0].startsWith(`${PRODUCTION_BACKEND_URL}/`)).toBe(true)
    })

    it(`${caller.name}: control, local development without an origin keeps localhost`, async () => {
      vi.stubEnv("NODE_ENV", "development")
      vi.stubEnv("FASTAPI_BASE_URL", "")
      const urls = captureFetch(caller.reply)
      await caller.run()
      expect(urls[0].startsWith("http://localhost:8000/")).toBe(true)
    })
  }

  const bearer = { authorization: "Bearer t", "x-org-id": "org" }
  const get = (path: string) => new NextRequest(`https://gravitre.app${path}`, { headers: bearer })
  const params = { params: Promise.resolve({ id: "11111111-2222-4333-8444-555555555555" }) }
  const chatBody = JSON.stringify({ message: "hi", messages: [{ role: "user", content: "hi" }] })
  const id = "11111111-2222-4333-8444-555555555555"
  const send = (path: string, body = "{}") => post(`https://gravitre.app${path}`, body)
  const routes = [
    { name: "Chat", method: "POST", run: async () => (await import("@/app/api/chat/route")).POST(send("/api/chat", chatBody)) },
    { name: "Notification stream", method: "GET", run: async () => (await import("@/app/api/notifications/stream/route")).GET(get("/api/notifications/stream")) },
    { name: "Metrics export", method: "GET", run: async () => (await import("@/app/api/metrics/export/route")).GET(get("/api/metrics/export")) },
    { name: "Connector delete", method: "POST", run: async () => (await import("@/app/api/connectors/[id]/delete/route")).POST(send(`/api/connectors/${id}/delete`), params) },
    { name: "Approvals", method: "GET", run: async () => (await import("@/app/api/approvals/route")).GET(get("/api/approvals")) },
    { name: "Approval delegates", method: "GET", run: async () => (await import("@/app/api/approvals/delegates/route")).GET(get("/api/approvals/delegates")) },
    { name: "Approve", method: "POST", run: async () => (await import("@/app/api/approvals/[id]/approve/route")).POST(send(`/api/approvals/${id}/approve`), params) },
    { name: "Reject", method: "POST", run: async () => (await import("@/app/api/approvals/[id]/reject/route")).POST(send(`/api/approvals/${id}/reject`), params) },
    { name: "Goal templates", method: "GET", run: async () => (await import("@/app/api/goals/templates/route")).GET(get("/api/goals/templates")) },
    { name: "Operator sessions", method: "GET", run: async () => (await import("@/app/api/operators/sessions/route")).GET(get("/api/operators/sessions")) },
    { name: "Operator session create", method: "POST", run: async () => (await import("@/app/api/operators/sessions/route")).POST(send("/api/operators/sessions")) },
    { name: "Operator session", method: "GET", run: async () => (await import("@/app/api/operators/sessions/[id]/route")).GET(get(`/api/operators/sessions/${id}`), params) },
    { name: "Operator session task", method: "POST", run: async () => (await import("@/app/api/operators/sessions/[id]/task/route")).POST(send(`/api/operators/sessions/${id}/task`, JSON.stringify({ task: "x" })), params) },
  ]
  function captureCalls(status: number) {
    const calls: { url: string; method: string; auth: string | null }[] = []
    vi.stubGlobal("fetch", vi.fn(async (url: string | URL, init?: RequestInit) => {
      calls.push({ url: String(url), method: init?.method ?? "GET", auth: new Headers(init?.headers).get("authorization") })
      return new Response(JSON.stringify({ detail: "upstream" }), { status, headers: { "content-type": "application/json" } })
    }))
    return calls
  }
  for (const route of routes) {
    for (const origin of ["", "https://api.gravitre.app"]) {
      it(`${route.name}: deployed with ${origin || "no origin"} makes one canonical call as the caller`, async () => {
        vi.stubEnv("NODE_ENV", "production")
        vi.stubEnv("FASTAPI_BASE_URL", origin)
        const calls = captureCalls(200)
        const response = await route.run()
        expect(response.status).toBe(200)
        expect(calls).toHaveLength(1)
        expect(calls[0].url.startsWith(`${PRODUCTION_BACKEND_URL}/`)).toBe(true)
        expect(calls[0]).toMatchObject({ method: route.method, auth: "Bearer t" })
      })
    }

    it(`${route.name}: a failure from a reached backend is not reported as missing configuration`, async () => {
      vi.stubEnv("NODE_ENV", "production")
      vi.stubEnv("FASTAPI_BASE_URL", "")
      const calls = captureCalls(500)
      const response = await route.run()
      expect(calls).toHaveLength(1)
      expect(response.status).toBe(500)
      expect(await response.text()).not.toMatch(/not configured|not set/)
    })

    it(`${route.name}: control, local development without an origin calls nothing`, async () => {
      vi.stubEnv("NODE_ENV", "development")
      vi.stubEnv("FASTAPI_BASE_URL", "")
      const calls = captureCalls(200)
      const response = await route.run()
      expect(calls).toEqual([])
      expect(response.status).toBeGreaterThanOrEqual(500)
    })

    it(`${route.name}: demo mode in a production build never calls the backend`, async () => {
      vi.stubEnv("NODE_ENV", "production")
      vi.stubEnv("FASTAPI_BASE_URL", "")
      vi.stubEnv("ALLOW_DEMO_RUNTIME_FALLBACK", "1")
      vi.stubEnv("VERCEL_ENV", "")
      const calls = captureCalls(200)
      await route.run()
      expect(calls).toEqual([])
    })
  }

  it("Vercel production ignores the demo mode flag", async () => {
    vi.stubEnv("NODE_ENV", "production")
    vi.stubEnv("FASTAPI_BASE_URL", "")
    vi.stubEnv("ALLOW_DEMO_RUNTIME_FALLBACK", "1")
    vi.stubEnv("VERCEL_ENV", "production")
    const calls = captureCalls(200)
    await routes[0].run()
    expect(calls).toHaveLength(1)
  })

  for (const mode of ["deployed", "demo"]) {
    it(`RAG search (${mode}): the caller's query reaches the local search when the backend has no answer`, async () => {
      vi.stubEnv("NODE_ENV", "production")
      vi.stubEnv("FASTAPI_BASE_URL", "")
      vi.stubEnv("VERCEL_ENV", "")
      vi.stubEnv("ALLOW_DEMO_RUNTIME_FALLBACK", mode === "demo" ? "1" : "")
      const table = (rows: unknown[]) => {
        const query: Record<string, unknown> = {}
        for (const step of ["select", "eq", "ilike", "limit", "in"]) query[step] = () => query
        query.then = (resolve: (value: unknown) => unknown) => resolve({ data: rows, error: null })
        return query
      }
      vi.doMock("@/lib/supabase/server", () => ({
        resolveOrgId: async () => "org",
        createSupabaseRouteClient: () => ({
          from: (name: string) => table(name === "rag_chunks" ? [{ content: "refund policy text", source_id: "s1" }] : [{ id: "s1", title: "Doc" }]),
        }),
      }))
      try {
        const calls = captureCalls(404)
        const response = await (await import("@/app/api/rag/route")).POST(send("/api/rag", JSON.stringify({ query: "refund" })))
        expect((await response.json()).results).toMatchObject([{ content: "refund policy text", source: "Doc" }])
        expect(calls).toHaveLength(mode === "demo" ? 0 : 1)
      } finally {
        vi.doUnmock("@/lib/supabase/server")
      }
    })
  }

  it("only the shared modules read the backend origin from the environment", () => {
    const root = path.resolve(__dirname, "../..")
    const found: string[] = []
    const walk = (dir: string) => {
      for (const name of readdirSync(dir)) {
        if (["node_modules", ".next", "__tests__"].includes(name) || name.startsWith(".")) continue
        const full = path.join(dir, name)
        if (statSync(full).isDirectory()) walk(full)
        else if (/\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name) && /process\.env\.FASTAPI_BASE_URL/.test(readFileSync(full, "utf8"))) {
          found.push(path.relative(root, full).split(path.sep).join("/"))
        }
      }
    }
    for (const dir of ["app", "lib", "components", "hooks"]) walk(path.join(root, dir))
    expect(found.sort()).toEqual(["lib/backend-proxy.ts", "lib/demo-runtime-fallback.ts", "lib/public-urls.ts", "lib/run-action-proxy.ts"])
  })

  it("no module keeps a private localhost fallback outside the shared resolver", () => {
    const root = path.resolve(__dirname, "../..")
    const found: string[] = []
    const walk = (dir: string) => {
      for (const name of readdirSync(dir)) {
        if (["node_modules", ".next", "__tests__"].includes(name) || name.startsWith(".")) continue
        const full = path.join(dir, name)
        if (statSync(full).isDirectory()) walk(full)
        else if (/\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name) && /localhost:8000/.test(readFileSync(full, "utf8"))) {
          found.push(path.relative(root, full).split(path.sep).join("/"))
        }
      }
    }
    for (const dir of ["app", "lib", "components", "hooks"]) walk(path.join(root, dir))
    expect(found).toEqual(["lib/public-urls.ts"])
  })
})
