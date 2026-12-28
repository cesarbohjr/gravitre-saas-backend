"use client"

import { useRouter } from "next/navigation"
import { useEffect, useId, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { objectivesApi } from "@/lib/api"
import { TYPE } from "@/lib/design-system"
import { readGoalOptions, type GoalOptions } from "@/lib/goals/goal-options"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { classifyWriteFailure } from "@/lib/write-outcome"

type Props = {
  scope: RequestWorkspaceScope | undefined
  open: boolean
  onOpenChange: (open: boolean) => void
  /** The goal list may have changed. */
  onChanged: () => void
}

/**
 * State a goal, review how Core would measure it and the options it found, then save it. The review
 * is a read-only Core preview of exactly the words that will be saved. Saving starts nothing.
 */
export function MeasuredGoalDialog({ scope, open, onOpenChange, onChanged }: Props) {
  const router = useRouter()
  const [statement, setStatement] = useState("")
  const [reviewed, setReviewed] = useState<{ statement: string; options: GoalOptions } | null>(null)
  const [busy, setBusy] = useState<"review" | "save" | null>(null)
  const [error, setError] = useState<string | null>(null)
  /** A save whose answer was lost may have worked, so this dialog won't send it a second time. */
  const [unconfirmed, setUnconfirmed] = useState(false)
  const lock = useRef(false)
  const field = useId()

  useEffect(() => {
    if (!open) return
    setStatement("")
    setReviewed(null)
    setError(null)
    setUnconfirmed(false)
  }, [open])

  const words = statement.trim()
  const current = reviewed?.statement === words ? reviewed.options : null
  const ready = current?.kind === "ready" ? current : null

  async function review() {
    if (lock.current || !scope || !words) return
    lock.current = true
    setBusy("review")
    setError(null)
    try {
      setReviewed({ statement: words, options: readGoalOptions(await objectivesApi.preview(words, scope)) })
    } catch (err) {
      const failure = classifyWriteFailure(err)
      setError(failure.kind === "refused" && failure.detail ? failure.detail : "Gravitre couldn't work out the options. Nothing was saved. Try again.")
    } finally {
      lock.current = false
      setBusy(null)
    }
  }

  async function save() {
    if (lock.current || !scope || !ready || unconfirmed) return
    lock.current = true
    setBusy("save")
    setError(null)
    try {
      const saved = await objectivesApi.create(words, scope)
      onChanged()
      onOpenChange(false)
      router.push(`/goals/${encodeURIComponent(saved.objectiveId)}?saved=1`)
    } catch (err) {
      const failure = classifyWriteFailure(err)
      if (failure.kind === "refused" || failure.kind === "not_sent") {
        setError(`The goal wasn't saved.${failure.detail ? ` ${failure.detail}` : ""}`)
      } else {
        setUnconfirmed(true)
        setError("Gravitre couldn't confirm whether the goal was saved. Close this and check your goals before adding it again.")
        onChanged()
      }
    } finally {
      lock.current = false
      setBusy(null)
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => (busy ? undefined : onOpenChange(next))}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Set a measured goal</DialogTitle>
          <DialogDescription>
            Say the business result you want. You&rsquo;ll review how it counts and the options before anything is saved.
          </DialogDescription>
        </DialogHeader>

        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault()
            void review()
          }}
        >
          <label htmlFor={field} className="block text-sm font-medium">
            Your goal
          </label>
          <textarea
            id={field}
            rows={2}
            maxLength={500}
            className="w-full rounded-md border border-[color:var(--g-border)] bg-transparent px-3 py-2 text-sm"
            placeholder="Reduce SLA breaches by 20% this quarter"
            value={statement}
            disabled={busy !== null || unconfirmed}
            onChange={(event) => setStatement(event.target.value)}
          />
          {!current ? (
            <Button type="submit" disabled={!scope || !words || busy !== null}>
              {busy === "review" ? "Finding options…" : "Review options"}
            </Button>
          ) : null}
        </form>

        {current?.kind === "clarify" ? <p role="status" className="text-sm">{current.question}</p> : null}

        {ready ? (
          <div className="space-y-4" data-testid="goal-options">
            <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[8rem_1fr]">
              <dt className="font-medium">Counts as</dt>
              <dd>{ready.counts}</dd>
              <dt className="font-medium">Target</dt>
              <dd>
                {ready.target ?? "No single number stated"}
                {ready.relative ? <span className="block">If you meant reaching {ready.relative}, change your goal to say “to {ready.relative}” and review again.</span> : null}
              </dd>
              <dt className="font-medium">Today</dt>
              <dd>{ready.baseline}</dd>
            </dl>
            <section aria-labelledby={`${field}-options`} className="space-y-2">
              <h3 id={`${field}-options`} className="text-base font-semibold">
                {ready.options.length ? `Options in this plan (${ready.options.length})` : "No option is available yet"}
              </h3>
              {ready.options.length ? <p className="text-sm">Each option is a Play: a ready-made job Gravitre can run for you. After saving, you decide what to start.</p> : null}
              <ul className="divide-y divide-divide">
                {ready.options.map((option) => (
                  <li key={option.playKey} className="space-y-1 py-3">
                    <p className="text-sm font-medium">{option.name}</p>
                    {option.why ? <p className="text-sm">{option.why}</p> : null}
                    <p className={TYPE.meta}>
                      {[
                        option.movesMain ? "Works on this goal directly" : "Supports this goal",
                        option.systems.length ? `Uses ${option.systems.join(", ")}` : null,
                        option.needsApproval ? "Asks for approval before it changes anything" : null,
                        option.ready ? null : "Not ready to run",
                      ].filter(Boolean).join(" · ")}
                    </p>
                    <p className={TYPE.meta}>Evidence: {option.history}</p>
                  </li>
                ))}
              </ul>
              {ready.unavailable.length ? (
                <details>
                  <summary className="cursor-pointer text-sm">What more connections would add ({ready.unavailable.length})</summary>
                  <ul className={`list-disc pl-5 ${TYPE.meta}`}>
                    {ready.unavailable.map((message) => <li key={message}>{message}</li>)}
                  </ul>
                </details>
              ) : null}
            </section>
            <p className={TYPE.bodyMuted}>
              Saving starts nothing. The target is an aim, not a promise, and only results your systems confirm will count.
            </p>
          </div>
        ) : null}

        {error ? <p role="alert" className="text-sm font-medium text-danger-text">{error}</p> : null}

        <DialogFooter className="gap-2">
          <Button type="button" variant="outline" disabled={busy !== null} onClick={() => onOpenChange(false)}>
            {unconfirmed ? "Close" : "Cancel"}
          </Button>
          {ready && !unconfirmed ? (
            <Button type="button" disabled={!scope || busy !== null} onClick={() => void save()}>
              {busy === "save" ? "Saving…" : "Save this goal"}
            </Button>
          ) : null}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
