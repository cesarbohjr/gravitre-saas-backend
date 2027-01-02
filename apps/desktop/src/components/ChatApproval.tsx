import { approveOffered, whatWillHappen, type Approval } from "@web/components/approvals/decision-queue/model"
import { useStore } from "../store"
import { ChatIcon } from "../lib/chat-parts"
import { askedFor, rowMeta } from "../lib/decision"
import type { PendingTask } from "../lib/api"
import { Logo } from "../ui"

/** Rows that describe the request rather than a value it writes. */
const ABOUT = new Set(["Action", "App", "Workflow", "Environment", "Approvals needed", "Proposed on", "Impact", "Run"])
const FITS = 5

/**
 * A request waiting in this conversation. "Approve" is here only when everything it would write is on the card;
 * otherwise, and for whoever can't decide it, the way on is the full request in Approvals.
 */
export function ChatApproval({ request: a }: { request: Approval }) {
  const { go, approveWithUndo, canApprove } = useStore()
  const values = whatWillHappen(a).filter((r) => !ABOUT.has(r.term))
  // A value the title already says in full isn't repeated under it.
  const shown = values.slice(0, FITS).filter((r) => r.value !== askedFor(a))
  const here = canApprove && approveOffered(a) && values.length > 0 && values.length <= FITS && a.steps.length <= 1
  const review = () => go({ view: "appr", select: a.id })
  return (
    <div className="gc-ok" role="group" aria-label={`Needs approval: ${askedFor(a)}`}>
      <div className="gc-ok-h">
        <span className="ic"><Logo system={a.context.integration || a.steps.find((s) => s.access === "write")?.app || null} fallback="·" onWhite /></span>
        <div>
          <p>{askedFor(a)}</p>
          <small>{rowMeta(a)}</small>
        </div>
        <span className="gc-pill">Needs approval</span>
      </div>
      <div className="gc-ok-b">
        {shown.length ? (
          <dl className="gc-rows">
            {shown.map((r, i) => <div key={i} style={{ display: "contents" }}><dt>{r.term}</dt><dd>{r.value}</dd></div>)}
          </dl>
        ) : null}
        {values.length > FITS ? <p>{values.length - FITS} more in the full request.</p> : null}
      </div>
      <div className="gc-ok-f">
        {here ? <button type="button" className="gc-btn" data-kind="main" onClick={() => approveWithUndo(a)}><ChatIcon name="check" />Approve</button> : null}
        <button type="button" className="gc-btn" data-kind={here ? undefined : "main"} onClick={review}>Review</button>
        <span className="note">Nothing changes until it’s approved</span>
      </div>
    </div>
  )
}

/** The same card before the request has reached this computer: what Gravitre asked for, and the way to it. */
export function PendingCard({ task }: { task: PendingTask }) {
  const { go } = useStore()
  return (
    <div className="gc-ok" role="group" aria-label={`Needs approval: ${task.title}`}>
      <div className="gc-ok-h">
        <span className="ic"><Logo fallback="·" onWhite /></span>
        <div>
          <p>{task.title}</p>
          {task.steps.length ? <small>{task.steps.length} {task.steps.length === 1 ? "step" : "steps"}</small> : null}
        </div>
        <span className="gc-pill">Needs approval</span>
      </div>
      <div className="gc-ok-b">{task.steps.length ? <ol>{task.steps.map((s, i) => <li key={i}>{s}</li>)}</ol> : null}</div>
      <div className="gc-ok-f">
        <button type="button" className="gc-btn" data-kind="main" onClick={() => go("appr")}>Review</button>
        <span className="note">Nothing changes until it’s approved</span>
      </div>
    </div>
  )
}
