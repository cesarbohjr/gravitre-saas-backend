/**
 * What people see in place of stored values. An internal id, status key or action name is never shown:
 * a person is named, a thing is named, and an id is only ever copied for support (SupportReference).
 * Shared by the web, desktop and phone apps, so it imports nothing.
 */

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i
// Letters and digits together. A long number on its own (an invoice, a phone, a record number) is something people read.
const LONG_HEX = /(?<![a-z0-9])(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{12,}(?![a-z0-9])/i
const ANY_ID = new RegExp(`\\s*[("'“\`#]*(?:${UUID.source}|${LONG_HEX.source})[)"'”\`]*`, "gi")
const KEY = /^[a-z][a-z0-9]*(?:[_.:][a-z0-9]+)+$/

const hasId = (text: string) => UUID.test(text) || LONG_HEX.test(text)

/** An id or a stored key, not something a person wrote. */
export function looksLikeCode(value: string | null | undefined): boolean {
  const text = (value ?? "").trim()
  return hasId(text) || KEY.test(text)
}

/** Someone's name, else a readable name from their email, else the fallback. Never an id. */
export function personName(name?: string | null, email?: string | null, fallback = "A teammate"): string {
  const own = (name ?? "").trim()
  if (own && !own.includes("@") && !looksLikeCode(own)) return own
  const local = ((email ?? "").trim() || (own.includes("@") ? own : "")).split("@")[0].split("+")[0]
  if (!local || hasId(local)) return fallback
  return local.split(/[._-]+/).filter(Boolean).map((part) => part[0].toUpperCase() + part.slice(1)).join(" ") || fallback
}

const SHORT = new Set(["api", "crm", "csv", "hr", "id", "it", "msp", "pdf", "roi", "seo", "sla", "sms", "sop", "url"])
const BRANDS: Record<string, string> = {
  freshservice: "Freshservice", hubspot: "HubSpot", quickbooks: "QuickBooks", github: "GitHub", gitlab: "GitLab",
  linkedin: "LinkedIn", pagerduty: "PagerDuty", servicenow: "ServiceNow", connectwise: "ConnectWise", clickup: "ClickUp",
}

/** A stored key as words: "awaiting_approval" → "Awaiting approval", "sla_rescue" → "SLA rescue". */
export function plainLabel(value: string | null | undefined, fallback = ""): string {
  const text = (value ?? "").trim()
  if (!text) return fallback
  // Only the id goes. The rest of a sentence says what is being decided, so it always stays.
  if (/\s/.test(text)) return text.replace(ANY_ID, "").replace(/\s+([.,;:!?])/g, "$1").trim() || fallback
  if (hasId(text)) return fallback
  const words = text.split(/[_.:-]+/).filter(Boolean).map((word) => {
    const low = word.toLowerCase()
    return BRANDS[low] ?? (SHORT.has(low) ? low.toUpperCase() : word === word.toUpperCase() ? low : word)
  })
  return words.length ? words[0][0].toUpperCase() + words[0].slice(1) + (words.length > 1 ? ` ${words.slice(1).join(" ")}` : "") : fallback
}
