// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const keychain = new Map<string, string>()
let keychainDown = false
const invoke = vi.fn(async (cmd: string, args: { name: string; value?: string }) => {
  // The uninstall marker is a file in the app-data folder, not in the credential store, so it reads either way.
  if (cmd === "uninstall_marker_state") return false // no uninstall since the last launch
  if (keychainDown) throw new Error("no secret service")
  if (cmd === "secret_get") return keychain.get(args.name) ?? null
  if (cmd === "secret_set") return void keychain.set(args.name, args.value!)
  if (cmd === "secret_delete") return void keychain.delete(args.name)
  throw new Error(cmd)
})
vi.mock("@tauri-apps/api/core", () => ({ invoke }))

const KEY = "gravitre.desktop.session"
const meta = { orgId: "org_a", environment: "production", apiBase: "https://gravitre-saas-backend-production.up.railway.app", appBase: "https://gravitre.app", expiresAt: null }

/** Read the stored fields: a substring check also matched the random storage generation id. */
function expectNoTokensOnDisk() {
  const kept = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Record<string, unknown>
  expect(kept).not.toHaveProperty("accessToken")
  expect(kept).not.toHaveProperty("refreshToken")
  expect(Object.values(kept)).not.toContain("acc")
  expect(Object.values(kept)).not.toContain("ref")
}

async function fresh() {
  vi.resetModules()
  return import("../lib/session")
}

beforeEach(() => {
  ;(window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {}
  keychain.clear()
  keychainDown = false
  localStorage.clear()
})
afterEach(() => {
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__
})

describe("desktop tokens live in the OS credential store", () => {
  it("drops a stored session on an origin this build doesn't approve: removed from disk and keychain, sign in again", async () => {
    for (const apiBase of ["https://other-app.up.railway.app", "https://api.gravitre.app"]) {
      keychain.set("session", JSON.stringify({ accessToken: "acc", refreshToken: "ref", storageGeneration: "g1" }))
      localStorage.setItem(KEY, JSON.stringify({ ...meta, apiBase, storageGeneration: "g1" }))
      const s = await fresh()
      expect(await s.restoreSession(), apiBase).toBeNull()
      expect(localStorage.getItem(KEY)).toBeNull()
      await vi.waitFor(() => expect(keychain.has("session")).toBe(false))
    }
  })

  it("moves tokens an older build left in localStorage into the keychain and removes them from localStorage", async () => {
    localStorage.setItem(KEY, JSON.stringify({ ...meta, accessToken: "acc", refreshToken: "ref" }))
    const s = await fresh()
    const session = await s.restoreSession()
    expect(session).toMatchObject({ accessToken: "acc", refreshToken: "ref", orgId: "org_a" })
    expectNoTokensOnDisk()
    expect(JSON.parse(keychain.get("session")!)).toMatchObject({ accessToken: "acc", refreshToken: "ref", storageGeneration: expect.any(String) })
    expect(s.sessionPersistence()).toBe("keychain")
  })

  it("never writes tokens to localStorage when saving", async () => {
    const s = await fresh()
    s.saveSession({ ...meta, accessToken: "acc2", refreshToken: "ref2" })
    await vi.waitFor(() => expect(keychain.get("session")).toContain("acc2"))
    expect(localStorage.getItem(KEY)).not.toContain("acc2")
    const again = await (await fresh()).restoreSession()
    expect(again?.accessToken).toBe("acc2")
  })

  it("keeps the last of several quick saves (refresh rotation order)", async () => {
    const s = await fresh()
    for (const n of [1, 2, 3]) s.saveSession({ ...meta, accessToken: `acc${n}`, refreshToken: `ref${n}` })
    await vi.waitFor(() => expect(keychain.get("session")).toContain("acc3"))
  })

  it("with no credential store, keeps legacy tokens in memory only and removes them from disk", async () => {
    keychainDown = true
    localStorage.setItem(KEY, JSON.stringify({ ...meta, accessToken: "acc", refreshToken: "ref" }))
    const s = await fresh()
    expect((await s.restoreSession())?.accessToken).toBe("acc")
    expectNoTokensOnDisk()
    expect(s.sessionPersistence()).toBe("memory")
  })

  it("never pairs an older keychain credential with the newer workspace after a failed save", async () => {
    const s = await fresh()
    s.saveSession({ ...meta, accessToken: "older", refreshToken: "previous" })
    await vi.waitFor(() => expect(keychain.get("session")).toContain("older"))
    keychainDown = true
    s.saveSession({ ...meta, orgId: "org_b", accessToken: "newer", refreshToken: "next" })
    await vi.waitFor(() => expect(s.sessionPersistence()).toBe("memory"))
    keychainDown = false
    expect(await (await fresh()).restoreSession()).toBeNull()
    expect(localStorage.getItem(KEY)).toBeNull()
  })

  it("sign-out deletes the keychain entry", async () => {
    const s = await fresh()
    s.saveSession({ ...meta, accessToken: "acc", refreshToken: "ref" })
    s.clearSession()
    await vi.waitFor(() => expect(keychain.has("session")).toBe(false))
    expect(localStorage.getItem(KEY)).toBeNull()
    expect(await (await fresh()).restoreSession()).toBeNull()
  })
})
