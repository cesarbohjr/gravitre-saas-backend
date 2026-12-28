"use client"

import { useEffect, useRef, useState } from "react"
import Link from "next/link"
import { Button } from "@/components/ui/button"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog"
import { TYPE } from "@/lib/design-system"
import { objectivesApi, type ObjectiveExecution, type ObjectivePlayChoice, type ObjectiveStrategyProposal } from "@/lib/api"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { executionHeadline, executionStepView, outcomeUnknown, refusalMessage, startedFirst, stepName } from "@/lib/goals/execution-steps"

/** A random id for one start attempt. */
function newAttemptKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
}

const TONE = { ok: "text-foreground", wait: "text-foreground", stop: "text-danger-text" } as const

type Choice = ObjectivePlayChoice & { name: string }

type Props = {
  choices?: Choice[]
  objectiveId: string
  revisionId?: string | null
  /** This revision holds a confirmed record. Core starts it only when that exact revision is named. */
  prepared?: boolean
  strategyReviewRequired?: boolean
  /** The workspace and environment this goal was loaded in. Every call is pinned to it. */
  scope: RequestWorkspaceScope | undefined
  /** True when Core lists at least one plan step that is not blocked. */
  hasReadyStep: boolean
  /** The exact change confirmed for this plan, in words. */
  change?: string | null
  /** This exact plan already has a run. Core starts a saved plan once, so starting it again is not offered. */
  alreadyStarted?: boolean
  /** The step that can't start until someone chooses its ticket. */
  needsTicket?: string | null
  /** Nothing else in this plan is ready, so there's nothing to start until the ticket is chosen. */
  needsTicketBlocks?: boolean
  /** This goal's newest run. Starting again adds another one, so its state is said first. */
  priorRun?: { href: string; open: boolean; /** Its approval can no longer start it. */ outdated?: boolean; /** Core runs one at a time per Play, and this plan has only one to start. */ blocks?: boolean } | null
  onChanged: () => void
}

/**
 * Start the plan (CR-7) or re-check it. Neither result is assumed: Core says what happened to each
 * step. One Idempotency-Key names one attempt and is reused only when that attempt's outcome is
 * unknown, so Core answers with the first result instead of starting runs twice. No auto-retry.
 */
