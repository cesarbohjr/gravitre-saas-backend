// @vitest-environment jsdom
/**
 * Keep-data uninstall, simulated with synthetic app data for two app identities (production and QA).
 *
 * Each identity has its own OS credential entry (service = identifier, account "session") and its own web
 * storage (the webview profile under that identifier's app-data folder). A keep-data uninstall of production
 * runs `--remove-saved-credentials` (NSIS pre-uninstall hook) and leaves the app-data folder; an update (/UPDATE)
 * doesn't run it. The credential store after uninstall is not modelled here: it is the result the production
 * entry point (secrets::handle_removal_flag) produces on the disposable store in tests/fixtures/
 * keep-data-uninstall.json, checked by `cargo test --lib secrets`. This test reinstalls from that result.
 */
import { beforeEach, describe, expect, it, vi } from "vitest"

const PROD = "app.gravitre.desktop"
const QA = "app.gravitre.desktop.qa"
type Disk = { keychain: Map<string, string>; local: Record<string, string>; marker: boolean }
const disks: Record<string, Disk> = {}
let active = PROD

const invoke = vi.fn(async (cmd: string, args: { name: string; value?: string }) => {
  const keychain = disks[active].keychain
  if (cmd === "secret_get") return keychain.get(args.name) ?? null
  if (cmd === "secret_set") return void keychain.set(args.name, args.value!)
  if (cmd === "secret_delete") return void keychain.delete(args.name)
  if (cmd === "take_uninstall_marker") {
    // The non-secret marker the removal entry point leaves in the app-data folder; reading it removes it.
    const had = disks[active].marker
    disks[active].marker = false
    return had
  }
  throw new Error(cmd)
})
vi.mock("@tauri-apps/api/core", () => ({ invoke }))
import rust from "../../src-tauri/src/secrets.rs?raw"
import js from "../lib/session.ts?raw"
import fixture from "../../tests/fixtures/keep-data-uninstall.json"

const TOKENS = {
  [PROD]: { accessToken: "synthetic-prod-access", refreshToken: "synthetic-prod-refresh" },
  [QA]: { accessToken: "synthetic-qa-access", refreshToken: "synthetic-qa-refresh" },
}
const SESSIONS = {
  [PROD]: { ...TOKENS[PROD], orgId: "org_synthetic_prod", environment: "production", apiBase: "https://api.gravitre.app", appBase: "https://gravitre.app", expiresAt: null },
  [QA]: { ...TOKENS[QA], orgId: "org_synthetic_qa", environment: "production", apiBase: "https://qa-api.gravitre.app", appBase: "https://qa.gravitre.app", expiresAt: null },
}
const QA_PROFILE = { name: "qa" as const, scheme: "gravitre-qa", apiBase: SESSIONS[QA].apiBase, appBase: SESSIONS[QA].appBase, releaseFeed: "https://qa.gravitre.app/desktop/latest.json" }

/** Every key this build writes to web storage, and whether it may hold a credential. None may. */
const ALLOWED_SURVIVORS = [
  /^gravitre\.desktop\.prefs$/,
  /^gravitre\.desktop\.session$/,
  /^gravitre\.desktop\.signin$/,
  /^gravitre\.desktop\.agent:/,
  /^gravitre\.desktop\.unconfirmed:/,
]
/** Account data a signed-out computer must not keep (sign-out clears the same). */
const ACCOUNT_DATA = [/^gravitre\.desktop\.session$/, /^gravitre\.desktop\.agent:/, /^gravitre\.desktop\.unconfirmed:/]

function snapshot(): Record<string, string> {
  const out: Record<string, string> = {}
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i)!
    out[k] = localStorage.getItem(k)!
  }
  return out
}

function mount(identity: string) {
  active = identity
  localStorage.clear()
  for (const [k, v] of Object.entries(disks[identity].local)) localStorage.setItem(k, v)
}

function unmount() {
  disks[active].local = snapshot()
  localStorage.clear()
}

async function modules() {
  vi.resetModules()
  const session = await import("../lib/session")
  const prefs = await import("../lib/prefs")
  const agent = await import("../lib/agent-choice")
  const profile = await import("../lib/profile")
  const recovery = await import("../lib/recovery")
  return { session, prefs, agent, profile, recovery }
}

