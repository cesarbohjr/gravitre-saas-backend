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
  key: string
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
  fingerprint: string
  fingerprintShort: string
}

export type ProposedWritesReading =
  | { state: "none" }
  | { state: "unreadable" }
  | { state: "ready"; writes: ProposedWrite[]; key: string }

const isRecord = (v: unknown): v is Record<string, unknown> => Boolean(v) && typeof v === "object" && !Array.isArray(v)

function display(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value)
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
  for (const entry of raw) {
    if (!isRecord(entry)) return { state: "unreadable" }
    const action = typeof entry.invoke_action === "string" ? entry.invoke_action.trim() : ""
    const fingerprint = typeof entry.fingerprint === "string" ? entry.fingerprint.trim() : ""
    const nodeId = typeof entry.node_id === "string" ? entry.node_id : ""
    if (!action || !fingerprint || !isRecord(entry.arguments)) return { state: "unreadable" }
    const target: ProposedWriteEntry[] = []
    const fields: ProposedWriteEntry[] = []
    const routing: ProposedWriteEntry[] = []
    for (const [key, value] of Object.entries(entry.arguments)) {
      const item = { key, value: display(value) }
      if (PROPOSED_WRITE_ROUTING_KEYS.has(key)) routing.push(item)
      else if (isTargetKey(key)) target.push(item)
      else fields.push(item)
    }
    if (target.length + fields.length === 0) return { state: "unreadable" }
    writes.push({ nodeId, action, target, fields, routing, fingerprint, fingerprintShort: fingerprint.slice(0, 12) })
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
