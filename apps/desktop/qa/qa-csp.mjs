#!/usr/bin/env node
/**
 * The QA desktop app's Content Security Policy, naming exactly this build's disposable QA origins.
 *
 * The production config (src-tauri/tauri.conf.json) lets the app connect only to Gravitre's own exact
 * origins; localhost is only in `devCsp`, which Tauri applies to `tauri dev` and never to a built app.
 * A QA build talks to the two origins it was built for (VITE_GRAVITRE_QA_APP_BASE,
 * VITE_GRAVITRE_QA_API_BASE), so its connect-src is exactly those plus 'self'. Same origin rule as the
 * phone's qa/qa-csp.mjs: https, no credentials in the URL, never a production origin. Without valid
 * origins this refuses (exit 1), and a QA build made without this config keeps the production CSP,
 * which reaches no QA origin (fails closed).
 *
 *   macOS / Linux:  pnpm tauri build --config src-tauri/tauri.qa.conf.json --config "$(node qa/qa-csp.mjs)"
 *   Windows:        node qa/qa-csp.mjs --out src-tauri/tauri.qa-csp.conf.json
 *                   pnpm tauri build --config src-tauri\tauri.qa.conf.json --config src-tauri\tauri.qa-csp.conf.json
 *
 * The --out file is ignored by git.
 */
import { readFileSync, writeFileSync } from "node:fs"
import { fileURLToPath } from "node:url"

const PRODUCTION_ORIGINS = new Set([
  "https://gravitre.app",
  "https://www.gravitre.app",
  "https://gravitre-saas-backend-production.up.railway.app",
])

export function qaOrigin(raw) {
  try {
    const url = new URL(String(raw ?? "").trim())
    if (url.protocol !== "https:" || url.username || url.password) return null
    return PRODUCTION_ORIGINS.has(url.origin) ? null : url.origin
  } catch {
    return null
  }
}

/** The production CSP with connect-src replaced by 'self' and the two QA origins, or { error }. */
export function qaCsp(env, productionCsp) {
  const app = qaOrigin(env.VITE_GRAVITRE_QA_APP_BASE)
  const api = qaOrigin(env.VITE_GRAVITRE_QA_API_BASE)
  if (!app || !api) {
    return { error: "Set VITE_GRAVITRE_QA_APP_BASE and VITE_GRAVITRE_QA_API_BASE to https, non-production QA origins." }
  }
  const directives = productionCsp.split(";").map((d) => d.trim()).filter(Boolean)
  if (!directives.some((d) => d.startsWith("connect-src "))) return { error: "The production CSP has no connect-src." }
  const connect = ["connect-src", "'self'", ...new Set([app, api])].join(" ")
  return { csp: directives.map((d) => (d.startsWith("connect-src ") ? connect : d)).join("; ") }
}

export function productionCsp() {
  const config = JSON.parse(readFileSync(new URL("../src-tauri/tauri.conf.json", import.meta.url), "utf8"))
  return config.app.security.csp
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const result = qaCsp(process.env, productionCsp())
  if ("error" in result) {
    console.error(result.error)
    process.exit(1)
  }
  const json = JSON.stringify({ app: { security: { csp: result.csp } } })
  const out = process.argv.indexOf("--out")
  if (out !== -1) {
    if (!process.argv[out + 1]) {
      console.error("--out needs a file path.")
      process.exit(1)
    }
    writeFileSync(process.argv[out + 1], json)
  } else {
    process.stdout.write(json)
  }
}