export function ObjectivePlanActions({ choices = [], objectiveId, revisionId, prepared, strategyReviewRequired, scope, hasReadyStep, change, needsTicket, needsTicketBlocks, alreadyStarted, priorRun, onChanged }: Props) {
  const [proposal, setProposal] = useState<ObjectiveStrategyProposal | null>(null)
  const pending = proposal && strategyReviewRequired && proposal.revisionId === revisionId ? proposal : null
  const [busy, setBusy] = useState<"replan" | "execute" | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [execution, setExecution] = useState<ObjectiveExecution | null>(null)
  const [choice, setChoice] = useState<Choice | null>(null)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [unknownOutcome, setUnknownOutcome] = useState(false)
  const lock = useRef(false)
  const attemptKey = useRef<string | null>(null)
  // Starting disables the button that had focus. Put focus on Core's answer, so a keyboard or
  // screen-reader user lands on what happened instead of the top of the page.
  const answerRef = useRef<HTMLHeadingElement | null>(null)
  const errorRef = useRef<HTMLParagraphElement | null>(null)
  const startedHere = useRef(false)
  useEffect(() => {
    if (!startedHere.current || busy) return
    startedHere.current = false
    ;(execution ? answerRef.current : errorRef.current)?.focus()
  }, [busy, execution, error])

  async function replan(confirm?: ObjectiveStrategyProposal) {
    if (lock.current || !scope) return
    lock.current = true
    setBusy("replan")
    setError(null)
    setMessage(null)
    try {
      setProposal(null)
      const result = confirm
        ? await objectivesApi.replan(objectiveId, scope, { revisionId: confirm.revisionId, fingerprint: confirm.fingerprint, confirmed: true })
        : await objectivesApi.replan(objectiveId, scope)
      if (result.strategyProposal) {
        if (strategyReviewRequired && result.strategyProposal.revisionId === revisionId) {
          setProposal(result.strategyProposal)
        } else {
          setMessage("The plan changed. Review the latest plan before checking again.")
          onChanged()
        }
        return
      }
      setMessage(result.changed && typeof result.revision === "number" ? `Plan updated to revision ${result.revision}.` : "Plan checked. Nothing changed.")
      onChanged()
    } catch (err) {
      if (confirm) onChanged()
      setError(err instanceof Error && err.message ? err.message : "The plan wasn't checked.")
    } finally {
      lock.current = false
      setBusy(null)
    }
  }

  async function execute() {
    setConfirmOpen(false)
    if (lock.current || !scope) return
    attemptKey.current ??= newAttemptKey()
    startedHere.current = true
    lock.current = true
    setBusy("execute")
    setError(null)
    setMessage(null)
    try {
      const result = choice
        ? await objectivesApi.execute(objectiveId, scope, attemptKey.current, {
            revisionId: choice.revisionId, playKey: choice.playKey, decisionId: choice.decisionId,
          })
        : await objectivesApi.execute(objectiveId, scope, attemptKey.current, prepared && revisionId ? { revisionId } : undefined)
      attemptKey.current = null
      setUnknownOutcome(false)
      setExecution(result)
    } catch (err) {
      if (outcomeUnknown(err)) {
        // Keep the key: trying again is the same attempt, not a new one.
        setUnknownOutcome(true)
        setError("Gravitre couldn't confirm whether the steps started. Some may already be running: check your runs before trying again.")
      } else {
        // Nothing was sent, or Core answered and refused: a later attempt is a new one.
        attemptKey.current = null
        setUnknownOutcome(false)
        setError(refusalMessage(err))
      }
    } finally {
      lock.current = false
      setBusy(null)
      onChanged()
    }
  }

  return (
    <section aria-labelledby="objective-actions" className="space-y-3 rounded-md border border-[color:var(--g-border)] p-4">
      <h3 id="objective-actions" className="text-base font-semibold">
        Act on this plan
      </h3>
      <p className={TYPE.bodyMuted}>
        {choices.length ? "Start ready steps runs every eligible step. You can also choose a single Play below." : "Starting creates a Play run for each ready step."} Writes to your systems still pause for approval, and nothing counts as progress until your systems confirm it.
      </p>
      {change && !alreadyStarted ? <p className="text-sm" data-testid="plan-change"><strong>What starting will ask for:</strong> {change}. It needs approval first.</p> : null}
      {needsTicket ? <p id="plan-needs-ticket" className="text-sm" role="note">No ticket is chosen yet, so {needsTicket} won&rsquo;t start. Choose and confirm the ticket above first.</p> : null}
      {priorRun ? (
        <p id="plan-prior-run" className="text-sm" role="note">
          {priorRun.open ? priorRun.outdated ? priorRun.blocks ? "An older request is still open, so nothing new can start. Open that run and reject it first. " : "An older request is out of date but still open. Open that run and reject it. " : priorRun.blocks ? "This goal already has a run that hasn’t finished, so nothing new can start yet. " : "This goal already has a run that hasn’t finished. " : "This goal already has a finished run. Check its result first, so a change isn’t made twice. "}
          <Link href={priorRun.href} className="underline underline-offset-2">View the run</Link>
        </p>
      ) : null}
      {alreadyStarted ? (
        <p id="plan-already-started" className="text-sm">
          This plan has already been started, and a plan starts only once. {change ? "To ask for another change, choose and confirm a ticket above. That makes a new plan." : "To run something else, re-check the plan first."}
        </p>
      ) : null}
      {strategyReviewRequired ? (
        <p className={TYPE.bodyMuted}>A member must review any strategy change. Progress alone does not show that the plan improved.</p>
      ) : null}
      {pending ? (
        <section aria-label="Proposed strategy" className="space-y-2">
          <h4 className="font-semibold">Review the proposed strategy</h4>
          <p>Confirming saves this plan. It starts no runs and approves no writes.</p>
          <p>Changes include {pending.changes.map(c => [c.playKey, c.change.replaceAll("_", " ")].filter(Boolean).join(" ")).join(", ")}.</p>
          {!pending.steps.length ? <p>No runnable steps would remain.</p> : null}
          <ol className="list-decimal pl-5">
            {pending.steps.map(step => (
              <li key={step.playKey}>
                {step.name || step.playKey} ({step.status})
                {Array.from(new Set([...Object.keys(step.capabilityVendors), ...Object.keys(step.capabilityActions)])).map(key => (
                  <div key={key}>{[key, step.capabilityVendors[key], step.capabilityActions[key]].filter(Boolean).join(" · ")}</div>
                ))}
                {step.approvals.map((gate, i) => (
                  <div key={i}>{gate.capability} · {gate.approval === "always" ? "Approval required" : "Policy applies"}</div>
                ))}
              </li>
            ))}
          </ol>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" disabled={busy !== null} onClick={() => setProposal(null)}>Keep current strategy</Button>
            <Button type="button" disabled={!scope || busy !== null} onClick={() => void replan(pending)}>Confirm strategy change</Button>
          </div>
        </section>
      ) : null}
      {choices.length > 0 && !alreadyStarted && !unknownOutcome && !execution && !strategyReviewRequired ? (
        <div className="space-y-2">
          {choices.map(item => (
            <div key={item.playKey} className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm">{item.name}</span>
              <Button type="button" variant="outline" disabled={!scope || busy !== null}
                aria-label={`Start only this Play: ${item.name}`}
                onClick={() => { setChoice(item); setConfirmOpen(true) }}>
                Start only this Play
              </Button>
            </div>
          ))}
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
          <AlertDialogTrigger asChild>
            <Button type="button" variant={priorRun || execution || needsTicket ? "outline" : "default"} onClick={() => { if (!unknownOutcome) setChoice(null) }}
              disabled={!scope || busy !== null || !hasReadyStep || execution !== null || ((alreadyStarted || priorRun?.blocks || Boolean(needsTicket && needsTicketBlocks)) && !unknownOutcome)}
              aria-describedby={alreadyStarted ? "plan-already-started" : priorRun?.blocks ? "plan-prior-run" : needsTicket ? "plan-needs-ticket" : undefined}>
              {busy === "execute" ? "Starting…" : unknownOutcome ? choice ? `Retry only ${choice.name}` : "Try starting again" : "Start ready steps"}
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>{choice ? `Start only ${choice.name}?` : "Start the ready steps?"}</AlertDialogTitle>
              <AlertDialogDescription>
                {unknownOutcome
                  ? "The last attempt may already have started some steps. Trying again repeats that same attempt, so Core won't start a step twice."
                  : choice ? "This revision will run only this Play. Other steps will stay unstarted. Run and write approvals still apply."
                  : "Gravitre will start the ready steps and skip advice. Any step that writes to your systems pauses for approval first."}
                {change && !unknownOutcome ? ` ${change}: this waits for approval before anything changes.` : ""}
                {priorRun && !unknownOutcome ? ` This goal already has a ${priorRun.open ? "run that hasn't finished" : "finished run"}, and starting may add another.` : ""}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction onClick={() => void execute()}>{choice ? "Start selected Play" : "Start steps"}</AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
        <Button type="button" variant="outline" onClick={() => void replan()} disabled={!scope || busy !== null || unknownOutcome}>
          {busy === "replan" ? "Checking…" : "Re-check plan"}
        </Button>
      </div>
      {!hasReadyStep ? <p className={TYPE.meta}>No step is ready to run. Review the recommendations and re-check the plan.</p> : null}

      <div aria-live="polite" className="space-y-2">
        {error ? (
          <p role="alert" ref={errorRef} tabIndex={-1} className="text-sm font-medium text-danger-text">
            {error}
          </p>
        ) : null}
        {unknownOutcome ? (
          <p className="text-sm">
            <Link href="/runs" className="underline underline-offset-2">Open your runs</Link> to see what started.
          </p>
        ) : null}
        {message ? <p className="text-sm">{message}</p> : null}
      </div>

      {execution ? (
        <div className="space-y-2" data-testid="objective-execution">
          <h4 ref={answerRef} tabIndex={-1} className="text-sm font-semibold">{executionHeadline(execution)}</h4>
          <ul className="divide-y divide-divide">
            {startedFirst(execution.steps).map((step, index) => {
              const view = executionStepView(step)
              return (
                <li key={`${index}-${step.playKey ?? "plan"}`} className="py-2">
                  <p className="text-sm font-medium">
                    {step.playKey ? (
                      <Link href={`/plays/${encodeURIComponent(step.playKey)}`} className="hover:underline">
                        {stepName(step)}
                      </Link>
                    ) : (
                      stepName(step)
                    )}
                  </p>
                  <p className={`text-sm ${TONE[view.tone]}`}>{view.label}</p>
                  {view.detail ? <p className={TYPE.meta}>{view.detail}</p> : null}
                </li>
              )
            })}
          </ul>
          <p className={TYPE.meta}>
            See the runs in <Link href="/runs" className="underline underline-offset-2">Runs</Link> and pending writes in <Link href="/approvals" className="underline underline-offset-2">Approvals</Link>. This plan won't be started again from here.
          </p>
        </div>
      ) : null}
    </section>
  )
}
