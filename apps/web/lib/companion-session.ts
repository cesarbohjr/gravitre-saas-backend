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

/** "mobile" needs Core's companion-session to accept it; until then Core refuses it and the page says so. */
export type CompanionClient = "desktop" | "extension" | "mobile"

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
