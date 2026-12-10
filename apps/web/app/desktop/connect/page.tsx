"use client"

import { Suspense, useEffect, useMemo, useState } from "react"
import { useSearchParams } from "next/navigation"
import { useAuth } from "@/lib/auth-context"
import { getSelectedOrgFromStorage } from "@/lib/org-context"
import { PRODUCTION_BACKEND_URL, publicAppUrl } from "@/lib/public-urls"
import { Button } from "@/components/ui/button"
import { CODE_CHALLENGE_PATTERN, createCompanionHandoff } from "@/lib/companion-session"
import { desktopCallbackScheme } from "@/lib/desktop-callback"

// The desktop app shows the same code while it waits, and only accepts a
// deep link that carries it back.
const CODE_PATTERN = /^[A-Z0-9]{3} ?[A-Z0-9]{3}$/

/**
 * Auth bridge for the Tauri desktop companion.
 * Reuses the web login (no second sign-in) and asks Core to authorize a separate session for the
 * desktop app, bound to the challenge the app sent. This page never holds a desktop token: the
 * gravitre://auth link carries only Core's single-use handoff id, which only the app that holds
 * the verifier can redeem.
 */
export function DesktopConnectInner() {
  const params = useSearchParams()
  const rawCode = (params.get("code") || "").toUpperCase()
  const code = CODE_PATTERN.test(rawCode) ? rawCode : ""
  const rawChallenge = params.get("code_challenge") || ""
  const challenge = CODE_CHALLENGE_PATTERN.test(rawChallenge) && params.get("code_challenge_method") === "S256" ? rawChallenge : ""
  const { session, loading } = useAuth()
  const [orgId, setOrgId] = useState("")
  const [status, setStatus] = useState("")
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    setOrgId(getSelectedOrgFromStorage()?.id || "")
  }, [session])

  const ready = useMemo(
    () => Boolean(session?.access_token && orgId && code && challenge),
    [session?.access_token, orgId, code, challenge],
  )

  useEffect(() => {
    if (loading) setStatus("Checking your Gravitre session…")
    else if (!session) setStatus("Sign in to Gravitre, then return here to connect Desktop.")
    else if (!orgId) setStatus("Select an organization in the app, then connect Desktop.")
    else if (!code) setStatus("Open this page from the Gravitre desktop app's sign-in button.")
    else if (!challenge) setStatus("This sign-in came from an older version of Gravitre Desktop. Update the app, then start again from it.")
    else setStatus("Check that the code below matches the one in the desktop app, then authorize.")
  }, [loading, session, orgId, code, challenge])

  const connect = async () => {
    if (!ready || !session?.access_token || !orgId) return
    setBusy(true)
    setStatus("Creating a session for the desktop app…")
    try {
      const handoff = await createCompanionHandoff(session.access_token, "desktop", challenge)
      // No token in the link: only the handoff id, which is useless without the app's verifier.
      const link = new URLSearchParams({
        handoff_id: handoff.handoffId,
        org_id: orgId,
        code: code.replace(" ", ""),
        environment: "production",
        api_base: PRODUCTION_BACKEND_URL,
        app_base: publicAppUrl(),
      })
      setStatus("Opening the desktop app…")
      // An absolute custom-scheme URL for the desktop app, not a page of this site.
      const callback = new URL(`${desktopCallbackScheme(process.env.NEXT_PUBLIC_DESKTOP_CALLBACK_SCHEME)}://auth?${link.toString()}`)
      window.location.assign(callback.href)
      setTimeout(() => {
        setBusy(false)
        setStatus(
          "If the desktop app did not open, make sure Gravitre Desktop is installed and still waiting, then try again.",
        )
      }, 1500)
    } catch (err) {
      setBusy(false)
      setStatus(err instanceof Error ? err.message : "Could not connect the desktop app.")
    }
  }

  return (
    <div className="mx-auto flex min-h-[60vh] max-w-lg flex-col justify-center gap-4 p-6">
      <h1 className="text-2xl font-semibold tracking-tight">Connect Gravitre Desktop</h1>
      <p className="text-sm text-muted-foreground">
        Uses your existing gravitre.app login and organization — same identity as web and the
        Chrome extension. Chat, activity, and approvals stay in the companion; Settings, Meson,
        Agents, and Billing open in the browser.
      </p>
      {code ? (
        <div className="rounded-lg border border-divide p-4 text-center">
          <p className="text-xs text-muted-foreground">Sign-in code</p>
          <p className="mt-1 font-mono text-2xl font-semibold tracking-[0.2em]">
            {code.replace(/^(.{3}) ?(.{3})$/, "$1 $2")}
          </p>
        </div>
      ) : null}
      <p className="text-sm">{status}</p>
      <div className="flex gap-2">
        <Button disabled={!ready || busy} onClick={connect}>
          {busy ? "Connecting…" : "Authorize Desktop"}
        </Button>
        {!session ? (
          <Button variant="outline" asChild>
            <a href={`/login?next=${encodeURIComponent(`/desktop/connect${returnQuery(code.replace(" ", ""), challenge)}`)}`}>Sign in</a>
          </Button>
        ) : null}
      </div>
    </div>
  )
}

/** The query that brings the person back to this same sign-in after logging in. */
function returnQuery(code: string, challenge: string): string {
  if (!code) return ""
  const q = new URLSearchParams({ code })
  if (challenge) {
    q.set("code_challenge", challenge)
    q.set("code_challenge_method", "S256")
  }
  return `?${q.toString()}`
}

export default function DesktopConnectPage() {
  return (
    <Suspense fallback={<div className="p-6 text-sm text-muted-foreground">Loading…</div>}>
      <DesktopConnectInner />
    </Suspense>
  )
}
