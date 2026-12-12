/**
 * Native sign-in lifecycle qualification for the Gravitre phone app, QA builds only.
 *
 * The five cases run against any LifecycleHost: the browser tier (jsdom, the real App with a simulated
 * process restart) or a native driver on an attached iOS simulator / Android emulator. The cases use
 * Core's existing companion handoff contract unchanged; this file adds no second auth implementation.
 *
 * Results carry only booleans, counts and origins. They never carry a token, a refresh token or a
 * verifier, so a report can be attached to an issue as it is.
 *
 * Nothing in src/ imports this folder, so it is never part of a phone build (see qa-harness-isolation).
 */

export type Platform = "ios" | "android" | "browser"

export interface LifecycleSnapshot {
  /** The app shows a signed-in screen. */
  signedIn: boolean
  /** Origins of the session in secure storage, or null when none is stored. */
  storedApiBase: string | null
  storedAppBase: string | null
  /** How many times the app called Core's handoff redemption (POST /api/auth/companion-handoff). */
  redemptions: number
  /** Origins (scheme://host only, no paths or queries) of every request the app has made. */
  requestOrigins: string[]
  /** The code screen is up: a sign-in is still waiting for the browser. */
  waitingForBrowser: boolean
  /** The sign-in screen offers "Continue with your browser", so the person can start again. */
  offersStartAgain: boolean
  /** A status note tells the person the last sign-in ended (timed out, expired or refused) and to start again. */
  saysSignInEnded: boolean
}

export interface LifecycleHost {
  readonly platform: Platform
  /** The build's own profile: scheme and origins the app answers to. */
  readonly profile: { name: string; scheme: string; appBase: string; apiBase: string }
  /** Cold start. `url` is the deep link the OS launched the app with, if any. */
  launch(options?: { url?: string }): Promise<void>
  /** Ends the app's process. Secure storage and the pending sign-in survive, as on a phone. */
  terminate(): Promise<void>
  /** Taps "Continue with your browser"; returns the code shown to the person (never the verifier). */
  startSignIn(): Promise<{ code: string }>
  /** Moves the device clock forward (an interrupted sign-in left waiting longer than its limit). */
  advanceClock(ms: number): Promise<void>
  /** A deep link arriving while the app is running. */
  deliverLink(url: string): Promise<void>
  signOut(): Promise<void>
  snapshot(): Promise<LifecycleSnapshot>
}

export type CaseId =
  | "cold_callback_after_restart"
  | "one_time_redemption"
  | "sign_out_then_relaunch"
  | "interrupted_sign_in_recovery"
  | "qa_production_origin_separation"

export const LIFECYCLE_CASES: ReadonlyArray<{ id: CaseId; title: string }> = [
  { id: "cold_callback_after_restart", title: "Sign-in link opens the app cold after the process was ended" },
  { id: "one_time_redemption", title: "A sign-in link is redeemed once; copies, warm or cold, call Core no more" },
  { id: "sign_out_then_relaunch", title: "After sign-out and a relaunch the app is signed out with nothing stored" },
  { id: "interrupted_sign_in_recovery", title: "An interrupted or expired sign-in ends safely and the person can start again" },
  { id: "qa_production_origin_separation", title: "A QA build ignores production links and keeps only QA origins" },
]

export type CaseStatus = "pass" | "fail" | "blocked"
export interface CaseResult { id: CaseId; status: CaseStatus; checks: Array<{ check: string; ok: boolean }>; reason?: string }

/** The handoff link Core's web page sends back: a handoff id and the code, never a token. */
export function handoffLink(scheme: string, code: string, origins: { appBase: string; apiBase: string }, handoffId = "H".repeat(43)): string {
  return `${scheme}://auth?${new URLSearchParams({
    handoff_id: handoffId, org_id: "org-qa-lifecycle", code, environment: "production",
    api_base: origins.apiBase, app_base: origins.appBase,
  })}`
}

/** How long a started sign-in waits for the browser, as on the phone. */
const SIGN_IN_LIMIT_MS = 5 * 60_000

const PRODUCTION = { scheme: "gravitre", appBase: "https://gravitre.app", apiBase: "https://api.gravitre.app" }

async function runCase(id: CaseId, body: (check: (name: string, ok: boolean) => void) => Promise<void>): Promise<CaseResult> {
  const checks: Array<{ check: string; ok: boolean }> = []
  try {
    await body((check, ok) => { checks.push({ check, ok }) })
  } catch (error) {
    // The message is the harness's own wording; errors from the app are not echoed (they could carry data).
    return { id, status: "fail", checks, reason: error instanceof HarnessError ? error.message : "The case stopped with an unexpected error." }
  }
  return { id, status: checks.length > 0 && checks.every((c) => c.ok) ? "pass" : "fail", checks }
}

export class HarnessError extends Error {}

