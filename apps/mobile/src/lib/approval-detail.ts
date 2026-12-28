import { askedFor, askedLine, dueLine } from "@companion/decision"
import {
  approveOffered,
  cannotApproveNote,
  decidedByLine,
  environmentLabel,
  isWorkflowGate,
  lockNote,
  policyCopy,
  riskLabel,
  whatWillHappen,
  whoDecides,
  type Approval,
} from "@web/components/approvals/decision-queue/model"

export type DetailRow = { term: string; value: string; href?: string; mono?: boolean }

export type ApprovalDetail = {
  heading: string
  /** "Maya Torres asked 4 minutes ago". */
  asked: string
  waiting: string
  due: { text: string; late: boolean } | null
  who: string
  rows: DetailRow[]
  policy: { title: string; body: string } | null
  risk: string | null
  /** False when Core says this person can't approve it: the page then says who must, and offers no Approve. */
  canApprove: boolean
  /** What approving does, or why there is no Approve. */
  lock: string
  /** Set when Core lists the request for another environment than this phone is signed in to. */
  environmentMismatch: string | null
}

/**
 * What the phone shows before a decision, built from the web Approvals view model so the wording
 * is the same on every surface. Links are web paths; the phone opens them on gravitre.app.
 */
export function approvalDetail(a: Approval, sessionEnvironment: string, now = Date.now(), viewerId: string | null = null): ApprovalDetail {
  const requestEnv = (a.environment || "").toLowerCase()
  const phoneEnv = (sessionEnvironment || "production").toLowerCase()
  const heading = askedFor(a)
  const changes = whatWillHappen(a).filter((r) => r.term === "Change")
  const reads = isWorkflowGate(a) ? a.steps.filter((s) => s.access === "read" && !s.mayChange).length : 0
  // Left out only when the page already says it: the change in the heading, the usual environment, one approval.
  const rows = whatWillHappen(a).filter((r) => !(
    (r.term === "Change" && changes.length === 1 && r.value === heading) ||
    (r.term === "Approvals needed" && r.value === "1") ||
    (r.term === "Action" && isWorkflowGate(a) && a.gateType !== "chat_orchestration_plan")
  ))
  if (reads) rows.splice(rows[rows.length - 1]?.term === "Run" ? rows.length - 1 : rows.length, 0, { term: "Other steps", value: `${reads} ${reads === 1 ? "step that only reads" : "steps that only read"}` })
  const canApprove = approveOffered(a)
  return {
    heading,
    asked: askedLine(a, now),
    waiting: decidedByLine(a, now),
    due: dueLine(a, now),
    who: whoDecides(a),
    rows,
    policy: policyCopy(a),
    risk: a.context.riskLevel ? riskLabel(a.context.riskLevel) : null,
    canApprove,
    lock: canApprove ? lockNote(a) : cannotApproveNote(a, viewerId),
    environmentMismatch:
      requestEnv && requestEnv !== phoneEnv
        ? `This request is for ${environmentLabel(requestEnv)}, and this phone is signed in to ${environmentLabel(phoneEnv)}. Decide it on gravitre.app in ${environmentLabel(requestEnv)}.`
        : null,
  }
}

/** Core keeps a reject reason with the decision; a very long one is cut before sending, never silently. */
export const REJECT_REASON_MAX = 500
