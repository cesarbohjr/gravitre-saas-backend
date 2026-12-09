import {
  decidedByLine,
  environmentLabel,
  lockNote,
  policyCopy,
  riskLabel,
  slaLine,
  sourcePhrase,
  typeLabel,
  whatWillHappen,
  type Approval,
} from "@web/components/approvals/decision-queue/model"

export type DetailRow = { term: string; value: string; href?: string; mono?: boolean }

export type ApprovalDetail = {
  heading: string
  kind: string
  waiting: string
  sla: { text: string; breached: boolean } | null
  rows: DetailRow[]
  policy: { title: string; body: string } | null
  risk: string | null
  lock: string
  /** Set when Core lists the request for another environment than this phone is signed in to. */
  environmentMismatch: string | null
}

/**
 * What the phone shows before a decision, built from the web Approvals view model so the wording
 * is the same on every surface. Links are web paths; the phone opens them on gravitre.app.
 */
export function approvalDetail(a: Approval, sessionEnvironment: string, now = Date.now()): ApprovalDetail {
  const requestEnv = (a.environment || "").toLowerCase()
  const phoneEnv = (sessionEnvironment || "production").toLowerCase()
  return {
    heading: a.title,
    kind: `${typeLabel(a)}${sourcePhrase(a)}`,
    waiting: decidedByLine(a, now),
    sla: slaLine(a, now),
    rows: whatWillHappen(a),
    policy: policyCopy(a),
    risk: a.context.riskLevel ? riskLabel(a.context.riskLevel) : null,
    lock: lockNote(a),
    environmentMismatch:
      requestEnv && requestEnv !== phoneEnv
        ? `This request is for ${environmentLabel(requestEnv)}, and this phone is signed in to ${environmentLabel(phoneEnv)}. Decide it on gravitre.app in ${environmentLabel(requestEnv)}.`
        : null,
  }
}

/** Core keeps a reject reason with the decision; a very long one is cut before sending, never silently. */
export const REJECT_REASON_MAX = 500
