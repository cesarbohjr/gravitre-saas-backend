import { beforeEach, describe, expect, it } from "vitest"
import { createSessionKeeper } from "../lib/session-keeper"
import { memorySecureStore, type SecureStore } from "../lib/secure-store"
import { phoneProfile } from "../lib/profile"

const session = {
  accessToken: "access-secret", refreshToken: "refresh-secret", expiresAt: null,
  orgId: "org-1", environment: "production", apiBase: "https://gravitre-saas-backend-production.up.railway.app", appBase: "https://gravitre.app",
}

function nativeFake(fail = false): SecureStore & { values: Map<string, string> } {
  const values = new Map<string, string>()
  return {
    kind: "native", values,
    async get(n) { return values.get(n) ?? null },
    async set(n, v) { if (fail) throw new Error("keychain refused"); values.set(n, v) },
    async delete(n) { values.delete(n) },
  }
}

function storageText(): string {
  let all = ""
  for (let i = 0; i < localStorage.length; i++) all += `${localStorage.key(i)}=${localStorage.getItem(localStorage.key(i)!)}`
  for (let i = 0; i < sessionStorage.length; i++) all += `${sessionStorage.key(i)}=${sessionStorage.getItem(sessionStorage.key(i)!)}`
  return all
}

beforeEach(() => { localStorage.clear(); sessionStorage.clear() })

describe("mobile session keeper", () => {
  it("drops a stored session on an origin this build doesn't approve, so the person signs in again", async () => {
    for (const bad of [{ apiBase: "https://other-app.up.railway.app" }, { apiBase: "https://api.gravitre.app" }, { appBase: "https://other-app.up.railway.app" }]) {
      const secure = nativeFake()
      secure.values.set("session", JSON.stringify({ ...session, ...bad }))
      expect(await createSessionKeeper(secure).restore(), JSON.stringify(bad)).toBeNull()
      expect(secure.values.has("session")).toBe(false)
    }
  })

  it("a QA build and the production build never restore each other's session", async () => {
    const qa = phoneProfile({ VITE_GRAVITRE_PROFILE: "qa", VITE_GRAVITRE_QA_APP_BASE: "https://qa.example.test", VITE_GRAVITRE_QA_API_BASE: "https://qa-api.example.test" })
    if ("error" in qa) throw new Error(qa.error)
    const prodInQa = nativeFake()
    prodInQa.values.set("session", JSON.stringify(session))
    expect(await createSessionKeeper(prodInQa, qa).restore()).toBeNull()
    const qaSession = { ...session, apiBase: qa.apiBase, appBase: qa.appBase }
    const qaInQa = nativeFake()
    qaInQa.values.set("session", JSON.stringify(qaSession))
    expect(await createSessionKeeper(qaInQa, qa).restore()).toEqual(qaSession)
    const qaInProd = nativeFake()
    qaInProd.values.set("session", JSON.stringify(qaSession))
    expect(await createSessionKeeper(qaInProd).restore()).toBeNull()
  })

  it("counts a sign-in as remembered only when secure storage reads it back", async () => {
    const secure = nativeFake()
    const keeper = createSessionKeeper(secure)
    expect(await keeper.save(session)).toBe("secure")
    const again = createSessionKeeper(secure)
    expect(await again.restore()).toEqual(session)
  })

  it("keeps the session for this launch only when secure storage refuses, and never falls back to web storage", async () => {
    const keeper = createSessionKeeper(nativeFake(true))
    expect(await keeper.save(session)).toBe("this_launch_only")
    expect(keeper.get()).toEqual(session)
    expect(storageText()).not.toContain("access-secret")
    expect(storageText()).not.toContain("refresh-secret")
  })

  it("never calls the in-memory preview store remembered", async () => {
    const keeper = createSessionKeeper(memorySecureStore())
    expect(await keeper.save(session)).toBe("this_launch_only")
  })

  it("drops a stored value that isn't a whole session", async () => {
    const secure = nativeFake()
    secure.values.set("session", JSON.stringify({ accessToken: "x" }))
    const keeper = createSessionKeeper(secure)
    expect(await keeper.restore()).toBeNull()
    expect(secure.values.has("session")).toBe(false)
  })

  it("sign-out removes the tokens from secure storage", async () => {
    const secure = nativeFake()
    const keeper = createSessionKeeper(secure)
    await keeper.save(session)
    await keeper.clear()
    expect(keeper.get()).toBeNull()
    expect(secure.values.size).toBe(0)
  })
})
