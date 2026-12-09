import { beforeEach, describe, expect, it } from "vitest"
import { createSessionKeeper } from "../lib/session-keeper"
import { memorySecureStore, type SecureStore } from "../lib/secure-store"

const session = {
  accessToken: "access-secret", refreshToken: "refresh-secret", expiresAt: null,
  orgId: "org-1", environment: "production", apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app",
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
