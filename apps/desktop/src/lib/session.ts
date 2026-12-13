import { clearAllAgentChoices } from "./agent-choice"
import { BUILD_PROFILE, PRODUCTION_PROFILE, type DesktopProfile } from "./profile"
import { clearAllUnconfirmed } from "./recovery"

export type DesktopSession = {
  accessToken: string
  /** Renews the session through /api/auth/companion-refresh. Empty for sessions from older web builds. */
  refreshToken: string
  /** Unix seconds; null when the web page did not say. */
  expiresAt: number | null
  orgId: string
  environment: string
  apiBase: string
  appBase: string
}

const KEY = "gravitre.desktop.session"
const PENDING_KEY = "gravitre.desktop.signin"
/** A sign-in started here is only accepted for this long; the screen says it timed out after that. */
export const PENDING_TTL_MS = 5 * 60 * 1000

/**
 * The origins a production build may send sign-in material and tokens to come from the build profile
 * alone: its API (`PRODUCTION_PROFILE.apiBase`) and, for links to the web app, gravitre.app or
 * www.gravitre.app. No wildcard. A QA build accepts only its own QA origins. A local backend
 * (localhost / 127.0.0.1) is accepted only in a development build (`tauri dev`, vite dev), never in a
 * release build: Vite sets `import.meta.env.DEV` to false there.
 */
const PRODUCTION_APP_ORIGINS: readonly string[] = [PRODUCTION_PROFILE.appBase, "https://www.gravitre.app"]
const DEV_BUILD = ((import.meta as { env?: Record<string, unknown> }).env?.DEV) === true

export type OriginOptions = { dev?: boolean }

type Tokens = { accessToken: string; refreshToken: string }
type StoredSession = Partial<DesktopSession> & { storageGeneration?: string }
type StoredTokens = Tokens & { storageGeneration: string }

/** Where this computer keeps the tokens: the OS credential store, memory only (none available), or the browser preview. */
export type Persistence = "keychain" | "memory" | "browser"
let persistence: Persistence = "browser"
export const sessionPersistence = () => persistence

const inTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window

async function secret<T>(cmd: "secret_get" | "secret_set" | "secret_delete", args: Record<string, unknown>): Promise<T> {
  const { invoke } = await import("@tauri-apps/api/core")
  return invoke<T>(cmd, { name: "session", ...args })
}

/** Keychain writes run one at a time, in the order they were made, so an older token never lands last. */
let writes: Promise<unknown> = Promise.resolve()
const queue = (job: () => Promise<unknown>) => (writes = writes.then(job, job))

function readStored(): StoredSession | null {
  try {
    const raw = localStorage.getItem(KEY)
    return raw ? (JSON.parse(raw) as StoredSession) : null
  } catch {
    return null
  }
}

/**
 * Whether a stored session was made for this build's origins. A QA app keeps only sessions for its
 * own QA origins; production keeps only its profile's origins (local ones in a development build only). Anything else, such as a session
 * a production-profile build left in the QA app's store, is never used.
 */
export function belongsTo(meta: Partial<DesktopSession>, profile: DesktopProfile, opts: OriginOptions = {}): boolean {
  if (!meta.apiBase) return false
  return isApprovedApiBase(meta.apiBase, profile, opts) && (!meta.appBase || isApprovedAppBase(meta.appBase, profile, opts))
}

function complete(meta: Partial<DesktopSession>, tokens: Partial<Tokens>, profile: DesktopProfile): DesktopSession | null {
  if (!tokens.accessToken || !meta.orgId || !meta.apiBase || !belongsTo(meta, profile)) return null
  return {
    accessToken: tokens.accessToken,
    refreshToken: tokens.refreshToken || "",
    expiresAt: typeof meta.expiresAt === "number" ? meta.expiresAt : null,
    orgId: meta.orgId,
    environment: meta.environment || "production",
    apiBase: meta.apiBase,
    appBase: meta.appBase || profile.appBase,
  }
}

/** Browser preview only: the whole session in localStorage. The desktop app never keeps tokens there. */
export function loadSession(profile: DesktopProfile = PRODUCTION_PROFILE): DesktopSession | null {
  const stored = readStored()
  return stored ? complete(stored, stored, profile) : null
}

function writeMeta(session: DesktopSession, storageGeneration: string) {
  const { accessToken: _a, refreshToken: _r, ...meta } = session
  localStorage.setItem(KEY, JSON.stringify({ ...meta, storageGeneration }))
}

