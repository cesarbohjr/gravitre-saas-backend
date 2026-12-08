/**
 * Which Gravitre this desktop build talks to. Production is the default. A QA build is a separate
 * app with its own identifier (app.gravitre.desktop.qa, so its own keychain entries and store),
 * its own sign-in callback scheme (gravitre-qa://) and its own origins. A QA build never falls back
 * to production: without safe, non-production QA origins it refuses to start, and each build
 * refuses the other's sign-in links.
 *
 * Build a QA app with VITE_GRAVITRE_PROFILE=qa, VITE_GRAVITRE_QA_APP_BASE and
 * VITE_GRAVITRE_QA_API_BASE, and `tauri build --config src-tauri/tauri.qa.conf.json`.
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
