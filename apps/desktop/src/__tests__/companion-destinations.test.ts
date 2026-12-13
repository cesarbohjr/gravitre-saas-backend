// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { parseHandoffLink, redeemHandoff, type HandoffLink } from "../lib/handoff"
import { belongsTo, isApprovedApiBase, isApprovedAppBase } from "../lib/session"
import { PRODUCTION_PROFILE, desktopProfile, type DesktopProfile } from "../lib/profile"

/**
 * Sign-in material and tokens go only to the build profile's own destinations (directive 7662315502).
 * All values are synthetic; nothing here reaches a network.
 */
const PROD_API = "https://gravitre-saas-backend-production.up.railway.app"
const H = "H".repeat(43)
const RELEASE = { dev: false }
const DEV = { dev: true }
const QA = desktopProfile({ VITE_GRAVITRE_PROFILE: "qa", VITE_GRAVITRE_QA_APP_BASE: "https://qa.example.test", VITE_GRAVITRE_QA_API_BASE: "https://qa-api.example.test" }) as DesktopProfile
const link = (scheme: string, extra = "") => `${scheme}://auth?handoff_id=${H}&org_id=org-x&code=ABC234${extra}`
const api = (v: string) => `&api_base=${encodeURIComponent(v)}`

const REFUSED_APIS = [
  "https://other-app.up.railway.app",
  "https://x.gravitre-saas-backend-production.up.railway.app",
  "https://gravitre-saas-backend-production.up.railway.app.example.test",
  "https://api.gravitre.app",
  "https://anything.gravitre.app",
  "https://gravitre.app",
  "http://gravitre-saas-backend-production.up.railway.app",
  "https://gravitre-saas-backend-production.up.railway.app:8443",
  "https://gravitre-saas-backend-production.up.railway.app/",
  "https://u:p@gravitre-saas-backend-production.up.railway.app",
  "http://localhost:8000",
  "http://127.0.0.1:8000",
  "https://example.test",
  "not a url",
]

describe("production sign-in: only the build profile's API", () => {
  it("accepts the profile's API, and with no api_base uses it", () => {
    expect(PRODUCTION_PROFILE.apiBase).toBe(PROD_API)
    expect(parseHandoffLink(link("gravitre", api(PROD_API)), PRODUCTION_PROFILE, RELEASE)?.apiBase).toBe(PROD_API)
    expect(parseHandoffLink(link("gravitre"), PRODUCTION_PROFILE, RELEASE)?.apiBase).toBe(PROD_API)
  })

  it.each(REFUSED_APIS)("refuses a link whose api_base is %s, so nothing is redeemed there", (value) => {
    expect(parseHandoffLink(link("gravitre", api(value)), PRODUCTION_PROFILE, RELEASE)).toBeNull()
    expect(isApprovedApiBase(value, PRODUCTION_PROFILE, RELEASE)).toBe(false)
  })

  it("the web app may be gravitre.app or www.gravitre.app; anything else falls back and is never an API", () => {
    for (const ok of ["https://gravitre.app", "https://www.gravitre.app"]) {
      expect(parseHandoffLink(link("gravitre", `&app_base=${encodeURIComponent(ok)}`), PRODUCTION_PROFILE, RELEASE)?.appBase).toBe(ok)
    }
    for (const other of ["https://other-app.up.railway.app", "https://anything.gravitre.app", "http://gravitre.app", "http://localhost:3000"]) {
      expect(isApprovedAppBase(other, PRODUCTION_PROFILE, RELEASE), other).toBe(false)
      expect(parseHandoffLink(link("gravitre", `&app_base=${encodeURIComponent(other)}`), PRODUCTION_PROFILE, RELEASE)?.appBase).toBe("https://gravitre.app")
    }
    expect(isApprovedApiBase("https://gravitre.app", PRODUCTION_PROFILE, RELEASE)).toBe(false)
  })

  it("a local backend is accepted only in a development build, never in a release build", () => {
    for (const local of ["http://localhost:8000", "http://127.0.0.1:8000"]) {
      expect(isApprovedApiBase(local, PRODUCTION_PROFILE, RELEASE)).toBe(false)
      expect(isApprovedApiBase(local, PRODUCTION_PROFILE, DEV)).toBe(true)
      expect(parseHandoffLink(link("gravitre", api(local)), PRODUCTION_PROFILE, DEV)?.apiBase).toBe(local)
    }
    expect(isApprovedApiBase("http://localhost.example.test:8000", PRODUCTION_PROFILE, DEV)).toBe(false)
    // Even in development, only a bare origin: no path, credentials or trailing slash.
    for (const notOrigin of ["http://localhost:8000/api", "http://localhost:8000/", "http://u:p@localhost:8000"]) {
      expect(isApprovedApiBase(notOrigin, PRODUCTION_PROFILE, DEV), notOrigin).toBe(false)
    }
    expect(isApprovedApiBase("https://other-app.up.railway.app", PRODUCTION_PROFILE, DEV)).toBe(false)
    // A QA build never takes a local backend, even in development.
    expect(isApprovedApiBase("http://localhost:8000", QA, DEV)).toBe(false)
  })
})

