"use client"

import { useRef, useState } from "react"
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
import { objectivesApi, type ObjectiveExecution } from "@/lib/api"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { executionHeadline, executionStepView, outcomeUnknown, refusalMessage, stepName } from "@/lib/goals/execution-steps"

/** A random id for one start attempt. */
function newAttemptKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
}

const TONE = { ok: "text-foreground", wait: "text-foreground", stop: "text-danger-text" } as const

type Props = {
  objectiveId: string
  /** The workspace and environment this goal was loaded in. Every call is pinned to it. */
  scope: RequestWorkspaceScope | undefined
  /** True when Core lists at least one plan step that is not blocked. */
  hasReadyStep: boolean
  onChanged: () => void
}

/**
 * Start the plan (CR-7) or re-check it. Neither result is assumed: Core says what happened to each
 * step. One Idempotency-Key names one attempt and is reused only when that attempt's outcome is
 * unknown, so Core answers with the first result instead of starting runs twice. No auto-retry.
 */
export function ObjectivePlanActions({ objectiveId, scope, hasReadyStep, onChanged }: Props) {
  const [busy, setBusy] = useState<"replan" | "execute" | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [execution, setExecution] = useState<ObjectiveExecution | null>(null)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [unknownOutcome, setUnknownOutcome] = useState(false)
  const lock = useRef(false)
  const attemptKey = useRef<string | null>(null)

  async function replan() {
    if (lock.current || !scope) return
    lock.current = true
    setBusy("replan")
    setError(null)
    setMessage(null)
    try {
      const result = await objectivesApi.replan(objectiveId, scope)
      setMessage(result.changed && typeof result.revision === "number" ? `Plan updated to revision ${result.revision}.` : "Plan checked. Nothing changed.")
      onChanged()
    } catch (err) {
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
    lock.current = true
    setBusy("execute")
    setError(null)
    setMessage(null)
    try {
      const result = await objectivesApi.execute(objectiveId, scope, attemptKey.current)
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
        Starting creates a Play run for each ready step. Writes to your systems still pause for approval, and nothing counts as progress until your systems confirm it.
      </p>
      <div className="flex flex-wrap gap-2">
        <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
          <AlertDialogTrigger asChild>
            <Button type="button" disabled={!scope || busy !== null || !hasReadyStep || execution !== null}>
              {busy === "execute" ? "Starting…" : unknownOutcome ? "Try starting again" : "Start ready steps"}
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Start the ready steps?</AlertDialogTitle>
              <AlertDialogDescription>
                {unknownOutcome
                  ? "The last attempt may already have started some steps. Trying again repeats that same attempt, so Core won't start a step twice."
                  : "Gravitre will start a Play run for each ready step. Any step that writes to your systems pauses for approval first. Blocked steps are skipped."}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction onClick={() => void execute()}>Start steps</AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
        <Button type="button" variant="outline" onClick={() => void replan()} disabled={!scope || busy !== null}>
          {busy === "replan" ? "Checking…" : "Re-check plan"}
        </Button>
      </div>
      {!hasReadyStep ? <p className={TYPE.meta}>No step is ready to run. Connect what the blocked steps need, then re-check the plan.</p> : null}

      <div aria-live="polite" className="space-y-2">
        {error ? (
          <p role="alert" className="text-sm font-medium text-danger-text">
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
          <h4 className="text-sm font-semibold">{executionHeadline(execution)}</h4>
          <ul className="divide-y divide-divide">
            {execution.steps.map((step, index) => {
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
            See the runs in <Link href="/runs" className="underline underline-offset-2">Runs</Link> and pending writes in <Link href="/approvals" className="underline underline-offset-2">Approvals</Link>. Starting again would be a new attempt, so reload this page first if you mean to.
          </p>
        </div>
      ) : null}
    </section>
  )
}
