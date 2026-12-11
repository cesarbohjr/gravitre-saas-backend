import { normalizeEnvironment } from "@/lib/environment-context"

/** Links from Gravitre for desktop carry the workspace they were made in as `ws` and `env` query parameters. */

/** True when this page was opened with a link for a workspace (`ws`, `env`) and that workspace isn't the active one. */
export function linkMismatch(wantOrg: string | null, wantEnv: string | null, orgId: string | null, environment: string): boolean {
  if (!wantOrg) return false
  return !(wantOrg === orgId && (!wantEnv || wantEnv === environment))
}

/**
 * The same check from a query string, for code that runs on the client outside the render path (no Suspense needed).
 * `orgId` null means the active workspace isn't known yet, which counts as a mismatch for a tagged link.
 */
export function linkedElsewhere(search: string, orgId: string | null, environment: string): boolean {
  const params = new URLSearchParams(search)
  const wantOrg = params.get("ws")?.trim() || null
  const wantEnv = params.get("env") ? normalizeEnvironment(params.get("env")) : null
  return linkMismatch(wantOrg, wantEnv, orgId, environment)
}

