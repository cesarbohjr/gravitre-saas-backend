"use client"

import Link from "next/link"
import { useEffect, useId, useRef, useState } from "react"
import useSWR from "swr"
import { Button } from "@/components/ui/button"
import { connectorsApi, objectivesApi, type ObjectiveProgress } from "@/lib/api"
import { TYPE } from "@/lib/design-system"
import { FRESHSERVICE_STATUSES as STATUSES, TICKET_STATUS_ACTION as TICKET_ACTION, freshserviceStatusLabel } from "@/lib/planned-change"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { classifyWriteFailure } from "@/lib/write-outcome"

const FIELD = "min-h-11 w-full rounded-md border border-[color:var(--g-border)] bg-transparent px-3 text-sm"

type Props = { progress: ObjectiveProgress; scope: RequestWorkspaceScope | undefined; onChanged: () => void; /** A run of this goal still waiting for approval. */ waitingRunHref?: string }

/**
 * Choose the one ticket a plan step may change. Core re-reads it in Freshservice first and saves a
 * new plan revision. This approves nothing: the change still waits for its own approval.
 */
export function ObjectiveTicketInput({ progress, scope, onChanged, waitingRunHref }: Props) {
  const step = progress.plan.find((s) => s.status === "ready" && Object.values(s.capabilityActions ?? {}).includes(TICKET_ACTION))
  const wanted = Boolean(step && progress.revisionId && scope)
  const { data, error: loadError } = useSWR(
    wanted && scope ? ["goal-ticket-connectors", scope.orgId, scope.environment] : null,
    () => connectorsApi.list(scope),
  )
  const [connectorId, setConnectorId] = useState("")
  const [ticket, setTicket] = useState("")
  const [status, setStatus] = useState(4)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const lock = useRef(false)
  // Checking disables the button that had focus. Put focus on the answer, so the keyboard keeps its place.
  const answerRef = useRef<HTMLParagraphElement | null>(null)
  const checkedHere = useRef(false)
  useEffect(() => {
    if (!checkedHere.current || busy) return
    checkedHere.current = false
    answerRef.current?.focus()
  }, [busy])
  const id = useId()

  if (!step || !progress.revisionId) return null
  const desks = (data?.connectors ?? []).filter((c) => (c.vendor || c.type) === "freshservice")
  const desk = connectorId || (desks.length === 1 ? desks[0].id : "")
  const number = /^\d{1,15}$/.test(ticket.trim()) ? Number(ticket.trim()) : 0
  const chosen = progress.planHistory?.[0]?.reason === "confirmed_capability_input"
  const input = progress.confirmedInput
  const chosenStatus = input ? freshserviceStatusLabel(input.status) : null
  const missing = !data || loadError ? null
    : desks.length === 0 ? "desk"
      : !desk ? "Choose the service desk to continue."
        : number < 1 ? "Enter the ticket number, digits only, to continue." : null

  async function confirm() {
    if (lock.current || !scope || !step || !progress.revisionId || !desk || number < 1) return
    lock.current = true
    checkedHere.current = true
    setBusy(true)
    setError(null)
    setSaved(null)
    try {
      const result = await objectivesApi.confirmTicket(
        progress.objectiveId,
        { revisionId: progress.revisionId, playKey: step.playKey, connectorId: desk, ticketId: number, targetStatus: status },
        scope,
      )
      if (result.status === "prepared" || result.status === "replayed") {
        setSaved(`Ticket ${number} will be set to ${STATUSES.find((s) => s.value === status)?.label} after you start the plan and the change is approved.`)
        onChanged()
      } else {
        setError(`${(result.reason ?? "Gravitre needs more detail about this ticket").replace(/[.\s]+$/, "")}. Nothing was saved.`)
      }
    } catch (err) {
      const failure = classifyWriteFailure(err)
      if (failure.status === 403) setError("Only owners and admins can choose the ticket. Nothing was saved.")
      else if (failure.kind === "refused" || failure.kind === "existing") setError(`${(failure.detail ?? "Gravitre refused this ticket").replace(/[.\s]+$/, "")}. Nothing was saved.`)
      else if (failure.kind === "not_sent") setError("Nothing was sent, because your workspace changed.")
      else {
        setError("Gravitre couldn't confirm whether the ticket was saved. Check the plan's latest revision below before trying again.")
        onChanged()
      }
    } finally {
      lock.current = false
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby={`${id}-title`} className="mb-4 space-y-3 rounded-md border border-[color:var(--g-border)] p-4">
      <h3 id={`${id}-title`} className="text-base font-semibold">{chosen && !saved ? `The ticket chosen for ${step.name}` : `Choose the ticket ${step.name} should change`}</h3>
      {input && chosenStatus && !saved ? (
        <p className="text-sm" data-testid="chosen-ticket">Chosen: <strong>ticket {input.ticketId}</strong>, new status <strong>{chosenStatus}</strong>. It changes only after someone approves it.</p>
      ) : null}
      <p className={TYPE.bodyMuted}>
        {chosen && !saved ? input ? "To change a different ticket, choose it here. " : "A ticket is already chosen for this plan. Choosing again replaces it. " : ""}
        Gravitre reads the ticket in Freshservice before it accepts it. The change still waits for approval.
      </p>
      {waitingRunHref && !saved ? (
        <p role="note" className="text-sm">
          A request from this goal is still waiting for approval. Choosing another ticket makes a new plan, and that request can&rsquo;t be approved any more.{" "}
          <Link href={waitingRunHref} className="underline underline-offset-2">View the waiting run</Link>
        </p>
      ) : null}
      {loadError ? (
        <p role="alert" className="text-sm font-medium text-danger-text">Your connections didn&rsquo;t load. Reload the page to choose a ticket.</p>
      ) : (
        <form
          className="grid gap-3 sm:grid-cols-3"
          onSubmit={(event) => {
            event.preventDefault()
            void confirm()
          }}
        >
          <label className="space-y-1" htmlFor={`${id}-desk`}>
            <span className="block text-sm font-medium">Service desk</span>
            <select id={`${id}-desk`} className={FIELD} value={desk} disabled={busy} onChange={(e) => setConnectorId(e.target.value)}>
              <option value="" disabled>{data ? "Choose one" : "Loading…"}</option>
              {desks.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label className="space-y-1" htmlFor={`${id}-ticket`}>
            <span className="block text-sm font-medium">Ticket number</span>
            <input id={`${id}-ticket`} inputMode="numeric" className={FIELD} value={ticket} disabled={busy} onChange={(e) => setTicket(e.target.value)} />
          </label>
          <label className="space-y-1" htmlFor={`${id}-status`}>
            <span className="block text-sm font-medium">New status</span>
            <select id={`${id}-status`} className={FIELD} value={status} disabled={busy} onChange={(e) => setStatus(Number(e.target.value))}>
              {STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
            </select>
          </label>
          <div className="sm:col-span-3">
            <Button type="submit" variant="outline" disabled={!scope || busy || !desk || number < 1} aria-describedby={missing ? `${id}-missing` : undefined}>
              {busy ? "Checking the ticket…" : "Confirm this ticket"}
            </Button>
            {missing && !busy ? (
              <p id={`${id}-missing`} className="mt-2 text-sm">
                {missing === "desk" ? <>No Freshservice connection is ready in this workspace. <Link href="/connectors" className="underline underline-offset-2">Connect your service desk</Link>, then come back here.</> : missing}
              </p>
            ) : null}
          </div>
        </form>
      )}
      <div aria-live="polite">
        {saved ? <p ref={answerRef} tabIndex={-1} className="text-sm">{saved}</p> : null}
        {error ? <p role="alert" ref={answerRef} tabIndex={-1} className="text-sm font-medium text-danger-text">{error}</p> : null}
      </div>
    </section>
  )
}