/** Sign in and use the app as a person would, with synthetic values only. */
async function use(identity: typeof PROD | typeof QA) {
  mount(identity)
  const { session, prefs, agent, recovery } = await modules()
  session.saveSession(SESSIONS[identity])
  await vi.waitFor(() => expect(disks[identity].keychain.get("session")).toContain(TOKENS[identity].accessToken))
  prefs.savePrefs({ ...prefs.DEFAULT_PREFS, theme: "dark", zoom: 1.1, quietHours: true, micId: "synthetic-mic" })
  agent.saveAgentChoice(agent.agentChoiceKey(SESSIONS[identity].orgId, "production"), "agent_synthetic")
  session.savePendingSignIn("ABC234")
  // An approval this computer sent but couldn't confirm: recovery data naming the account's work.
  recovery.markUnconfirmed(recovery.scopeKey(SESSIONS[identity].orgId, "production"), { id: "apr_synthetic", title: "Synthetic refund approval" })
  unmount()
}

type Entry = { service: string; account: string }
/**
 * Keep-data uninstall: the app-data folder stays, and each identity's credential entries become what the production
 * entry point left in the disposable store (fixture.store_after_uninstall, produced and checked by the Rust test).
 */
function uninstallKeepData(identity: string) {
  expect(identity).toBe(fixture.identity)
  for (const id of [PROD, QA]) {
    const kept = (fixture.store_after_uninstall as Entry[]).filter((e) => e.service === id).map((e) => e.account)
    const before = (fixture.store_before as Entry[]).filter((e) => e.service === id).map((e) => e.account)
    for (const account of before) if (!kept.includes(account)) disks[id].keychain.delete(account)
  }
  disks[identity].marker = fixture.marker_after_uninstall
}

/** Data an older build left in web storage: tokens in the session record, before they moved to the keychain. */
function leaveLegacySignIn(identity: typeof PROD | typeof QA) {
  disks[identity].local["gravitre.desktop.session"] = JSON.stringify({ ...SESSIONS[identity] })
}

/** A sign-in started a moment ago, still inside its five minutes. */
function leaveFreshSignInAttempt(identity: string) {
  disks[identity].local["gravitre.desktop.signin"] = JSON.stringify({ code: "XYZ789", startedAt: Date.now() - 1000 })
}

function everyStoredString(local: Record<string, string>): string {
  return Object.entries(local).map(([k, v]) => `${k}=${v}`).join("\n")
}