/**
 * The session this computer kept, read at startup. In the desktop app the tokens come from
 * the OS credential store. Tokens an older build left in localStorage move there once and are
 * removed from localStorage either way. With no credential store, they stay in memory only:
 * the person signs in again next launch rather than having tokens written to disk in plain text.
 */
export async function restoreSession(profile: DesktopProfile | { error: string } = BUILD_PROFILE): Promise<DesktopSession | null> {
  // A build without a usable profile restores nothing and touches no credential.
  if ("error" in profile) return null
  // First, before any migration: was this app identity explicitly uninstalled since it last ran? The uninstaller's
  // credential removal (`--remove-saved-credentials`) leaves a marker; an update never runs it. After an uninstall
  // nothing is restored, not even tokens an older build left in web storage or a sign-in attempt still in its window.
  // Fail closed: when the marker can't be read, nothing is restored or migrated this launch (and nothing deleted, so
  // an ordinary update's sign-in comes back once it can be read). The marker stays until the cleanup has succeeded,
  // so a cleanup that fails is repeated at the next launch.
  if (inTauri()) {
    const marker = await uninstallMarkerState()
    if (marker !== "absent") {
      if (marker === "present" && (await forgetUninstalledAccount())) await clearUninstallMarker()
      persistence = "keychain"
      return null
    }
  }
  const session = await restore(profile)
  // Signed out at startup (after sign-out, or a reinstall whose saved credential the uninstaller removed): drop
  // the account's data that sign-out drops, so a later sign-in is never told about this account's decisions. Not
  // when a sign-in finished during the restore and already wrote its own record.
  if (!session && inTauri() && localStorage.getItem(KEY) === null) forgetAccountData()
  return session
}

/** Whether the uninstall marker is there. "unknown" when the app couldn't tell (the restore boundary fails closed). */
async function uninstallMarkerState(): Promise<"present" | "absent" | "unknown"> {
  try {
    const { invoke } = await import("@tauri-apps/api/core")
    const state = await invoke<unknown>("uninstall_marker_state")
    return state === true ? "present" : state === false ? "absent" : "unknown"
  } catch {
    return "unknown"
  }
}

/**
 * The cleanup after an uninstall: the session record (and any tokens an older build left in it), the sign-in attempt,
 * the account's data and this identity's credential. True only when every part is known to have succeeded.
 */
async function forgetUninstalledAccount(): Promise<boolean> {
  let done = true
  try {
    localStorage.removeItem(KEY)
    clearPendingSignIn()
    forgetAccountData()
    done = localStorage.getItem(KEY) === null
  } catch {
    done = false
  }
  try {
    await queue(() => secret("secret_delete", {}))
  } catch {
    done = false
  }
  return done
}

/** Removes the marker after a successful cleanup. A failure leaves it, so the next launch repeats the cleanup. */
async function clearUninstallMarker(): Promise<void> {
  try {
    const { invoke } = await import("@tauri-apps/api/core")
    await invoke("clear_uninstall_marker")
  } catch {
    // Kept: the cleanup above is safe to repeat.
  }
}

/** What sign-out removes from this computer besides the session: unconfirmed decisions and agent choices. */
export function forgetAccountData() {
  clearAllUnconfirmed()
  clearAllAgentChoices()
}

async function restore(profile: DesktopProfile): Promise<DesktopSession | null> {
  if (!inTauri()) {
    persistence = "browser"
    return loadSession(profile)
  }
  const before = localStorage.getItem(KEY)
  const stored = readStored()
  if (!stored || !belongsTo(stored, profile)) {
    // Another profile's session is dropped unread. Never let cleanup race a later sign-in's queued write.
    if (stored) localStorage.removeItem(KEY)
    await queue(() => secret("secret_delete", {}).catch(() => {}))
    return null
  }
  const legacy: Partial<Tokens> = { accessToken: stored.accessToken, refreshToken: stored.refreshToken }
  let storageGeneration = stored.storageGeneration
  let tokens: Partial<Tokens> | null = null
  try {
    if (legacy.accessToken) {
      const generation = crypto.randomUUID()
      storageGeneration = generation
      await queue(() => secret("secret_set", { value: JSON.stringify({ ...legacy, storageGeneration: generation }) }))
      tokens = legacy
    } else if (storageGeneration) {
      const raw = await secret<string | null>("secret_get", {})
      const entry = raw ? (JSON.parse(raw) as Partial<StoredTokens>) : null
      // An interrupted or failed keychain write can leave older credentials
      // behind. Never restore them with the newer sign-in's metadata.
      if (entry?.storageGeneration === storageGeneration) tokens = entry
    }
    persistence = "keychain"
  } catch {
    persistence = "memory"
    tokens = legacy.accessToken ? legacy : null
  }
  if (localStorage.getItem(KEY) !== before) return null
  const session = complete(stored, tokens || {}, profile)
  if (session && storageGeneration) writeMeta(session, storageGeneration)
  else localStorage.removeItem(KEY)
  return session
}

