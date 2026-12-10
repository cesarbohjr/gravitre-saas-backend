import { isAllowedBase, type DesktopSession } from "@companion/session"
import type { PhoneProfile } from "./profile"
import type { SecureStore } from "./secure-store"

/**
 * Core's native sign-in handoff (POST /api/auth/companion-session with an S256 challenge, then
 * POST /api/auth/companion-handoff). The phone makes a one-time verifier and sends only its
 * SHA-256 challenge out through the browser. The link back carries a single-use handoff id and
 * no token. Only this phone can redeem it, because only this phone holds the verifier.
 */

const VERIFIER_NAME = "signin_verifier"
const HANDOFF_ID = /^[A-Za-z0-9_-]{43}$/

function base64url(bytes: Uint8Array): string {
  let text = ""
  for (const b of bytes) text += String.fromCharCode(b)
  return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "")
}

/** 32 random bytes: a 43-character verifier from the alphabet Core accepts. */
export function newVerifier(): string {
  return base64url(crypto.getRandomValues(new Uint8Array(32)))
}

export async function challengeFor(verifier: string): Promise<string> {
  return base64url(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier))))
}

/**
 * Where the verifier waits while the browser is open: secure storage (the Keychain) when it
 * accepts it, so it survives the phone pausing the app, otherwise memory for this launch.
 * Taking it removes it: a verifier is used for one redemption at most.
 */
export function createVerifierVault(secure: SecureStore) {
  let memory: string | null = null
  return {
    async put(verifier: string) {
      memory = verifier
      try { await secure.set(VERIFIER_NAME, verifier) } catch { /* memory only for this launch */ }
    },
    async take(): Promise<string | null> {
      let stored: string | null = null
      try { stored = await secure.get(VERIFIER_NAME) } catch { stored = null }
      const verifier = stored ?? memory
      memory = null
      await secure.delete(VERIFIER_NAME).catch(() => {})
      return verifier
    },
    async clear() {
      memory = null
      await secure.delete(VERIFIER_NAME).catch(() => {})
    },
  }
}
export type VerifierVault = ReturnType<typeof createVerifierVault>

export type HandoffLink = { handoffId: string; code: string; orgId: string; environment: string; apiBase: string; appBase: string }

/**
 * gravitre://auth (gravitre-qa://auth in a QA build)?handoff_id&code&org_id&environment&api_base&app_base.
 * A link that carries a token is refused outright: the phone no longer takes sessions from a URL.
 */
export function parseHandoffLink(url: string, profile: PhoneProfile): HandoffLink | null {
  try {
    const parsed = new URL(url)
    if (parsed.protocol !== `${profile.scheme}:`) return null
    const host = parsed.hostname || parsed.pathname.replace(/^\/*/, "").split("/")[0]
    if (host !== "auth") return null
    const q = parsed.searchParams
    if (q.has("access_token") || q.has("refresh_token")) return null
    const handoffId = q.get("handoff_id") || ""
    const orgId = q.get("org_id") || ""
    if (!HANDOFF_ID.test(handoffId) || !orgId) return null
    const pick = (value: string | null, fallback: string) => (value && isAllowedBase(value) ? value : fallback)
    return {
      handoffId,
      code: (q.get("code") || "").toUpperCase().replace(/\s+/g, ""),
      orgId,
      environment: q.get("environment") || "production",
      // A QA build keeps its own origins whatever the link says.
      apiBase: profile.name === "qa" ? profile.apiBase : pick(q.get("api_base"), profile.apiBase),
      appBase: profile.name === "qa" ? profile.appBase : pick(q.get("app_base"), profile.appBase),
    }
  } catch {
    return null
  }
}

export type Redemption =
  | { kind: "ok"; session: DesktopSession }
  /** 410: expired or already used. A fresh sign-in is the only way on. */
  | { kind: "expired" }
  /** 403: Core couldn't match this phone's verifier or client; the handoff is spent. */
  | { kind: "refused" }
  /** No usable answer. Never retried: a second try could only meet a spent handoff. */
  | { kind: "failed" }

export async function redeemHandoff(link: HandoffLink, verifier: string): Promise<Redemption> {
  let res: Response
  try {
    res = await fetch(`${link.apiBase}/api/auth/companion-handoff`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ client: "mobile", handoff_id: link.handoffId, code_verifier: verifier }),
    })
  } catch {
    return { kind: "failed" }
  }
  if (res.status === 410) return { kind: "expired" }
  if (res.status === 403) return { kind: "refused" }
  if (!res.ok) return { kind: "failed" }
  const body = (await res.json().catch(() => null)) as { access_token?: unknown; refresh_token?: unknown; expires_at?: unknown } | null
  if (!body || typeof body.access_token !== "string" || !body.access_token || typeof body.refresh_token !== "string" || !body.refresh_token) {
    return { kind: "failed" }
  }
  return {
    kind: "ok",
    session: {
      accessToken: body.access_token,
      refreshToken: body.refresh_token,
      expiresAt: typeof body.expires_at === "number" && body.expires_at > 0 ? body.expires_at : null,
      orgId: link.orgId,
      environment: link.environment,
      apiBase: link.apiBase,
      appBase: link.appBase,
    },
  }
}
