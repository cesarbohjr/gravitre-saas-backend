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
  const configuredOnly = [
    { name: "Chat", run: async () => (await import("@/app/api/chat/route")).POST(post("https://gravitre.app/api/chat", chatBody)) },
    { name: "Notification stream", run: async () => (await import("@/app/api/notifications/stream/route")).GET(get("/api/notifications/stream")) },
    { name: "Metrics export", run: async () => (await import("@/app/api/metrics/export/route")).GET(get("/api/metrics/export")) },
    { name: "Connector delete", run: async () => (await import("@/app/api/connectors/[id]/delete/route")).POST(post("https://gravitre.app/api/connectors/x/delete", "{}"), params) },
    { name: "Approvals", run: async () => (await import("@/app/api/approvals/route")).GET(get("/api/approvals")) },
    { name: "Approve", run: async () => (await import("@/app/api/approvals/[id]/approve/route")).POST(post("https://gravitre.app/api/approvals/x/approve", "{}"), params) },
    { name: "Goal templates", run: async () => (await import("@/app/api/goals/templates/route")).GET(get("/api/goals/templates")) },
    { name: "Operator sessions", run: async () => (await import("@/app/api/operators/sessions/route")).GET(get("/api/operators/sessions")) },
  ]
  for (const caller of configuredOnly) {
    for (const origin of ["", "https://api.gravitre.app"]) {
      it(`${caller.name}: deployed with ${origin || "no origin"} uses the canonical backend`, async () => {
        vi.stubEnv("NODE_ENV", "production")
        vi.stubEnv("FASTAPI_BASE_URL", origin)
        const urls = captureFetch(json({}))
        await caller.run()
        expect(urls.length).toBeGreaterThan(0)
        expect(urls.every((url) => url.startsWith(`${PRODUCTION_BACKEND_URL}/`))).toBe(true)
      })
    }

    it(`${caller.name}: control, local development without an origin calls nothing`, async () => {
      vi.stubEnv("NODE_ENV", "development")
      vi.stubEnv("FASTAPI_BASE_URL", "")
      const urls = captureFetch(json({}))
      const response = await caller.run()
      expect(urls).toEqual([])
      expect(response.status).toBeGreaterThanOrEqual(500)
    })
  }

  it("local demo mode never calls the backend, and is off on Vercel production", async () => {
    vi.stubEnv("NODE_ENV", "production")
    vi.stubEnv("FASTAPI_BASE_URL", "")
    vi.stubEnv("ALLOW_DEMO_RUNTIME_FALLBACK", "1")
    const { isBackendAvailable } = await import("@/lib/demo-runtime-fallback")
    vi.stubEnv("VERCEL_ENV", "")
    expect(isBackendAvailable()).toBe(false)
    vi.stubEnv("VERCEL_ENV", "production")
    expect(isBackendAvailable()).toBe(true)
  })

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