beforeEach(() => {
  ;(window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {}
  disks[PROD] = { keychain: new Map(), local: {}, marker: false }
  disks[QA] = { keychain: new Map(), local: {}, marker: false }
  localStorage.clear()
})

describe("keep-data uninstall with synthetic app data", () => {
  it("removes every secret name the app writes (the JS and Rust lists agree)", () => {
    const names = /const SECRET_NAMES: \[&str; \d+\] = \[([^\]]*)\]/.exec(rust)?.[1] ?? ""
    const used = [...js.matchAll(/invoke<T>\(cmd, \{ name: "([^"]+)"/g)].map((m) => m[1])
    expect(used).toEqual(["session"])
    for (const n of used) expect(names).toContain(`"${n}"`)
  })

  it("leaves only non-sensitive data on disk, with no credential in it", async () => {
    await use(PROD)
    uninstallKeepData(PROD)
    const left = disks[PROD].local
    for (const key of Object.keys(left)) expect(ALLOWED_SURVIVORS.some((re) => re.test(key)), key).toBe(true)
    const text = everyStoredString(left)
    for (const t of Object.values(TOKENS[PROD])) expect(text).not.toContain(t)
    expect(JSON.parse(left["gravitre.desktop.session"])).not.toHaveProperty("accessToken")
    expect(JSON.parse(left["gravitre.desktop.session"])).not.toHaveProperty("refreshToken")
    expect(disks[PROD].keychain.size).toBe(0)
  })

  it("the fixture's store is the production entry point's contract: this identity removed, the other kept", () => {
    expect(fixture.identity).toBe(PROD)
    expect(fixture.other_identity).toBe(QA)
    const after = (fixture.store_after_uninstall as Entry[]).map((e) => e.service)
    expect(after).not.toContain(PROD)
    expect(after).toContain(QA)
  })

  it("on reinstall, signs nobody in and removes the account's data by default, keeping a benign preference", async () => {
    await use(PROD)
    expect(Object.keys(disks[PROD].local).some((k) => k.startsWith("gravitre.desktop.unconfirmed:"))).toBe(true)
    uninstallKeepData(PROD)
    mount(PROD)
    const { session, prefs, profile } = await modules()
    expect(await session.restoreSession(profile.PRODUCTION_PROFILE)).toBeNull()
    for (const key of Object.keys(snapshot())) expect(ACCOUNT_DATA.some((re) => re.test(key)), `${key} kept after reinstall`).toBe(false)
    expect(everyStoredString(snapshot())).not.toContain("Synthetic refund approval")
    expect(prefs.loadPrefs()).toMatchObject({ theme: "dark", zoom: 1.1, quietHours: true, micId: "synthetic-mic" })
  })

  it("an old sign-in code left behind has expired and can't be completed", async () => {
    await use(PROD)
    uninstallKeepData(PROD)
    mount(PROD)
    const { session } = await modules()
    vi.useFakeTimers({ now: Date.now() + session.PENDING_TTL_MS + 1 })
    try {
      expect(session.loadPendingSignIn()?.expired).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })

  it("leaves the other app identity's sign-in and data untouched", async () => {
    await use(PROD)
    await use(QA)
    const qaBefore = { keychain: new Map(disks[QA].keychain), local: { ...disks[QA].local } }
    uninstallKeepData(PROD)
    expect(disks[QA].keychain).toEqual(qaBefore.keychain)
    expect(disks[QA].local).toEqual(qaBefore.local)
    mount(QA)
    const { session } = await modules()
    expect(await session.restoreSession(QA_PROFILE)).toMatchObject({ accessToken: TOKENS[QA].accessToken, orgId: "org_synthetic_qa" })
    expect(Object.keys(snapshot()).some((k) => k.startsWith("gravitre.desktop.unconfirmed:org_synthetic_qa"))).toBe(true)
  })

  it("immediate reinstall restores neither legacy sign-in data nor an unexpired sign-in attempt", async () => {
    await use(PROD)
    await use(QA)
    leaveLegacySignIn(PROD)
    leaveFreshSignInAttempt(PROD)
    const qaBefore = { keychain: new Map(disks[QA].keychain), local: { ...disks[QA].local } }
    uninstallKeepData(PROD)
    mount(PROD)
    const { session, prefs, profile } = await modules()
    expect(await session.restoreSession(profile.PRODUCTION_PROFILE)).toBeNull()
    expect(session.loadPendingSignIn()).toBeNull()
    const left = snapshot()
    expect(left["gravitre.desktop.session"]).toBeUndefined()
    expect(left["gravitre.desktop.signin"]).toBeUndefined()
    for (const t of Object.values(TOKENS[PROD])) expect(everyStoredString(left)).not.toContain(t)
    expect(disks[PROD].keychain.size).toBe(0) // legacy tokens were not migrated into the credential store
    expect(disks[PROD].marker).toBe(false) // consumed once
    expect(prefs.loadPrefs()).toMatchObject({ theme: "dark", zoom: 1.1 })
    unmount()
    expect(disks[QA].keychain).toEqual(qaBefore.keychain)
    expect(disks[QA].local).toEqual(qaBefore.local)
  })

  it("an ordinary upgrade still migrates legacy sign-in data and keeps the attempt it can finish", async () => {
    await use(PROD)
    leaveLegacySignIn(PROD)
    disks[PROD].keychain.clear()
    expect(disks[PROD].marker).toBe(fixture.marker_after_update)
    mount(PROD)
    const { session, profile } = await modules()
    expect(await session.restoreSession(profile.PRODUCTION_PROFILE)).toMatchObject({ accessToken: TOKENS[PROD].accessToken, orgId: "org_synthetic_prod" })
    await vi.waitFor(() => expect(disks[PROD].keychain.get("session")).toContain(TOKENS[PROD].accessToken))
    expect(localStorage.getItem("gravitre.desktop.session")).not.toContain(TOKENS[PROD].accessToken)
  })

  it("the marker is consumed once: the next launch after a fresh sign-in restores it", async () => {
    await use(PROD)
    uninstallKeepData(PROD)
    mount(PROD)
    let m = await modules()
    expect(await m.session.restoreSession(m.profile.PRODUCTION_PROFILE)).toBeNull()
    m.session.saveSession(SESSIONS[PROD])
    await vi.waitFor(() => expect(disks[PROD].keychain.get("session")).toContain(TOKENS[PROD].accessToken))
    unmount()
    mount(PROD)
    m = await modules()
    expect(await m.session.restoreSession(m.profile.PRODUCTION_PROFILE)).toMatchObject({ accessToken: TOKENS[PROD].accessToken })
  })

  it("an update (/UPDATE) keeps the sign-in", async () => {
    await use(PROD)
    // The hook skips credential removal in update mode, so the entry and the session record both remain.
    mount(PROD)
    const { session, profile } = await modules()
    expect(await session.restoreSession(profile.PRODUCTION_PROFILE)).toMatchObject({
      accessToken: TOKENS[PROD].accessToken,
      refreshToken: TOKENS[PROD].refreshToken,
      orgId: "org_synthetic_prod",
    })
    // Still signed in, so the unconfirmed decision and agent choice stay until Core settles them.
    const keys = Object.keys(snapshot())
    expect(keys.some((k) => k.startsWith("gravitre.desktop.unconfirmed:"))).toBe(true)
    expect(keys.some((k) => k.startsWith("gravitre.desktop.agent:"))).toBe(true)
  })
})
