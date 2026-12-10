"use client"

import { Suspense, useEffect, useMemo, useRef, useState } from "react"
import { useSearchParams } from "next/navigation"
import { useAuth } from "@/lib/auth-context"
import { getSelectedOrgFromStorage } from "@/lib/org-context"
import { PRODUCTION_BACKEND_URL, publicAppUrl } from "@/lib/public-urls"
import { Button } from "@/components/ui/button"
import { CODE_CHALLENGE_PATTERN, createCompanionHandoff } from "@/lib/companion-session"
import { mobileCallbackScheme } from "@/lib/desktop-callback"

// The phone shows the same code while it waits, and only accepts a deep link that carries it back.
const CODE_PATTERN = /^[A-Z0-9]{3} ?[A-Z0-9]{3}$/

/**
 * Sign-in bridge for the Gravitre phone app. Reuses the web login and asks Core to authorize a
 * separate session for the phone, bound to the challenge the phone sent. This page never holds a
 * phone token: the gravitre://auth link carries only Core's single-use handoff id, which only the
 * phone can redeem, with the verifier that never left it. Nothing is sent until the person checks
 * the code and taps Authorize.
 */
export function MobileConnect() {
  const params = useSearchParams()
  const rawCode = (params.get("code") || "").toUpperCase()
  const code = CODE_PATTERN.test(rawCode) ? rawCode.replace(" ", "") : ""
  const rawChallenge = params.get("code_challenge") || ""
  const challenge = CODE_CHALLENGE_PATTERN.test(rawChallenge) && params.get("code_challenge_method") === "S256" ? rawChallenge : ""
  const { session, loading } = useAuth()
  const [orgId, setOrgId] = useState("")
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const status = useRef<HTMLParagraphElement>(null)

  useEffect(() => {
    setOrgId(getSelectedOrgFromStorage()?.id || "")
  }, [session])

  const ready = useMemo(() => Boolean(session?.access_token && orgId && code && challenge), [session?.access_token, orgId, code, challenge])

  const guidance = loading
    ? "Checking your Gravitre session…"
    : !session
      ? "Sign in to Gravitre, then come back here to connect your phone."
      : !orgId
        ? "Choose a workspace in Gravitre, then connect your phone."
        : !code
          ? "Open this page from the sign-in button in the Gravitre phone app."
          : !challenge
            ? "This sign-in came from an older version of the Gravitre phone app. Update the app, then start again from it."
            : "Check that the code below matches the one on your phone, then authorize."

  useEffect(() => {
    if (problem) status.current?.focus()
  }, [problem])

  const connect = async () => {
    if (!ready || !session?.access_token || busy) return
    setBusy(true)
    setProblem(null)
    try {
      const handoff = await createCompanionHandoff(session.access_token, "mobile", challenge)
      // No token in the link: only the handoff id, which is useless without the phone's verifier.
      const link = new URLSearchParams({
        handoff_id: handoff.handoffId,
        org_id: orgId,
        code,
        environment: "production",
        api_base: PRODUCTION_BACKEND_URL,
        app_base: publicAppUrl(),
      })
      // Set per deployment, never per link: a QA deployment hands the session to the QA phone app only.
      // An absolute custom-scheme URL for the phone app, not a page of this site.
      const callback = new URL(`${mobileCallbackScheme(process.env.NEXT_PUBLIC_MOBILE_CALLBACK_SCHEME)}://auth?${link.toString()}`)
      window.location.assign(callback.href)
      window.setTimeout(() => {
        setBusy(false)
        setProblem("If the Gravitre app didn't open, check it's installed on this phone and still showing the code, then start again from the app.")
      }, 1500)
    } catch (err) {
      setBusy(false)
      setProblem(`Your phone wasn't connected. ${err instanceof Error ? err.message : "Could not create a session for this device. Try again."}`)
    }
  }

  return (
    <div className="mx-auto flex min-h-[60vh] max-w-lg flex-col justify-center gap-4 p-6">
      <h1 className="text-2xl font-semibold tracking-tight">Connect your phone</h1>
      <p className="text-sm text-muted-foreground">
        Uses your gravitre.app sign-in and workspace. Your phone gets its own session, which you can sign out of from the app.
      </p>
      {code ? (
        <div className="rounded-lg border border-divide p-4 text-center">
          <p className="text-xs text-muted-foreground">Sign-in code</p>
          <p className="mt-1 font-mono text-2xl font-semibold tracking-[0.2em]">{code.replace(/^(.{3})(.{3})$/, "$1 $2")}</p>
        </div>
      ) : null}
      <p className="text-sm">{guidance}</p>
      {problem ? (
        <p ref={status} tabIndex={-1} role="status" className="rounded-md bg-muted p-3 text-sm">
          {problem}
        </p>
      ) : null}
      <div className="flex gap-2">
        <Button className="min-h-11" disabled={!ready || busy} onClick={connect}>
          {busy ? "Connecting…" : "Authorize this phone"}
        </Button>
        {!session && !loading ? (
          <Button variant="outline" className="min-h-11" asChild>
            <a href={`/login?next=${encodeURIComponent(`/mobile/connect${returnQuery(code, challenge)}`)}`}>Sign in</a>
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

export default function MobileConnectPage() {
  return (
    <Suspense fallback={<div className="p-6 text-sm text-muted-foreground">Loading…</div>}>
      <MobileConnect />
    </Suspense>
  )
}
