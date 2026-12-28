import { changeLine, isPastSla, parseTime, timeAgo, type Approval } from "@web/components/approvals/decision-queue/model"

/** What the person is deciding: the change itself when the plan fixes it, else the request's own title. Desktop and phone. */
export function askedFor(a: Approval): string {
  return changeLine(a) ?? a.title
}

/** Whole units, for sentences: "3 hours", "1 day". */
function span(ms: number): string {
  const mins = Math.max(1, Math.floor(ms / 60_000))
  const [n, unit] = mins < 60 ? [mins, "minute"] : mins < 1440 ? [Math.floor(mins / 60), "hour"] : [Math.floor(mins / 1440), "day"]
  return `${n} ${unit}${n === 1 ? "" : "s"}`
}

/** "Due in 3 hours" / "Overdue", or null when the request has no deadline. */
export function dueLine(a: Approval, now = Date.now()): { text: string; late: boolean } | null {
  if (isPastSla(a, now)) return { text: "Overdue", late: true }
  const deadline = parseTime(a.slaDeadline)
  return deadline == null ? null : { text: `Due in ${span(deadline - now)}`, late: false }
}

/** "Maya Torres asked 4 minutes ago". */
export function askedLine(a: Approval, now = Date.now()): string {
  return [a.requestedBy, "asked", timeAgo(a.requestedAt, now)].filter(Boolean).join(" ")
}

/** The list row's second line: who asked, the deadline, and whether somebody else has to decide. */
export function rowMeta(a: Approval, now = Date.now()): string {
  const due = dueLine(a, now)?.text
  return [
    a.requestedBy,
    due ? due[0].toLowerCase() + due.slice(1) : null,
    a.planChanged ? "out of date" : a.viewerCanApprove === false ? "someone else has to approve" : null,
  ].filter(Boolean).join(" · ")
}

/** "2 requests need a decision." The queue is shared, so it doesn't say whose decisions they are. */
export function waitingLine(n: number): string {
  return n === 0 ? "Nothing is waiting for a decision." : n === 1 ? "1 request needs a decision." : `${n} requests need a decision.`
}
