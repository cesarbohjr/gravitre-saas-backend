"use client"

/**
 * Presentational account-deletion request states (mock only, see lib/account-deletion-request.ts).
 * Takes no submit handler and performs no network I/O. Buttons only report intent to the parent.
 */
import { useId, useState } from "react"
import { Button } from "@/components/ui/button"
import {
  ACCOUNT_DELETION_COPY as COPY,
  ACCOUNT_DELETION_PUBLIC_PAGE,
  formatRequestTime,
  handoverWorkspaces,
  type AccountDeletionRequestState,
  type MockDeletionRequest,
  type SoleAdminWorkspace,
} from "@/lib/account-deletion-request"

export interface AccountDeletionRequestCardProps {
  state: AccountDeletionRequestState
  request?: MockDeletionRequest | null
  soleAdminWorkspaces?: readonly SoleAdminWorkspace[]
  timeZone?: string
  onIntent?: (intent: "request" | "cancel" | "hand_over" | "delete_with_account" | "check_status") => void
}

export function AccountDeletionRequestCard({
  state,
  request,
  soleAdminWorkspaces,
  timeZone,
  onIntent,
}: AccountDeletionRequestCardProps) {
  const headingId = useId()
  const ackId = useId()
  const [ack, setAck] = useState(false)
  const handover = handoverWorkspaces(soleAdminWorkspaces)
  const when = request ? formatRequestTime(request.created_at, timeZone) : null

  const tone =
    state === "unconfirmed"
      ? "border-warning/30 bg-warning/10"
      : state === "refused"
        ? "border-destructive/30 bg-destructive/5"
        : "border-border bg-card"

  let title: string
  let body: string
  if (state === "confirm") ({ title, body } = COPY.confirm)
  else if (state === "handover") ({ title, body } = { title: COPY.handover.title(handover.length), body: COPY.handover.body })
  else if (state === "received") ({ title, body } = COPY.received)
  else if (state === "open") ({ title, body } = COPY.open)
  else if (state === "unconfirmed") ({ title, body } = COPY.unconfirmed)
  else if (state === "refused") ({ title, body } = COPY.refused)
  else ({ title, body } = COPY.signedOut)

  return (
    <section
      aria-labelledby={headingId}
      data-account-deletion-state={state}
      className={`w-full max-w-md rounded-xl border p-5 text-sm shadow-sm ${tone}`}
    >
      <p className="mb-3 text-xs font-medium text-muted-foreground" data-mock-notice>
        {COPY.preview}
      </p>
      <h2 id={headingId} className="text-base font-semibold text-foreground">
        {title}
      </h2>
      <p className="mt-2 text-muted-foreground" role={state === "unconfirmed" || state === "refused" ? "status" : undefined}>
        {body}
      </p>

      {state === "handover" && (
        <ul className="mt-3 space-y-1.5" aria-label="Workspaces you're the only admin of">
          {handover.map((w) => (
            <li key={w.id} className="flex items-center justify-between rounded-md border border-border px-3 py-2">
              <span className="font-medium text-foreground">{w.name}</span>
              <span className="text-xs text-muted-foreground">{COPY.handover.members(w.member_count)}</span>
            </li>
          ))}
        </ul>
      )}

      {(state === "received" || state === "open") && request && (
        <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
          <dt className="text-muted-foreground">Request</dt>
          <dd className="font-mono text-foreground">{request.request_id}</dd>
          {when && (
            <>
              <dt className="text-muted-foreground">Received</dt>
              <dd className="text-foreground">{when}</dd>
            </>
          )}
        </dl>
      )}

      {state === "confirm" && (
        <>
          <p className="mt-2 text-muted-foreground">{COPY.confirm.signOutNote}</p>
          <div className="mt-4 flex items-start gap-2">
            <input
              id={ackId}
              type="checkbox"
              className="mt-0.5 size-4"
              checked={ack}
              onChange={(e) => setAck(e.target.checked)}
            />
            <label htmlFor={ackId} className="text-foreground">
              {COPY.confirm.acknowledge}
            </label>
          </div>
        </>
      )}

      <div className="mt-4 flex flex-wrap gap-2">
        {state === "confirm" && (
          <>
            <Button variant="destructive" disabled={!ack} onClick={() => onIntent?.("request")}>
              {COPY.confirm.action}
            </Button>
            <Button variant="outline" onClick={() => onIntent?.("cancel")}>
              {COPY.confirm.cancel}
            </Button>
          </>
        )}
        {state === "handover" && (
          <>
            <Button onClick={() => onIntent?.("hand_over")}>{COPY.handover.handOver}</Button>
            <Button variant="outline" onClick={() => onIntent?.("delete_with_account")}>
              {COPY.handover.deleteAnyway}
            </Button>
          </>
        )}
        {state === "unconfirmed" && (
          <Button variant="outline" onClick={() => onIntent?.("check_status")}>
            {COPY.unconfirmed.action}
          </Button>
        )}
        {state === "signed_out" && (
          <a
            href={ACCOUNT_DELETION_PUBLIC_PAGE}
            className="inline-flex items-center rounded-md border border-border px-3 py-2 text-[13px] font-medium text-foreground"
          >
            {COPY.signedOut.action}
          </a>
        )}
      </div>
    </section>
  )
}