/** Runs the five cases in order on one host. Refuses a non-QA build outright. */
export async function runLifecycle(host: LifecycleHost): Promise<CaseResult[]> {
  if (host.profile.name !== "qa" || host.profile.scheme === PRODUCTION.scheme || host.profile.apiBase === PRODUCTION.apiBase) {
    return LIFECYCLE_CASES.map(({ id }) => ({ id, status: "blocked" as const, checks: [], reason: "Refused: this harness runs only against a disposable QA build, never production." }))
  }
  const own = host.profile
  const results: CaseResult[] = []
  let code = ""

  results.push(await runCase("cold_callback_after_restart", async (check) => {
    await host.launch()
    ;({ code } = await host.startSignIn())
    await host.terminate()
    await host.launch({ url: handoffLink(own.scheme, code, own) })
    const s = await host.snapshot()
    check("signed in from the cold-start link", s.signedIn)
    check("redeemed with Core exactly once", s.redemptions === 1)
    check("session stored for this build's own API origin", s.storedApiBase === own.apiBase)
    check("session stored for this build's own app origin", s.storedAppBase === own.appBase)
  }))

  results.push(await runCase("one_time_redemption", async (check) => {
    if (!code) throw new HarnessError("Needs the sign-in from the previous case.")
    const link = handoffLink(own.scheme, code, own)
    await host.deliverLink(link)
    const warm = await host.snapshot()
    check("a warm copy of the link calls Core no more", warm.redemptions === 1)
    check("still signed in after the copy", warm.signedIn)
    await host.terminate()
    await host.launch({ url: link })
    const cold = await host.snapshot()
    check("a cold copy of the link calls Core no more", cold.redemptions === 1)
    check("still signed in from secure storage", cold.signedIn)
  }))

  results.push(await runCase("sign_out_then_relaunch", async (check) => {
    await host.signOut()
    const after = await host.snapshot()
    check("signed out", !after.signedIn)
    check("nothing left in secure storage", after.storedApiBase === null)
    await host.terminate()
    await host.launch()
    const relaunched = await host.snapshot()
    check("still signed out after relaunch", !relaunched.signedIn)
    check("still nothing in secure storage after relaunch", relaunched.storedApiBase === null)
  }))

  results.push(await runCase("interrupted_sign_in_recovery", async (check) => {
    const before = (await host.snapshot()).redemptions
    // Interrupted: the person leaves for the browser, the process ends, and they come back after the limit.
    const { code: abandoned } = await host.startSignIn()
    await host.terminate()
    await host.advanceClock(SIGN_IN_LIMIT_MS + 60_000)
    await host.launch()
    const back = await host.snapshot()
    check("relaunched after the limit: not waiting on the abandoned sign-in", !back.waitingForBrowser)
    check("relaunched after the limit: says the sign-in ended", back.saysSignInEnded)
    check("relaunched after the limit: offers to start again", back.offersStartAgain)
    check("relaunched after the limit: signed out, nothing stored, Core not called", !back.signedIn && back.storedApiBase === null && back.redemptions === before)
    // The browser finishes late: the link for the abandoned sign-in opens the app cold.
    await host.terminate()
    await host.launch({ url: handoffLink(own.scheme, abandoned, own, "L".repeat(43)) })
    const late = await host.snapshot()
    check("a late link is not redeemed", late.redemptions === before)
    check("a late link leaves the app signed out with nothing stored", !late.signedIn && late.storedApiBase === null)
    check("a late link says to start again and offers it", late.saysSignInEnded && late.offersStartAgain)
    // In time on the phone, but Core has already expired or used the handoff (410): asked once, no retry.
    const { code: inTime } = await host.startSignIn()
    await host.deliverLink(handoffLink(own.scheme, inTime, own))
    const refused = await host.snapshot()
    check("Core's expired answer is asked for once, never retried", refused.redemptions === before + 1)
    check("after Core's expired answer: signed out, nothing stored", !refused.signedIn && refused.storedApiBase === null)
    check("after Core's expired answer: says to start again and offers it", refused.saysSignInEnded && refused.offersStartAgain && !refused.waitingForBrowser)
    // Recovery: starting again works, with one redemption, on this build's own origins.
    const { code: fresh } = await host.startSignIn()
    await host.deliverLink(handoffLink(own.scheme, fresh, own, "R".repeat(43)))
    const recovered = await host.snapshot()
    check("starting again signs in with exactly one more redemption", recovered.signedIn && recovered.redemptions === before + 2)
    check("the recovered session is stored for this build's own origins", recovered.storedApiBase === own.apiBase && recovered.storedAppBase === own.appBase)
    await host.signOut()
    const out = await host.snapshot()
    check("signed out again for the next case, nothing stored", !out.signedIn && out.storedApiBase === null)
  }))

  results.push(await runCase("qa_production_origin_separation", async (check) => {
    const before = (await host.snapshot()).redemptions
    const { code: fresh } = await host.startSignIn()
    await host.deliverLink(handoffLink(PRODUCTION.scheme, fresh, PRODUCTION, "P".repeat(43)))
    const prodLink = await host.snapshot()
    check("a production gravitre:// link is ignored: no redemption, still signed out", !prodLink.signedIn && prodLink.redemptions === before)
    // A link on this build's own scheme that names production origins can't point the app at production:
    // the build's own origins are used for the redemption and the stored session.
    await host.deliverLink(handoffLink(own.scheme, fresh, PRODUCTION, "Q".repeat(43)))
    const s = await host.snapshot()
    check("no production origin is stored", s.storedApiBase !== PRODUCTION.apiBase && s.storedAppBase !== PRODUCTION.appBase)
    check("any stored session uses this build's own origins", s.storedApiBase === null || (s.storedApiBase === own.apiBase && s.storedAppBase === own.appBase))
    check("every request went to this build's own API origin", s.requestOrigins.length > 0 && s.requestOrigins.every((o) => o === own.apiBase))
  }))

  return results
}
