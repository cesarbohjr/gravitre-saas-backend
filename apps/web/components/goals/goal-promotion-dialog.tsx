"use client"

import Link from "next/link"
import { useCallback, useEffect, useId, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { TYPE } from "@/lib/design-system"
import { objectivesApi, type ObjectivePeriod } from "@/lib/api"
import type { GoalRecord } from "@/lib/goals-list"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import {
  PROMOTION_PERIODS,
  previewMatches,
  promotionFailure,
  promotionRequest,
  readPreview,
  type PromotionInputs,
  type PromotionPreview,
} from "@/lib/goals/goal-promotion"

type Phase =
  | { kind: "previewing" }
  | { kind: "ready" }
  | { kind: "saving" }
  | { kind: "checking" }
  | { kind: "done" }
  | { kind: "stale"; message: string }
  | { kind: "error"; message: string }

type Props = {
  goal: GoalRecord
  scope: RequestWorkspaceScope | undefined
  open: boolean
  onOpenChange: (open: boolean) => void
  /** The goal changed in Core (promoted, or found stale): reload the list. */
  onChanged: () => void
}

/**
 * Make a legacy draft Goal measurable with Core's CR-1. Core previews first; only what was previewed
 * can be confirmed. Promotion keeps the goal's ID and history and starts nothing.
 */
export function GoalPromotionDialog({ goal, scope, open, onOpenChange, onChanged }: Props) {
  const [phase, setPhase] = useState<Phase>({ kind: "previewing" })
  const [preview, setPreview] = useState<PromotionPreview | null>(null)
  const [inputs, setInputs] = useState<PromotionInputs | null>(null)
  const lock = useRef(false)
  const ids = { metric: useId(), target: useId(), period: useId() }

  const runPreview = useCallback(
    async (body: Partial<PromotionInputs>, seed: boolean) => {
      if (!scope) return
      setPhase({ kind: "previewing" })
      try {
        const next = readPreview(
          await objectivesApi.resolve(
            goal.id,
            {
              ...(body.metricKey ? { metricKey: body.metricKey } : {}),
              ...(typeof body.target === "number" ? { target: body.target } : {}),
              ...(body.period ? { period: body.period } : {}),
            },
            scope,
          ),
        )
        setPreview(next)
        if (next.kind === "resolved") {
          setPhase({ kind: "done" })
          return
        }
        if (seed && next.kind === "ready") setInputs({ metricKey: next.metricKey, target: next.target, period: next.period })
        setPhase({ kind: "ready" })
      } catch (err) {
        const failure = promotionFailure(err)
        setPhase({ kind: "error", message: failure.kind === "unknown" ? "Core didn't answer. Try the preview again." : failure.message })
      }
    },
    [goal.id, scope],
  )

  useEffect(() => {
    if (!open) return
    setPreview(null)
    setInputs(null)
    void runPreview({}, true)
  }, [open, runPreview])

  async function promote() {
    if (lock.current || !scope || !inputs || !previewMatches(preview, inputs)) return
    const body = promotionRequest(goal.updatedAt, inputs)
    if (!body) {
      setPhase({ kind: "error", message: "This goal has no recorded change time, so Core can't check it wasn't changed. Reload goals and try again." })
      return
    }
    lock.current = true
    setPhase({ kind: "saving" })
    try {
      await objectivesApi.promote(goal.id, body, scope)
      setPhase({ kind: "done" })
      onChanged()
    } catch (err) {
      const failure = promotionFailure(err)
      if (failure.kind === "stale") {
        setPhase({ kind: "stale", message: failure.message })
      } else if (failure.kind === "refused") {
        setPhase({ kind: "error", message: failure.message })
      } else {
        // The request may have reached Core. Ask Core what is true now instead of assuming.
        setPhase({ kind: "checking" })
        try {
          const now = await objectivesApi.resolve(goal.id, {}, scope)
          if (now.status === "resolved") {
            setPhase({ kind: "done" })
            onChanged()
          } else {
            setPhase({ kind: "error", message: "It wasn't made measurable. Nothing changed, so it's safe to try again." })
          }
        } catch {
          setPhase({ kind: "error", message: "Gravitre couldn't confirm whether this goal was made measurable. Open the goal to check before trying again." })
        }
      }
    } finally {
      lock.current = false
    }
  }

  const ready = preview?.kind === "ready" ? preview : null
  const metricOptions = ready ? [{ metricKey: ready.metricKey, label: ready.metricLabel }, ...ready.alternatives.filter((a) => a.metricKey !== ready.metricKey)] : []
  const matches = inputs ? previewMatches(preview, inputs) : false
  const busy = phase.kind === "previewing" || phase.kind === "saving" || phase.kind === "checking"
  const finished = phase.kind === "done"

  return (
    <Dialog open={open} onOpenChange={(next) => (busy ? undefined : onOpenChange(next))}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Make this goal measurable</DialogTitle>
          <DialogDescription>
            Gravitre will count only results your systems confirm. The goal keeps its history and links, and nothing starts until you start the plan.
          </DialogDescription>
        </DialogHeader>

        <p className="text-sm font-medium">&ldquo;{goal.objective}&rdquo;</p>

        {finished ? (
          <div role="status" className="space-y-2">
            <p className="text-sm font-medium">This goal is now measured by Gravitre.</p>
            <p className={TYPE.bodyMuted}>Its plan is a draft. Open the goal to review it and start it when you&rsquo;re ready.</p>
          </div>
        ) : phase.kind === "stale" ? (
          <div className="space-y-3">
            <p role="alert" className="text-sm font-medium text-danger-text">
              {phase.message}
            </p>
          </div>
        ) : preview?.kind === "clarify" ? (
          <div className="space-y-2">
            <p className="text-sm">{preview.question}</p>
            <p className={TYPE.bodyMuted}>Edit the goal so it names one business result, then try again.</p>
          </div>
        ) : ready && inputs ? (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="space-y-1 sm:col-span-3" htmlFor={ids.metric}>
                <span className="block text-sm font-medium">Measure</span>
                <select
                  id={ids.metric}
                  className="min-h-11 w-full rounded-md border border-[color:var(--g-border)] bg-transparent px-3 text-sm"
                  value={inputs.metricKey}
                  disabled={busy}
                  onChange={(e) => setInputs({ ...inputs, metricKey: e.target.value })}
                >
                  {metricOptions.map((m) => (
                    <option key={m.metricKey} value={m.metricKey}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 sm:col-span-2" htmlFor={ids.target}>
                <span className="block text-sm font-medium">Target</span>
                <input
                  id={ids.target}
                  type="number"
                  inputMode="decimal"
                  className="min-h-11 w-full rounded-md border border-[color:var(--g-border)] bg-transparent px-3 text-sm"
                  value={inputs.target ?? ""}
                  disabled={busy}
                  aria-describedby={ready.relative ? `${ids.target}-hint` : undefined}
                  onChange={(e) => {
                    const n = e.target.value === "" ? null : Number(e.target.value)
                    setInputs({ ...inputs, target: n !== null && Number.isFinite(n) ? n : null })
                  }}
                />
                {ready.relative ? (
                  <span id={`${ids.target}-hint`} className={`block ${TYPE.meta}`}>
                    The goal states a change, not a number. Enter the number to reach.
                  </span>
                ) : null}
              </label>
              <label className="space-y-1" htmlFor={ids.period}>
                <span className="block text-sm font-medium">Window</span>
                <select
                  id={ids.period}
                  className="min-h-11 w-full rounded-md border border-[color:var(--g-border)] bg-transparent px-3 text-sm"
                  value={inputs.period}
                  disabled={busy}
                  onChange={(e) => setInputs({ ...inputs, period: e.target.value as ObjectivePeriod })}
                >
                  {PROMOTION_PERIODS.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {matches ? (
              <div className="space-y-1">
                <p className="text-sm font-medium">The plan Gravitre would draft</p>
                {ready.steps.length ? (
                  <ul className="list-disc pl-5 text-sm">
                    {ready.steps.map((s, i) => (
                      <li key={`${i}-${s}`}>{s}</li>
                    ))}
                  </ul>
                ) : (
                  <p className={TYPE.bodyMuted}>No step yet: Gravitre found no Play for this measure with your current connections.</p>
                )}
              </div>
            ) : (
              <p className={TYPE.bodyMuted}>Preview these choices before confirming, so you see the plan you&rsquo;re agreeing to.</p>
            )}
          </div>
        ) : null}

        <div aria-live="polite">
          {phase.kind === "previewing" ? <p className={TYPE.bodyMuted}>Asking Core for a preview…</p> : null}
          {phase.kind === "checking" ? <p className={TYPE.bodyMuted}>Checking with Core whether the change went through…</p> : null}
          {phase.kind === "error" ? (
            <p role="alert" className="text-sm font-medium text-danger-text">
              {phase.message}
            </p>
          ) : null}
        </div>

        <DialogFooter className="gap-2">
          {finished ? (
            <Button asChild>
              <Link href={`/goals/${encodeURIComponent(goal.id)}`}>Open the goal</Link>
            </Button>
          ) : phase.kind === "stale" ? (
            <Button
              type="button"
              onClick={() => {
                onChanged()
                onOpenChange(false)
              }}
            >
              Reload goals
            </Button>
          ) : ready && inputs ? (
            matches ? (
              <Button type="button" disabled={busy || !scope} onClick={() => void promote()}>
                {phase.kind === "saving" ? "Saving…" : "Make it measurable"}
              </Button>
            ) : (
              <Button type="button" disabled={busy || !scope || inputs.target === null} onClick={() => void runPreview(inputs, false)}>
                Preview
              </Button>
            )
          ) : phase.kind === "error" && !preview ? (
            <Button type="button" variant="outline" disabled={busy} onClick={() => void runPreview({}, true)}>
              Try again
            </Button>
          ) : null}
          <Button type="button" variant="outline" disabled={busy} onClick={() => onOpenChange(false)}>
            {finished ? "Close" : "Cancel"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
