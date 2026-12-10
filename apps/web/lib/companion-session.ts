/**
 * Separate sign-in for the desktop app, the phone app and the browser extension.
 *
 * Each companion gets its own Supabase session (its own refresh token), so it
 * can stay signed in past the web token's one-hour lifetime without fighting
 * the web app over refresh-token rotation. Renewed by the companion through
 * POST /api/auth/companion-refresh.
 */
export type CompanionSession = {
  accessToken: string
  refreshToken: string
  expiresAt: number | null
}

/**
 * The only client that still receives tokens directly is the browser extension, which gets them
 * through chrome.runtime messaging, never a URL. The desktop and phone apps use createCompanionHandoff.
 */
export type CompanionClient = "extension"

export async function createCompanionSession(
  webAccessToken: string,
  client: CompanionClient,
): Promise<CompanionSession> {
  const res = await fetch("/api/auth/companion-session", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${webAccessToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ client }),
  })
  const body = (await res.json().catch(() => ({}))) as {
    access_token?: string
    refresh_token?: string
    expires_at?: number
    detail?: unknown
  }
  if (!res.ok || !body.access_token || !body.refresh_token) {
    // A validation error's detail is a list, not a sentence: never show it raw.
    const detail = typeof body.detail === "string" && body.detail.trim() ? body.detail : ""
    throw new Error(detail || "Could not create a session for this device. Try again.")
  }
  return {
    accessToken: body.access_token,
    refreshToken: body.refresh_token,
    expiresAt: typeof body.expires_at === "number" ? body.expires_at : null,
  }
}

/** Core's S256 challenge format: base64url of a SHA-256 digest, no padding. */
export const CODE_CHALLENGE_PATTERN = /^[A-Za-z0-9_-]{43}$/
const HANDOFF_ID_PATTERN = /^[A-Za-z0-9_-]{43}$/

export type CompanionHandoff = { handoffId: string; expiresAt: number }

/**
 * Asks Core to authorize a native app's session without handing this page any token. Core binds
 * the session to the app's S256 challenge and returns only a single-use handoff id; the app redeems
 * it with the verifier that never left the device (POST /api/auth/companion-handoff).
 */
export async function createCompanionHandoff(
  webAccessToken: string,
  client: "mobile" | "desktop",
  codeChallenge: string,
): Promise<CompanionHandoff> {
  if (!CODE_CHALLENGE_PATTERN.test(codeChallenge)) {
    throw new Error("This sign-in request isn't complete. Start again from the app.")
  }
  const res = await fetch("/api/auth/companion-session", {
    method: "POST",
    headers: { Authorization: `Bearer ${webAccessToken}`, "Content-Type": "application/json" },
    body: JSON.stringify({ client, code_challenge: codeChallenge, code_challenge_method: "S256" }),
  })
  const body = (await res.json().catch(() => ({}))) as { handoff_id?: unknown; expires_at?: unknown; detail?: unknown; access_token?: unknown }
  if (!res.ok || typeof body.handoff_id !== "string" || !HANDOFF_ID_PATTERN.test(body.handoff_id) || typeof body.expires_at !== "number") {
    const detail = typeof body.detail === "string" && body.detail.trim() ? body.detail : ""
    throw new Error(detail || "Could not create a session for this device. Try again.")
  }
  return { handoffId: body.handoff_id, expiresAt: body.expires_at }
}