export function saveSession(session: DesktopSession) {
  if (!inTauri()) {
    localStorage.setItem(KEY, JSON.stringify(session))
    return
  }
  const storageGeneration = crypto.randomUUID()
  writeMeta(session, storageGeneration)
  const tokens: StoredTokens = { accessToken: session.accessToken, refreshToken: session.refreshToken, storageGeneration }
  void queue(() =>
    secret("secret_set", { value: JSON.stringify(tokens) }).then(
      () => (persistence = "keychain"),
      () => (persistence = "memory"),
    ),
  )
}

export function clearSession() {
  localStorage.removeItem(KEY)
  if (inTauri()) void queue(() => secret("secret_delete", {}).catch(() => {}))
}

export type RevokeOutcome = "revoked" | "already_ended" | "unconfirmed"

/**
 * Asks Core to revoke this device's own refresh-token family (POST /api/auth/companion-logout),
 * with the access token the device held when the person signed out. Signing out on the device
 * never waits for this and never depends on it: it is sent once, after the local session is gone,
 * and not retried. A 401 means Core had already ended the session.
 */
export async function revokeOnCore(session: Pick<DesktopSession, "apiBase" | "accessToken">): Promise<RevokeOutcome> {
  try {
    const res = await fetch(`${session.apiBase}/api/auth/companion-logout`, {
      method: "POST",
      headers: { Authorization: `Bearer ${session.accessToken}` },
      keepalive: true,
    })
    if (res.ok) return "revoked"
    return res.status === 401 ? "already_ended" : "unconfirmed"
  } catch {
    return "unconfirmed"
  }
}

/** Six characters people can read aloud: no 0/O or 1/I. */
export function newSignInCode(): string {
  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
  const bytes = new Uint8Array(6)
  crypto.getRandomValues(bytes)
  return Array.from(bytes, (b) => alphabet[b % alphabet.length]).join("")
}

export function savePendingSignIn(code: string) {
  localStorage.setItem(PENDING_KEY, JSON.stringify({ code, startedAt: Date.now() }))
}

export type PendingSignIn = { code: string; startedAt: number; expired: boolean }

/** The sign-in this computer started; `expired` once the browser hasn't answered in time. */
export function loadPendingSignIn(): PendingSignIn | null {
  try {
    const raw = localStorage.getItem(PENDING_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as { code?: string; startedAt?: number }
    if (!parsed.code || !parsed.startedAt) return null
    return { code: parsed.code, startedAt: parsed.startedAt, expired: Date.now() - parsed.startedAt > PENDING_TTL_MS }
  } catch {
    return null
  }
}

export function clearPendingSignIn() {
  localStorage.removeItem(PENDING_KEY)
}

export function formatCode(code: string): string {
  return code.length === 6 ? `${code.slice(0, 3)} ${code.slice(3)}` : code
}

/** The value itself when it is exactly an origin (no path, query, credentials or trailing slash). */
function exactOrigin(value: string): URL | null {
  try {
    const url = new URL(value)
    return url.origin === value ? url : null
  } catch {
    return null
  }
}

function isLocalOrigin(url: URL): boolean {
  return (url.protocol === "http:" || url.protocol === "https:") && (url.hostname === "localhost" || url.hostname === "127.0.0.1")
}

/** Whether this build may send sign-in material and tokens to an API origin. */
export function isApprovedApiBase(value: string, profile: DesktopProfile, opts: OriginOptions = {}): boolean {
  const url = exactOrigin(value)
  if (!url) return false
  if (profile.name === "qa") return value === profile.apiBase
  return value === profile.apiBase || ((opts.dev ?? DEV_BUILD) && isLocalOrigin(url))
}

/** Whether this build may open the web app at an origin (it is never sent tokens). */
export function isApprovedAppBase(value: string, profile: DesktopProfile, opts: OriginOptions = {}): boolean {
  const url = exactOrigin(value)
  if (!url) return false
  if (profile.name === "qa") return value === profile.appBase
  return value === profile.appBase || PRODUCTION_APP_ORIGINS.includes(value) || ((opts.dev ?? DEV_BUILD) && isLocalOrigin(url))
}

// Sign-in links carry Core's single-use handoff id, never a token: see ./handoff.ts.
