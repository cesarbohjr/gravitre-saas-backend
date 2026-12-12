import { desktopProfile, PRODUCTION_PROFILE, startupBlock, type DesktopProfile } from "@companion/profile"

/**
 * Which Gravitre this phone build talks to, by the same rule as desktop. Production is the default.
 * A QA build is a separate app (app.gravitre.mobile.qa: its own Keychain service), answers only
 * gravitre-qa:// sign-in links, keeps only sessions for its own QA origins, and never falls back to
 * production. Build it with VITE_GRAVITRE_QA_APP_BASE and VITE_GRAVITRE_QA_API_BASE set and
 * `tauri ios build --config src-tauri/tauri.qa.conf.json --config "$(node qa/qa-csp.mjs)"` (runs `pnpm build:qa`;
 * the second config is the CSP naming exactly those QA origins, see qa/qa-csp.mjs).
 */
export type PhoneProfile = DesktopProfile

export const PHONE_IDENTIFIERS = Object.freeze({ production: "app.gravitre.mobile", qa: "app.gravitre.mobile.qa" })

export const phoneProfile = desktopProfile

export { PRODUCTION_PROFILE }

/** This build's profile, read once from the build's environment. */
export const BUILD_PROFILE = phoneProfile(((import.meta as { env?: Record<string, string | undefined> }).env) ?? {})

/** Why this phone app must not start (profile missing, or built for the other app), or null. */
export function phoneStartupBlock(profile: PhoneProfile | { error: string }, identifier: string | null): string | null {
  return startupBlock(profile, identifier, PHONE_IDENTIFIERS)
}
