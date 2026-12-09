/**
 * Which Gravitre this desktop build talks to. Production is the default. A QA build is a separate
 * app with its own identifier (app.gravitre.desktop.qa, so its own keychain entries and store),
 * its own sign-in callback scheme (gravitre-qa://) and its own origins. A QA build never falls back
 * to production: without safe, non-production QA origins it refuses to start, and each build
 * refuses the other's sign-in links.
 *
 * Build a QA app with VITE_GRAVITRE_QA_APP_BASE and VITE_GRAVITRE_QA_API_BASE set and
 * `tauri build --config src-tauri/tauri.qa.conf.json`, which runs `pnpm build:qa` (vite's qa mode sets
 * VITE_GRAVITRE_PROFILE=qa). At startup the app also checks that its profile matches the identifier it
 * was packaged as, and refuses to start otherwise (StartupGate).
 */
export type DesktopProfile = {
  name: "production" | "qa"
  scheme: string
  appBase: string
  apiBase: string
  releaseFeed: string
}

export const PRODUCTION_PROFILE: DesktopProfile = Object.freeze({
  name: "production",
  scheme: "gravitre",
  appBase: "https://gravitre.app",
  apiBase: "https://gravitre-saas-backend-production.up.railway.app",
  releaseFeed: "https://gravitre.app/desktop/latest.json",
}) as DesktopProfile

const PRODUCTION_ORIGINS = new Set([PRODUCTION_PROFILE.appBase, PRODUCTION_PROFILE.apiBase, "https://www.gravitre.app"])

function qaOrigin(raw: string | undefined): string | null {
  try {
    const url = new URL(String(raw ?? "").trim())
    if (url.protocol !== "https:" || url.username || url.password) return null
    return PRODUCTION_ORIGINS.has(url.origin) ? null : url.origin
  } catch {
    return null
  }
}

export function desktopProfile(env: Record<string, string | boolean | undefined>): DesktopProfile | { error: string } {
  const name = String(env.VITE_GRAVITRE_PROFILE ?? "").trim() || "production"
  if (name === "production") return PRODUCTION_PROFILE
  if (name !== "qa") return { error: `Unknown desktop profile "${name}".` }
  const appBase = qaOrigin(env.VITE_GRAVITRE_QA_APP_BASE as string | undefined)
  const apiBase = qaOrigin(env.VITE_GRAVITRE_QA_API_BASE as string | undefined)
  if (!appBase || !apiBase) {
    return { error: "This QA build has no QA Gravitre origin set, so it won't sign in anywhere." }
  }
  return { name: "qa", scheme: "gravitre-qa", appBase, apiBase, releaseFeed: `${appBase}/desktop/latest.json` }
}

/** This build's profile, read once from the build's environment. */
// `import.meta.env` exists only under Vite; plain Node (tests/*.test.mjs) reads it as production.
export const BUILD_PROFILE = desktopProfile(((import.meta as { env?: Record<string, string | undefined> }).env) ?? {})

/** The app identifier each profile is packaged as (tauri.conf.json and tauri.qa.conf.json). */
export const APP_IDENTIFIERS = Object.freeze({ production: "app.gravitre.desktop", qa: "app.gravitre.desktop.qa" })

/**
 * Why this app must not start, or null when it may. The build profile has to match the app it was
 * packaged as: a QA package built without the QA profile would otherwise run as production.
 */
export function startupBlock(
  profile: DesktopProfile | { error: string },
  identifier: string | null,
  identifiers: { production: string; qa: string } = APP_IDENTIFIERS,
): string | null {
  if ("error" in profile) return profile.error
  if (!identifier) return "Gravitre couldn't confirm which app this is, so it won't start."
  const packagedAs = identifier === identifiers.qa ? "qa" : identifier === identifiers.production ? "production" : null
  if (!packagedAs) return `This build isn't a Gravitre app it recognizes (${identifier}), so it won't start.`
  if (packagedAs === profile.name) return null
  return packagedAs === "qa"
    ? "This is the Gravitre QA app, but it was built with the production settings, so it won't start. Rebuild it with the QA profile."
    : "This is the production Gravitre app, but it was built with the QA settings, so it won't start. Rebuild it without the QA profile."
}
