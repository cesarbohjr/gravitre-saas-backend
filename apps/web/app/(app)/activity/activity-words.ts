import { looksLikeCode, plainLabel } from "@/lib/display-names"
import { withoutIds } from "@/lib/plain-english"
import { isStatusTitle } from "@/lib/runs/run-outcome-display"
import { isVerified, reportedOnly } from "@/lib/activity-view-summary"
import type { BusinessOutcomeDto } from "@/components/gravitre/business-outcome/business-outcome-view"

const readable = (text: string | null | undefined) => withoutIds(text ?? "")
const low = (value: string | null | undefined) => String(value ?? "").trim().toLowerCase()

export const isWaiting = (outcome: BusinessOutcomeDto) => ["pending_approval", "awaiting_approval"].includes(low(outcome.status))
export const isRejected = (outcome: BusinessOutcomeDto) =>
  low(outcome.status) === "rejected" || (low(outcome.status) === "cancelled" && low(outcome.sections?.approval?.status) === "rejected")

const STATUS_WORDS: Record<string, string> = {
  pending_approval: "Waiting for approval",
  awaiting_approval: "Waiting for approval",
  partial_success: "Partly done",
  flagged_for_review: "Needs a review",
  verification_inconclusive: "Couldn’t confirm",
  in_progress: "Running",
}

/** The status in words. A rejection is stored as a cancelled run, so it's named for what happened. */
export function statusWord(outcome: BusinessOutcomeDto): string {
  if (isRejected(outcome)) return "Rejected"
  const status = low(outcome.status || outcome.lifecycleState)
  return STATUS_WORDS[status] ?? plainLabel(status)
}

export function plainStatus(status: string | null | undefined): string {
  return STATUS_WORDS[low(status)] ?? plainLabel(low(status))
}

/** What the work was. The API's own title often only repeats the status; the last step says what it was for. */
export function outcomeTitle(outcome: BusinessOutcomeDto): string {
  const own = readable(outcome.title).replace(/^failed\s*[—–:-]\s*/i, "").trim()
  const workflow = (outcome.workflowName ?? "").trim()
  // A run that stopped is titled with its error, which "What happened" already says. Name the work instead.
  const errorAsTitle = Boolean(workflow) && ["failed", "verification_inconclusive", "partial_success"].includes(low(outcome.status))
  if (own && !errorAsTitle && !looksLikeCode(own) && !isStatusTitle(own)) return own
  if (workflow) return workflow
  const last = (outcome.sections?.timeline ?? []).map((step) => stepName(step.label)).filter(Boolean).at(-1)
  return last || "Workflow run"
}

export function stepName(label: string | null | undefined): string {
  const text = readable(label)
  return looksLikeCode(text) ? plainLabel(text) : text
}

export type StepState = { label: string; word: string; dot: "ok" | "fail" | "run" | ""; summary: string | null }

/** Each step's own state. A step that never ran says so; it is not "waiting for approval". */
export function stepStates(outcome: BusinessOutcomeDto): StepState[] {
  const open = isWaiting(outcome) || ["running", "in_progress", "queued"].includes(low(outcome.status))
  return (outcome.sections?.timeline ?? []).map((step, index) => {
    const status = low(step.status)
    const [word, dot] = ((): [string, StepState["dot"]] => {
      if (/fail|error/.test(status)) return ["Failed", "fail"]
      if (/reject/.test(status)) return ["Rejected", "fail"]
      if (/approval/.test(status)) return open ? ["Waiting for approval", "run"] : ["Didn’t run", ""]
      if (/^(running|in_progress)$/.test(status)) return ["Running", "run"]
      if (/skip/.test(status)) return ["Skipped", ""]
      if (/^(completed|success|succeeded|done|verified|approved)$/.test(status)) return ["Done", "ok"]
      if (!status || /pending|queued/.test(status)) return [open ? "Not started" : "Didn’t run", ""]
      return [status === "unknown" ? "Not known" : plainLabel(status, "Not known"), ""]
    })()
    return { label: stepName(step.label) || `Step ${index + 1}`, word, dot, summary: readable(step.summary) || null }
  })
}

