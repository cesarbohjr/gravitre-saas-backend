import { isApprovedApiBase, isApprovedAppBase, type DesktopSession, type OriginOptions } from "./session"
import type { DesktopProfile } from "./profile"

/**
 * Core's native sign-in handoff, shared by the desktop and phone apps
 * (POST /api/auth/companion-session with an S256 challenge, then POST /api/auth/companion-handoff).
 * The app makes a one-time verifier and sends only its SHA-256 challenge out through the browser.
 * The link back carries a single-use handoff id and no token; only the app that holds the
 * verifier can redeem it.
 */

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

/** The query the web connect page needs: the code to compare and the challenge. Never the verifier. */
export function connectQuery(code: string, challenge: string): string {
  return new URLSearchParams({ code, code_challenge: challenge, code_challenge_method: "S256" }).toString()
}

export type HandoffLink = { handoffId: string; code: string; orgId: string; environment: string; apiBase: string; appBase: string }

/**
 * gravitre://auth (gravitre-qa://auth in a QA build)?handoff_id&code&org_id&environment&api_base&app_base.
 * Each build answers only its own scheme. A link that carries a token is refused outright: the
 * apps no longer take sessions from a URL. A QA build keeps its own origins whatever the link says.
 * A production link that names an API other than the build profile's is refused, so nothing is
 * redeemed or sent there; an unknown web-app origin falls back to the profile's (it is never sent tokens).
 */
export function parseHandoffLink(url: string, profile: DesktopProfile, opts: OriginOptions = {}): HandoffLink | null {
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
    const api = q.get("api_base")
    if (profile.name !== "qa" && api && !isApprovedApiBase(api, profile, opts)) return null
    const app = q.get("app_base")
    return {
      handoffId,
      code: (q.get("code") || "").toUpperCase().replace(/\s+/g, ""),
      orgId,
      environment: q.get("environment") || "production",
      apiBase: profile.name === "qa" ? profile.apiBase : api || profile.apiBase,
      appBase: profile.name === "qa" || !app || !isApprovedAppBase(app, profile, opts) ? profile.appBase : app,
    }
  } catch {
    return null
  }
}

export type Redemption =
  | { kind: "ok"; session: DesktopSession }
  /** 410: expired or already used. A fresh sign-in is the only way on. */
  | { kind: "expired" }
  /** 403: Core couldn't match this app's verifier or client; the handoff is spent. */
  | { kind: "refused" }
  /** No usable answer. Never retried: a second try could only meet a spent handoff. */
  | { kind: "failed" }

/**
 * Redeems only at an API this build approves: anything else fails here, before the verifier or
 * handoff id leaves the app (parseHandoffLink already refuses such links; this is the second check).
 */
export async function redeemHandoff(link: HandoffLink, verifier: string, client: "desktop" | "mobile", profile: DesktopProfile, opts: OriginOptions = {}): Promise<Redemption> {
  if (!isApprovedApiBase(link.apiBase, profile, opts)) return { kind: "failed" }
  let res: Response
  try {
    res = await fetch(`${link.apiBase}/api/auth/companion-handoff`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ client, handoff_id: link.handoffId, code_verifier: verifier }),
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

export const HANDOFF_EXPIRED = "That sign-in expired or was already used. Start again from this device."
export const HANDOFF_REFUSED = "Gravitre couldn't confirm that sign-in came from this device, so it was refused. Start again from this device."
export const HANDOFF_FAILED = "Gravitre didn't finish signing you in. Start again from this device."
export const HANDOFF_LOST = "This device lost track of that sign-in, so it was ignored. Start again from this device."

export function redemptionMessage(r: Exclude<Redemption, { kind: "ok" }>): string {
  return r.kind === "expired" ? HANDOFF_EXPIRED : r.kind === "refused" ? HANDOFF_REFUSED : HANDOFF_FAILED
}

/**
 * Desktop keeps the verifier in memory only, never on disk: the app keeps running while the
 * browser is open. If it was restarted in between, the sign-in is started again.
 */
let held: { code: string; verifier: string; challenge: string } | null = null

/** Makes this sign-in's verifier and returns the challenge for the browser. Replaces any earlier one. */
export async function holdVerifier(code: string): Promise<string> {
  const verifier = newVerifier()
  const challenge = await challengeFor(verifier)
  held = { code, verifier, challenge }
  return challenge
}

/** The challenge for the sign-in this app is waiting on, to open the browser again. */
export function heldChallenge(code: string): string | null {
  return held && held.code === code ? held.challenge : null
}

/** Gives the verifier out once, for the sign-in it was made for. */
export function takeVerifier(code: string): string | null {
  if (!held || held.code !== code) return null
  const { verifier } = held
  held = null
  return verifier
}

export function dropVerifier() {
  held = null
}
