import { describe, expect, it } from "vitest"

import { PRODUCTION_PROFILE, desktopProfile } from "../lib/profile"
import { parseAuthDeepLink } from "../lib/session"

/**
 * A QA build is a separate app: its own identity, callback scheme, storage and origins. It never
 * falls back to production, and each build refuses the other's sign-in links.
 */
const QA_ENV = { VITE_GRAVITRE_PROFILE: "qa", VITE_GRAVITRE_QA_APP_BASE: "https://qa.gravitre.app", VITE_GRAVITRE_QA_API_BASE: "https://gravitre-saas-backend-qa.up.railway.app" }
const qa = () => {
  const p = desktopProfile(QA_ENV)
  if ("error" in p) throw new Error(p.error)
  return p
}
const link = (scheme: string) => `${scheme}://auth?access_token=t&org_id=o&code=ABC&api_base=https://gravitre-saas-backend-production.up.railway.app&app_base=https://gravitre.app`

describe("desktop build profiles", () => {
  it("production is the default, with its own scheme and origins", () => {
    expect(desktopProfile({})).toEqual(PRODUCTION_PROFILE)
    expect(PRODUCTION_PROFILE).toMatchObject({ name: "production", scheme: "gravitre", appBase: "https://gravitre.app", releaseFeed: "https://gravitre.app/desktop/latest.json" })
  })
  it("QA has its own scheme, origins and release feed", () => {
    expect(qa()).toEqual({ name: "qa", scheme: "gravitre-qa", appBase: "https://qa.gravitre.app", apiBase: "https://gravitre-saas-backend-qa.up.railway.app", releaseFeed: "https://qa.gravitre.app/desktop/latest.json" })
  })
  it("QA never falls back to production: missing, unsafe or production origins refuse to start", () => {
    expect(desktopProfile({ VITE_GRAVITRE_PROFILE: "qa" })).toHaveProperty("error")
    expect(desktopProfile({ ...QA_ENV, VITE_GRAVITRE_QA_APP_BASE: "http://qa.gravitre.app" })).toHaveProperty("error")
    expect(desktopProfile({ ...QA_ENV, VITE_GRAVITRE_QA_APP_BASE: "https://gravitre.app" })).toHaveProperty("error")
    expect(desktopProfile({ ...QA_ENV, VITE_GRAVITRE_QA_API_BASE: "https://gravitre-saas-backend-production.up.railway.app" })).toHaveProperty("error")
    expect(desktopProfile({ VITE_GRAVITRE_PROFILE: "staging" })).toHaveProperty("error")
  })
})

describe("cross-rejection of sign-in links", () => {
  it("production accepts gravitre:// and refuses gravitre-qa://", () => {
    expect(parseAuthDeepLink(link("gravitre"))?.session.orgId).toBe("o")
    expect(parseAuthDeepLink(link("gravitre-qa"))).toBeNull()
    expect(parseAuthDeepLink(link("gravitre-qa"), PRODUCTION_PROFILE)).toBeNull()
  })
  it("QA accepts gravitre-qa:// only, and keeps its own origins whatever the link says", () => {
    expect(parseAuthDeepLink(link("gravitre"), qa())).toBeNull()
    const signedIn = parseAuthDeepLink(link("gravitre-qa"), qa())
    expect(signedIn?.session).toMatchObject({ apiBase: "https://gravitre-saas-backend-qa.up.railway.app", appBase: "https://qa.gravitre.app" })
  })
})