describe("redemption: no verifier or handoff id leaves for an unapproved API", () => {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify({ access_token: "a", refresh_token: "r" }), { status: 200 }))
  beforeEach(() => { fetchMock.mockClear(); vi.stubGlobal("fetch", fetchMock) })
  afterEach(() => vi.unstubAllGlobals())
  const base: HandoffLink = { handoffId: H, code: "ABC234", orgId: "org-x", environment: "production", apiBase: PROD_API, appBase: "https://gravitre.app" }

  it.each(["https://other-app.up.railway.app", "https://api.gravitre.app", "http://localhost:8000"])("refuses %s before any request", async (apiBase) => {
    expect(await redeemHandoff({ ...base, apiBase }, "v".repeat(43), "desktop", PRODUCTION_PROFILE, RELEASE)).toEqual({ kind: "failed" })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it("the production API is redeemed as before", async () => {
    const r = await redeemHandoff(base, "v".repeat(43), "desktop", PRODUCTION_PROFILE, RELEASE)
    expect(r).toMatchObject({ kind: "ok", session: { apiBase: PROD_API, accessToken: "a" } })
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect((fetchMock.mock.calls[0] as unknown[])[0]).toBe(`${PROD_API}/api/auth/companion-handoff`)
  })

  it("a QA build redeems only at its own QA API", async () => {
    expect(await redeemHandoff(base, "v".repeat(43), "desktop", QA, RELEASE)).toEqual({ kind: "failed" })
    expect(fetchMock).not.toHaveBeenCalled()
    await redeemHandoff({ ...base, apiBase: QA.apiBase, appBase: QA.appBase }, "v".repeat(43), "desktop", QA, RELEASE)
    expect((fetchMock.mock.calls[0] as unknown[])[0]).toBe("https://qa-api.example.test/api/auth/companion-handoff")
  })
})

describe("stored sessions and build isolation", () => {
  it("production keeps only sessions on its own origins", () => {
    expect(belongsTo({ apiBase: PROD_API, appBase: "https://gravitre.app" }, PRODUCTION_PROFILE, RELEASE)).toBe(true)
    expect(belongsTo({ apiBase: PROD_API }, PRODUCTION_PROFILE, RELEASE)).toBe(true)
    for (const apiBase of REFUSED_APIS) expect(belongsTo({ apiBase }, PRODUCTION_PROFILE, RELEASE), apiBase).toBe(false)
    expect(belongsTo({ apiBase: PROD_API, appBase: "https://other-app.up.railway.app" }, PRODUCTION_PROFILE, RELEASE)).toBe(false)
    expect(belongsTo({ apiBase: "http://localhost:8000" }, PRODUCTION_PROFILE, DEV)).toBe(true)
  })

  it("QA and production never keep each other's sessions or links", () => {
    expect(belongsTo({ apiBase: QA.apiBase, appBase: QA.appBase }, QA, RELEASE)).toBe(true)
    expect(belongsTo({ apiBase: PROD_API, appBase: "https://gravitre.app" }, QA, RELEASE)).toBe(false)
    expect(belongsTo({ apiBase: QA.apiBase, appBase: "https://gravitre.app" }, QA, RELEASE)).toBe(false)
    expect(isApprovedAppBase("https://gravitre.app", QA, RELEASE)).toBe(false)
    expect(belongsTo({ apiBase: QA.apiBase, appBase: QA.appBase }, PRODUCTION_PROFILE, RELEASE)).toBe(false)
    // A QA build keeps its own origins whatever the link says, and answers only its own scheme.
    expect(parseHandoffLink(link("gravitre-qa", api("https://other-app.up.railway.app")), QA, RELEASE)?.apiBase).toBe(QA.apiBase)
    expect(parseHandoffLink(link("gravitre", api(PROD_API)), QA, RELEASE)).toBeNull()
    expect(parseHandoffLink(link("gravitre-qa"), PRODUCTION_PROFILE, RELEASE)).toBeNull()
  })
})
