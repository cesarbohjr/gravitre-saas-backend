/**
 * Every link the desktop app opens goes through here before it reaches the OS. Links come from
 * Core data (approval context, activity, answers), so they are treated as untrusted:
 *
 * - A path ("/runs/123") opens on the Gravitre web app the session belongs to.
 * - An absolute link must be https (http only for a local development server) and carry no
 *   username or password, which is how a link can disguise where it really goes.
 * - Every other scheme (javascript:, file:, data:, custom app schemes, gravitre:) is refused.
 *
 * Gravitre's own pages carry the workspace the desktop is signed in to as `ws`, so a browser
 * signed in to another workspace can tell the link wasn't meant for it.
 */
const GRAVITRE_HOST = /(^|\.)gravitre\.app$/
const LOCAL_HOST = /^(localhost|127\.0\.0\.1)$/

export type LinkScope = { orgId: string; environment: string }

export type SafeLink = { url: string; gravitre: boolean }

export function safeLink(appBase: string, target: string, scope?: LinkScope | null): SafeLink | null {
  const raw = String(target ?? "").trim()
  if (!raw || /[\u0000-\u001f\u007f]/.test(raw)) return null
  let url: URL
  try {
    // Only a path that starts with a single "/" is a path on the web app; "//host" is a host.
    if (raw.startsWith("/") && !raw.startsWith("//")) url = new URL(raw, base(appBase))
    else url = new URL(raw)
  } catch {
    return null
  }
  const local = LOCAL_HOST.test(url.hostname)
  if (url.protocol !== "https:" && !(url.protocol === "http:" && local)) return null
  if (url.username || url.password) return null
  const app = new URL(base(appBase))
  const gravitre = url.origin === app.origin || GRAVITRE_HOST.test(url.hostname)
  if (gravitre && scope?.orgId) {
    url.searchParams.set("ws", scope.orgId)
    url.searchParams.set("env", scope.environment || "production")
  }
  return { url: url.toString(), gravitre }
}

function base(appBase: string): string {
  try {
    const url = new URL(appBase)
    if (url.protocol === "https:" || (url.protocol === "http:" && LOCAL_HOST.test(url.hostname))) return url.origin
  } catch {
    /* fall through */
  }
  return "https://gravitre.app"
}