const neverRan = (step: StepState) => step.word === "Didn’t run" || step.word === "Not started"

/** One line on what happened. Only what the outcome reports; nothing about a result nobody checked. */
export function outcomeLine(outcome: BusinessOutcomeDto): string {
  const steps = stepStates(outcome)
  const own = readable(outcome.sections?.summary)
  const all = own.match(/^All (\d+) changes? confirmed\b/i)
  if (all) return all[1] === "1" ? "The app confirmed the change." : `The app confirmed all ${all[1]} changes.`
  if (own && !looksLikeCode(own) && !isStatusTitle(own) && !/^[[{]/.test(own)) return own
  if (isWaiting(outcome)) return "Nothing changes until someone approves."
  const done = steps.filter((step) => step.dot === "ok").length
  if (["running", "in_progress", "queued"].includes(low(outcome.status))) return done ? `${done} of ${steps.length} steps finished so far.` : "It hasn’t finished yet."
  // Only when every step is known not to have run. A state we can't read may have changed something.
  if (steps.length && steps.every(neverRan)) return "It stopped before any step ran."
  const failed = steps.find((step) => step.dot === "fail")
  if (failed) return `It stopped at “${failed.label}”.`
  if (steps.some((step) => step.word === "Not known")) return "We can’t tell how far it got. Check the app before you run it again."
  if (steps.length) return done === steps.length ? `All ${done} ${done === 1 ? "step" : "steps"} finished.` : `${done} of ${steps.length} steps finished.`
  return ""
}

export type Verdict = { tone: "green" | "red" | "amber" | ""; label: string; detail: string | null }

export function verdictOf(outcome: BusinessOutcomeDto): Verdict {
  const v = outcome.sections?.verification
  const detail = readable(v?.finding) || null
  if (reportedOnly(v)) return { tone: "", label: "Reported, not checked", detail: null }
  if (isVerified(v)) return { tone: "green", label: "Verified", detail }
  if (v?.confidence === "accepted_unproven") return { tone: "amber", label: "Accepted, not yet proven", detail }
  if (isWaiting(outcome) || ["running", "in_progress", "queued"].includes(low(outcome.status))) return { tone: "", label: "Not checked yet", detail }
  if (stepStates(outcome).length > 0 && stepStates(outcome).every(neverRan)) {
    return { tone: "", label: "Nothing to check", detail }
  }
  // It ran, and the app never confirmed the change. It may be there, so this isn't a failure to redo.
  if (low(outcome.status) === "verification_inconclusive") return { tone: "amber", label: "Couldn’t confirm", detail }
  return { tone: "red", label: "Not verified", detail }
}

/** Stored fields as words. Nested values are listed too. A bare id and anything secret are left out. */
export function plainFields(value: unknown): Array<[string, string]> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return []
  return Object.entries(value as Record<string, unknown>).flatMap(([key, raw]): Array<[string, string]> => {
    if (/token|secret|password|api_?key|authorization|credential/i.test(key)) return []
    const label = plainLabel(key.replace(/([a-z])([A-Z])/g, "$1_$2").toLowerCase())
    // "before" and "after" hold the same names, so the group stays in the label.
    if (raw && typeof raw === "object" && !Array.isArray(raw)) return plainFields(raw).map(([name, text]) => [label ? `${label}: ${name[0].toLowerCase()}${name.slice(1)}` : name, text])
    if (Array.isArray(raw)) {
      // Text and numbers stay exactly as they are: an amount or a date must never read as something else.
      const items = raw.filter((v) => typeof v === "string" || typeof v === "number").map((v) => (typeof v === "string" && looksLikeCode(v) ? plainLabel(v, "One saved record") : String(v)))
      return label && raw.length ? [[label, items.length === raw.length ? items.join(", ") : `${raw.length} ${raw.length === 1 ? "item" : "items"}`]] : []
    }
    const text = typeof raw === "boolean" ? (raw ? "Yes" : "No")
      : typeof raw === "number" ? String(raw)
        : typeof raw === "string" ? (looksLikeCode(raw) ? plainLabel(raw) : raw.trim()) : ""
    return label && text ? [[label, text]] : []
  })
}
