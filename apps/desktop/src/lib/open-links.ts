/**
 * gravitre://open links and notification targets. A link can only move between views: it never
 * types into Ask, starts the microphone, approves anything or switches workspace by itself.
 * Each build answers only its own scheme, as sign-in links do: a QA build opens gravitre-qa://open
 * and never gravitre://open, and production never opens a QA link.
 */
import type { Nav, View } from "../store"
import { PRODUCTION_PROFILE, type DesktopProfile } from "./profile"

const VIEWS: readonly View[] = ["home", "brief", "ask", "voice", "assign", "appr", "act", "inbox", "settings"]
const ID = /^[A-Za-z0-9_.:-]{1,128}$/

export type OpenLink = { view: View; select: string | null; orgId: string | null }

/** gravitre://open?view=appr&select=<id>&org=<orgId>. Anything else, or any bad value, is refused. */
export function parseOpenLink(url: string, profile: Pick<DesktopProfile, "scheme"> = PRODUCTION_PROFILE): OpenLink | null {
  let u: URL
  try {
    u = new URL(url)
  } catch {
    return null
  }
  if (u.protocol !== `${profile.scheme}:`) return null
  // gravitre://open?… parses with host "open" (or pathname "//open" on some engines).
  const target = (u.host || u.pathname.replace(/^\/+/, "")).toLowerCase()
  if (target !== "open") return null
  const view = u.searchParams.get("view") as View | null
  if (!view || !VIEWS.includes(view)) return null
  const select = u.searchParams.get("select")
  const orgId = u.searchParams.get("org")
  if (select != null && !ID.test(select)) return null
  if (orgId != null && !ID.test(orgId)) return null
  return { view, select: select || null, orgId: orgId || null }
}

export function openLinkUrl(nav: Pick<Nav, "view" | "select">, orgId: string, profile: Pick<DesktopProfile, "scheme"> = PRODUCTION_PROFILE): string {
  const q = new URLSearchParams({ view: nav.view })
  if (nav.select) q.set("select", nav.select)
  q.set("org", orgId)
  return `${profile.scheme}://open?${q.toString()}`
}

export type LinkDecision =
  | { kind: "go"; nav: Nav }
  /** Another workspace this person is in: ask first, never switch silently. */
  | { kind: "confirm-switch"; orgId: string; name: string; nav: Nav }
  /** Workspaces not loaded yet: decide again once they are. */
  | { kind: "wait" }
  | { kind: "refuse"; reason: string }

export function decideOpenLink(
  link: OpenLink,
  currentOrgId: string,
  organizations: Array<{ id: string; name: string }> | null,
): LinkDecision {
  const nav: Nav = { view: link.view, select: link.select }
  if (!link.orgId || link.orgId === currentOrgId) return { kind: "go", nav }
  if (!organizations) return { kind: "wait" }
  const org = organizations.find((o) => o.id === link.orgId)
  if (!org) return { kind: "refuse", reason: "That link is for a workspace you aren't in on this computer, so nothing was opened." }
  return { kind: "confirm-switch", orgId: org.id, name: org.name || "another workspace", nav }
}

/**
 * The OS notification can't carry a target, so the last one sent is remembered: if Gravitre is
 * brought forward soon after (usually by clicking it), it opens there, in the same workspace only.
 */
export type NativeTarget = { nav: Nav; orgId: string; at: number }
export const NATIVE_TARGET_MS = 2 * 60_000

export function takeNativeTarget(target: NativeTarget | null, currentOrgId: string, now: number): Nav | null {
  if (!target) return null
  if (target.orgId !== currentOrgId) return null
  if (now - target.at > NATIVE_TARGET_MS || now < target.at) return null
  return target.nav
}

export type MissingApproval =
  | { kind: "holding" }
  | { kind: "decided"; status: string }
  | { kind: "gone" }

/**
 * Why an approval a link or notification pointed at isn't in the queue. The screen says so and
 * shows no other approval in its place.
 */
export function missingApproval(
  id: string,
  queue: Array<{ id: string }>,
  holding: Set<string>,
  history: Array<{ id: string; status?: string | null }>,
): MissingApproval | null {
  if (queue.some((a) => a.id === id)) return null
  if (holding.has(id)) return { kind: "holding" }
  const past = history.find((a) => a.id === id)
  if (past) return { kind: "decided", status: (past.status || "decided").toLowerCase() }
  return { kind: "gone" }
}
