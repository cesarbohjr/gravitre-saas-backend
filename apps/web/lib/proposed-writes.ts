/**
 * The exact writes an in-run approval gate seals (owner decision F1b option a, #638 7675525840).
 * Core puts them in the run's `approval_context.proposed_writes`: node, action, exact arguments and
 * a fingerprint. The approver must see each write before Approve can be used, so anything Front
 * can't read in full blocks Approve rather than being shown in part.
 */

/** Keys that choose which connected provider runs the write; Core leaves them out of the seal. */
export const PROPOSED_WRITE_ROUTING_KEYS = new Set([
  "connector_id", "preferred_vendor", "_capability_fallback",
  "_capability_resolved_from", "_capability_resolved_vendor",
])

export interface ProposedWriteEntry {
  /** The argument name, with hidden characters made visible. */
  key: string
  /** The exact value: strings quoted and escaped, everything else as JSON, hidden characters made visible. */
  value: string
}

export interface ProposedWrite {
  nodeId: string
  action: string
  /** Arguments that name the record being written (keys ending in id). */
  target: ProposedWriteEntry[]
  /** Every other sealed argument, exactly as Core sent it. */
  fields: ProposedWriteEntry[]
  /** Provider routing, shown for completeness; not part of the seal. */
  routing: ProposedWriteEntry[]
  /** Names of the values that came with the event that started the run, hidden characters made visible. */
  fromEvent: string[]
  fingerprint: string
  fingerprintShort: string
  /** Some action, argument name or value contains characters that would otherwise be invisible. */
  hasHiddenCharacters: boolean
}

export type ProposedWritesReading =
  | { state: "none" }
  | { state: "unreadable" }
  | { state: "ready"; writes: ProposedWrite[]; key: string }

const isRecord = (v: unknown): v is Record<string, unknown> => Boolean(v) && typeof v === "object" && !Array.isArray(v)

/**
 * Characters that render as nothing, as ordinary space, or reorder text: C0 and C1 controls (JSON
 * already escapes C0 inside values; names are not JSON), zero-width and joiners, bidi controls and
 * isolates, soft hyphen, BOM, variation selectors, tag characters, musical format controls
 * (U+1D173–U+1D17A), and every space other than
 * U+0020. The marker's own opening bracket is listed too, so a literal marker can't pass for one.
 */
const HIDDEN = /[\u0000-\u001F\u007F-\u00A0\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180B-\u180F\u2000-\u200F\u2028-\u202F\u205F-\u206F\u2800\u3000\u3164\uFE00-\uFE0F\uFEFF\uFFA0\uFFF0-\uFFFB\u27E6]|\uDB40[\uDC00-\uDDEF]|\uD834[\uDD73-\uDD7A]/g

function codePointLabel(ch: string): string {
  return `⟦U+${(ch.codePointAt(0) ?? 0).toString(16).toUpperCase().padStart(4, "0")}⟧`
}

/** Replaces each hidden character with a visible ⟦U+XXXX⟧ marker. */
export function revealHidden(text: string): { text: string; hidden: boolean } {
  let hidden = false
  const out = text.replace(HIDDEN, (ch) => {
    hidden = true
    return codePointLabel(ch)
  })
  return { text: out, hidden }
}

/**
 * The exact sealed value as text: JSON for every value, so a string is quoted and escaped ("123"
 * is not 123, "null" is not null, a newline shows as \n), objects stay compact JSON, and hidden
 * characters are made visible.
 */
export function exactValue(value: unknown): { text: string; hidden: boolean } {
  // Compact on purpose: JSON escapes every control character inside strings, so any raw control
  // character left in the text would be formatting, and there is none to confuse with a value.
  const json = JSON.stringify(value)
  return revealHidden(json ?? String(value))
}

/**
 * A whole number beyond 2^53 has already been rounded by JSON parsing, so the value on screen would
 * not be the sealed one. Such a write can't be shown exactly and counts as unreadable.
 */
function hasUnsafeInteger(value: unknown): boolean {
  if (typeof value === "number") return Number.isInteger(value) && !Number.isSafeInteger(value)
  if (Array.isArray(value)) return value.some(hasUnsafeInteger)
  if (isRecord(value)) return Object.values(value).some(hasUnsafeInteger)
  return false
}

function isTargetKey(key: string): boolean {
  return /(^|_)ids?$/i.test(key) || /[a-z]Ids?$/.test(key)
}

/** Reads `approval_context.proposed_writes`. Absent: "none". Present but not fully readable: "unreadable". */
export function readProposedWrites(approvalContext: unknown): ProposedWritesReading {
  if (!isRecord(approvalContext) || !("proposed_writes" in approvalContext)) return { state: "none" }
  const raw = approvalContext.proposed_writes
  if (!Array.isArray(raw) || raw.length === 0) return { state: "unreadable" }
  const writes: ProposedWrite[] = []
  const seen = new Set<string>()
  for (const entry of raw) {
    if (!isRecord(entry)) return { state: "unreadable" }
    const action = typeof entry.invoke_action === "string" ? entry.invoke_action.trim() : ""
    const fingerprint = typeof entry.fingerprint === "string" ? entry.fingerprint.trim() : ""
    const nodeId = typeof entry.node_id === "string" ? entry.node_id.trim() : ""
    // Every write names its step: without it two writes can't be told apart (or keyed on screen).
    if (!nodeId || !action || !fingerprint || !isRecord(entry.arguments)) return { state: "unreadable" }
    if (hasUnsafeInteger(entry.arguments)) return { state: "unreadable" }
    const id = `${nodeId}:${fingerprint}`
    if (seen.has(id)) return { state: "unreadable" }
    seen.add(id)
    const shownAction = revealHidden(action)
    let hidden = shownAction.hidden
    const target: ProposedWriteEntry[] = []
    const fields: ProposedWriteEntry[] = []
    const routing: ProposedWriteEntry[] = []
    for (const [key, value] of Object.entries(entry.arguments)) {
      const shownKey = revealHidden(key)
      const shownValue = exactValue(value)
      hidden = hidden || shownKey.hidden || shownValue.hidden
      const item = { key: shownKey.text, value: shownValue.text }
      if (PROPOSED_WRITE_ROUTING_KEYS.has(key)) routing.push(item)
      else if (isTargetKey(key)) target.push(item)
      else fields.push(item)
    }
    if (target.length + fields.length === 0) return { state: "unreadable" }
    const outside = entry.from_event ?? []
    if (!Array.isArray(outside) || !outside.every((name) => typeof name === "string")) return { state: "unreadable" }
    const fromEvent = outside.map((name: string) => revealHidden(name))
    hidden = hidden || fromEvent.some((name) => name.hidden)
    writes.push({
      nodeId, action: shownAction.text, target, fields, routing, fromEvent: fromEvent.map((name) => name.text), fingerprint,
      fingerprintShort: fingerprint.slice(0, 12), hasHiddenCharacters: hidden,
    })
  }
  return { state: "ready", writes, key: writes.map((w) => `${w.nodeId}:${w.fingerprint}`).join("|") }
}

/**
 * Approve stays unavailable while the gate has proposed writes that are unreadable, or that
 * haven't been shown yet (shownKey is set by the panel after it has rendered those exact writes).
 */
export function proposedWritesGateClosed(reading: ProposedWritesReading, shownKey: string | null): boolean {
  if (reading.state === "none") return false
  if (reading.state === "unreadable") return true
  return shownKey !== reading.key
}
