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

const API_HOSTS = [/^gravitre\.app$/, /\.gravitre\.app$/, /\.up\.railway\.app$/, /^localhost$/, /^127\.0\.0\.1$/]

type Tokens = { accessToken: string; refreshToken: string }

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

function readStored(): Partial<DesktopSession> | null {
  try {
    const raw = localStorage.getItem(KEY)
    return raw ? (JSON.parse(raw) as Partial<DesktopSession>) : null
  } catch {
    return null
  }
}

function complete(meta: Partial<DesktopSession>, tokens: Partial<Tokens>): DesktopSession | null {
  if (!tokens.accessToken || !meta.orgId || !meta.apiBase) return null
  return {
    accessToken: tokens.accessToken,
    refreshToken: tokens.refreshToken || "",
    expiresAt: typeof meta.expiresAt === "number" ? meta.expiresAt : null,
    orgId: meta.orgId,
    environment: meta.environment || "production",
    apiBase: meta.apiBase,
    appBase: meta.appBase || "https://gravitre.app",
  }
}

/** Browser preview only: the whole session in localStorage. The desktop app never keeps tokens there. */
export function loadSession(): DesktopSession | null {
  const stored = readStored()
  return stored ? complete(stored, stored) : null
}

function writeMeta(session: DesktopSession) {
  const { accessToken: _a, refreshToken: _r, ...meta } = session
  localStorage.setItem(KEY, JSON.stringify(meta))
}

/**
 * The session this computer kept, read at startup. In the desktop app the tokens come from
 * the OS credential store. Tokens an older build left in localStorage move there once and are
 * removed from localStorage either way. With no credential store, they stay in memory only:
 * the person signs in again next launch rather than having tokens written to disk in plain text.
 */
export async function restoreSession(): Promise<DesktopSession | null> {
  if (!inTauri()) {
    persistence = "browser"
    return loadSession()
  }
  const stored = readStored()
  if (!stored) {
    // No metadata means no usable session; clear any orphaned tokens.
    await secret("secret_delete", {}).catch(() => {})
    return null
  }
  const legacy: Partial<Tokens> = { accessToken: stored.accessToken, refreshToken: stored.refreshToken }
  let tokens: Partial<Tokens> | null = null
  try {
    if (legacy.accessToken) {
      await secret("secret_set", { value: JSON.stringify(legacy) })
      tokens = legacy
    } else {
      const raw = await secret<string | null>("secret_get", {})
      tokens = raw ? (JSON.parse(raw) as Partial<Tokens>) : null
    }
    persistence = "keychain"
  } catch {
    persistence = "memory"
    tokens = legacy.accessToken ? legacy : null
  }
  const session = complete(stored, tokens || {})
  if (session) writeMeta(session)
  else localStorage.removeItem(KEY)
  return session
}

export function saveSession(session: DesktopSession) {
  if (!inTauri()) {
    localStorage.setItem(KEY, JSON.stringify(session))
    return
  }
  writeMeta(session)
  const tokens: Tokens = { accessToken: session.accessToken, refreshToken: session.refreshToken }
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

function allowedBase(value: string, fallback: string): string {
  try {
    const url = new URL(value)
    const local = url.hostname === "localhost" || url.hostname === "127.0.0.1"
    if (url.protocol !== "https:" && !local) return fallback
    if (!API_HOSTS.some((re) => re.test(url.hostname))) return fallback
    return url.origin
  } catch {
    return fallback
  }
}

export type AuthDeepLink = { session: DesktopSession; code: string }

/**
 * gravitre://auth?access_token&refresh_token&expires_at&org_id&code&api_base&app_base
 * The caller must check `code` against the sign-in it started.
 */
export function parseAuthDeepLink(url: string): AuthDeepLink | null {
  try {
    const parsed = new URL(url)
    if (parsed.protocol !== "gravitre:") return null
    const host = parsed.hostname || parsed.pathname.replace(/^\/*/, "").split("/")[0]
    if (host !== "auth") return null
    const q = parsed.searchParams
    const accessToken = q.get("access_token") || ""
    const orgId = q.get("org_id") || ""
    if (!accessToken || !orgId) return null
    const expiresAt = Number(q.get("expires_at"))
    return {
      code: (q.get("code") || "").toUpperCase().replace(/\s+/g, ""),
      session: {
        accessToken,
        refreshToken: q.get("refresh_token") || "",
        expiresAt: Number.isFinite(expiresAt) && expiresAt > 0 ? expiresAt : null,
        orgId,
        environment: q.get("environment") || "production",
        apiBase: allowedBase(q.get("api_base") || "", "https://gravitre-saas-backend-production.up.railway.app"),
        appBase: allowedBase(q.get("app_base") || "", "https://gravitre.app"),
      },
    }
  } catch {
    return null
  }
}
