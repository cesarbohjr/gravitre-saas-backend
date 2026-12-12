/**
 * Links into an approval or an assignment on the phone, in the desktop's own format and rules
 * (`@companion/open-links`): gravitre://open?view=appr|assign&select=<id>&org=<orgId>, so one link
 * opens the same item on either app. A QA build answers only gravitre-qa://open.
 *
 * A link only opens an item's detail. It never approves, rejects or pauses anything, never starts
 * the microphone, and never switches workspace by itself: another workspace the person is in is
 * offered first, and one they aren't in is refused.
 */
import { decideOpenLink, parseOpenLink, type OpenLink } from "@companion/open-links"
import type { PhoneProfile } from "./profile"

export type PhoneTab = "approvals" | "assignments"
export type PhoneTarget = { tab: PhoneTab; select: string }
export type PhoneOpenLink = { link: OpenLink; target: PhoneTarget }

const TAB_FOR: Partial<Record<OpenLink["view"], PhoneTab>> = { appr: "approvals", assign: "assignments" }

/** A link the phone can open: the desktop's format, an approval or assignment view, and an item id. */
export function parsePhoneOpenLink(url: string, profile: Pick<PhoneProfile, "scheme">): PhoneOpenLink | null {
  const link = parseOpenLink(url, profile)
  if (!link || !link.select) return null
  const tab = TAB_FOR[link.view]
  return tab ? { link, target: { tab, select: link.select } } : null
}

export type PhoneLinkDecision =
  | { kind: "go"; target: PhoneTarget }
  | { kind: "confirm-switch"; orgId: string; name: string; target: PhoneTarget }
  | { kind: "wait" }
  | { kind: "refuse"; reason: string }

export function decidePhoneOpenLink(
  open: PhoneOpenLink,
  currentOrgId: string,
  organizations: Array<{ id: string; name: string }> | null,
): PhoneLinkDecision {
  const d = decideOpenLink(open.link, currentOrgId, organizations)
  if (d.kind === "go") return { kind: "go", target: open.target }
  if (d.kind === "confirm-switch") return { kind: "confirm-switch", orgId: d.orgId, name: d.name, target: open.target }
  if (d.kind === "wait") return d
  return { kind: "refuse", reason: "That link is for a workspace you aren't in on this phone, so nothing was opened." }
}

export const LINK_APPROVAL_GONE = "That approval isn't waiting for you any more, so nothing was opened."
export const LINK_ASSIGNMENT_GONE = "That assignment isn't in this workspace's list, so nothing was opened."
