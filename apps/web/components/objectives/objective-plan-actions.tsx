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
import { getSelectedOrgFromStorage } from "@/lib/org-context"
import { ApiRequestError, objectivesApi, type ObjectiveExecution } from "@/lib/api"
import { executionStepView, workspaceChanged } from "@/lib/objectives/objective-brief"

/** A random id for one start attempt. */
function newAttemptKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
}

/** Core never answered, or failed before it could say: the runs may or may not have started. */
function outcomeUnknown(err: unknown): boolean {
  if (!(err instanceof ApiRequestError)) return true
  return err.status >= 500 || err.status === 408
}

const TONE = {
  ok: "text-foreground",
  wait: "text-foreground",
  stop: "text-danger-text",
} as const

type Props = {
  objectiveId: string
  /** The workspace the objective was loaded in. Actions are refused if another is selected now. */
  orgId: string | null
  /** True when Core lists at least one step that is not blocked. */
  hasReadyStep: boolean
  onChanged: () => void
}

/**
 * Stage 6–7 actions on a saved objective. Both call Core; neither result is
 * assumed. Starting steps creates Play runs whose writes still pause for approval.
 */
export function ObjectivePlanActions({ objectiveId, orgId, hasReadyStep, onChanged }: Props) {
  const [busy, setBusy] = useState<"replan" | "execute" | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [execution, setExecution] = useState<ObjectiveExecution | null>(null)
  const [confirmOpen, setConfirmOpen] = useState(false)
  // True after a start attempt whose outcome Core never confirmed (network loss, timeout, 5xx).
  const [unknownOutcome, setUnknownOutcome] = useState(false)
  const lock = useRef(false)
  // One key per start attempt. It is reused only to retry an attempt with an unknown outcome,
  // so Core can answer with the first result instead of starting the runs again (CR-7).
  const attemptKey = useRef<string | null>(null)

  function refuseIfWorkspaceChanged(): boolean {
    const current = getSelectedOrgFromStorage()
    if (!workspaceChanged(orgId, current?.id ?? null)) return false
    setError(`The workspace changed to ${current?.name ?? "another workspace"}. Nothing was done. Reload this page to act in the current workspace.`)
    return true
  }

  async function run<T>(kind: "replan" | "execute", call: () => Promise<T>): Promise<T | null> {
    if (lock.current || refuseIfWorkspaceChanged()) return null
    lock.current = true
    setBusy(kind)
    setError(null)
    setMessage(null)
    try {
      return await call()
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Request failed. Nothing was changed by this page.")
      return null
    } finally {
      lock.current = false
      setBusy(null)
    }
  }

  async function replan() {
    const result = await run("replan", () => objectivesApi.replan(objectiveId, orgId))
    if (!result) return
    setMessage(result.changed ? `Plan updated to revision ${result.revision}.` : "Plan checked. Nothing changed.")
    onChanged()
  }

  async function execute() {
    setConfirmOpen(false)
    if (lock.current || refuseIfWorkspaceChanged()) return
    attemptKey.current ??= newAttemptKey()
    lock.current = true
    setBusy("execute")
    setError(null)
    setMessage(null)
    try {
      const result = await objectivesApi.execute(objectiveId, orgId, attemptKey.current)
      attemptKey.current = null
      setUnknownOutcome(false)
      setExecution(result)
    } catch (err) {
      if (outcomeUnknown(err)) {
        // Keep the key: a retry is the same attempt, not a new one.
        setUnknownOutcome(true)
        setError(
          "Gravitre couldn't confirm whether the steps started. Some may already be running: check your runs before starting again.",
        )
      } else {
        // Core answered and refused: nothing started, so a later attempt is a new one.
        attemptKey.current = null
        setUnknownOutcome(false)
        setError(err instanceof Error && err.message ? err.message : "The steps were not started.")
      }
    } finally {
      lock.current = false
      setBusy(null)
      onChanged()
    }
  }

  const started = execution?.steps.filter((s) => s.state === "started").length ?? 0

  return (
    <section aria-labelledby="objective-actions" className="space-y-3 rounded-md border border-[color:var(--g-border)] p-4">
      <h2 id="objective-actions" className="text-base font-semibold">
        Act on this plan
      </h2>
      <p className={TYPE.bodyMuted}>
        Starting creates a Play run for each ready step. Writes to your systems still pause in the Decision queue, and nothing counts as progress until your systems confirm it.
      </p>
      <div className="flex flex-wrap gap-2">
        {/* The dialog owns its trigger so focus returns to this button when it closes. */}
        <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
          <AlertDialogTrigger asChild>
            <Button type="button" disabled={busy !== null || !hasReadyStep || execution !== null}>
              {busy === "execute" ? "Starting…" : unknownOutcome ? "Try starting again" : "Start ready steps"}
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Start the ready steps?</AlertDialogTitle>
              <AlertDialogDescription>
                {unknownOutcome
                  ? "The last attempt may already have started some steps. Check your runs first, so the same steps don't start twice."
                  : "Gravitre will start a Play run for each ready step in this plan. Any step that writes to your systems pauses for approval first. Blocked steps are skipped."}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction onClick={() => void execute()}>Start steps</AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
        <Button type="button" variant="outline" onClick={() => void replan()} disabled={busy !== null}>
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
          <h3 className="text-sm font-semibold">
            {execution.replayed === true
              ? "Your earlier attempt already started these steps"
              : started === 0
                ? "No step started"
                : `${started} ${started === 1 ? "run" : "runs"} started`}
          </h3>
          {execution.replayed === true ? (
            <p className={TYPE.meta}>Nothing new was started. These are the runs from the first attempt.</p>
          ) : null}
          <ul className="divide-y divide-divide">
            {execution.steps.map((step) => {
              const view = executionStepView(step)
              return (
                <li key={step.playKey} className="py-2">
                  <p className="text-sm font-medium">
                    <Link href={`/plays/${encodeURIComponent(step.playKey)}`} className="hover:underline">
                      {step.name}
                    </Link>
                  </p>
                  <p className={`text-sm ${TONE[view.tone]}`}>{view.label}</p>
                  {view.detail ? <p className={TYPE.meta}>{view.detail}</p> : null}
                </li>
              )
            })}
          </ul>
          <p className={TYPE.meta}>
            Review pending writes in the <Link href="/approvals" className="underline underline-offset-2">Decision queue</Link>. Starting again would create new runs, so reload this page first if you mean to.
          </p>
        </div>
      ) : null}

    </section>
  )
}
