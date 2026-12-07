"use client"

import { useEffect, useId, useRef, useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { Target } from "lucide-react"
import { AppShell } from "@/components/gravitre/app-shell"
import { GravitrePageHeader } from "@/components/gravitre/nodus-product"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Textarea } from "@/components/ui/textarea"
import { TYPE } from "@/lib/design-system"
import { getSelectedOrgFromStorage } from "@/lib/org-context"
import { objectivesApi, type ObjectiveBrief, type ObjectiveRequest } from "@/lib/api"
import { ObjectiveClarify } from "@/components/objectives/objective-clarify"
import { ObjectiveEvidence, ObjectiveRunPreview, ObjectiveSolution } from "@/components/objectives/objective-solution"
import {
  approvalSummary,
  objectiveFacts,
  rankSteps,
  STEP_READINESS,
  verdictPresentation,
  workspaceChanged,
  objectivePrefill,
} from "@/lib/objectives/objective-brief"

type Period = NonNullable<ObjectiveRequest["period"]>

const TONE_CLASS = {
  ok: "border-[color:var(--g-border)] bg-[color:var(--g-surface-1)]",
  warn: "border-warning/30 bg-warning/10",
  stop: "border-destructive/30 bg-destructive/10",
} as const

function sameRequest(a: ObjectiveRequest, b: ObjectiveRequest): boolean {
  return a.statement === b.statement && a.target === b.target && a.period === b.period && a.metricKey === b.metricKey
}

function errorMessage(err: unknown): string {
  return err instanceof Error && err.message ? err.message : "Something went wrong. Try again."
}

/**
 * Stage 1–5 of the objective journey: state an objective, see what is known and
 * missing, review ranked steps, then save it. Saving runs nothing.
 */
export default function NewObjectivePage() {
  const router = useRouter()
  const formId = useId()
  const [statement, setStatement] = useState("")
  const [target, setTarget] = useState("")
  const [period, setPeriod] = useState<Period>("month")
  const [metricKey, setMetricKey] = useState<string | undefined>(undefined)
  const [brief, setBrief] = useState<ObjectiveBrief | null>(null)
  const [previewed, setPreviewed] = useState<ObjectiveRequest | null>(null)
  const [pinnedOrg, setPinnedOrg] = useState<{ id: string; name: string } | null>(null)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState<"preview" | "save" | null>(null)
  const [error, setError] = useState<string | null>(null)
  // A handoff from the goal wizard fills the form; the person still checks and saves here.
  useEffect(() => {
    const prefill = objectivePrefill(window.location.search)
    if (prefill.statement) setStatement((cur) => cur || prefill.statement)
    if (prefill.target) setTarget((cur) => cur || prefill.target)
    if (prefill.period) setPeriod(prefill.period)
  }, [])
  // Only the latest preview may render; an earlier one that resolves late is dropped.
  const requestSeq = useRef(0)
  const saving = useRef(false)

  function request(overrides: Partial<ObjectiveRequest> = {}): ObjectiveRequest {
    const value = Number(target)
    return {
      statement: statement.trim(),
      period,
      ...(metricKey ? { metricKey } : {}),
      ...(target.trim() && Number.isFinite(value) ? { target: value } : {}),
      ...overrides,
    }
  }

  async function preview(overrides: Partial<ObjectiveRequest> = {}) {
    if (!statement.trim()) {
      setError("Describe the result you want first.")
      return
    }
    const seq = ++requestSeq.current
    const org = getSelectedOrgFromStorage()
    const body = request(overrides)
    setBusy("preview")
    setError(null)
    setConfirmed(false)
    try {
      const next = await objectivesApi.preview(body, org?.id ?? null)
      if (seq !== requestSeq.current) return
      setBrief(next)
      setPreviewed(body)
      setPinnedOrg(org)
    } catch (err) {
      if (seq !== requestSeq.current) return
      setBrief(null)
      setError(errorMessage(err))
    } finally {
      if (seq === requestSeq.current) setBusy(null)
    }
  }

  function chooseMetric(key: string) {
    setMetricKey(key)
    void preview({ metricKey: key })
  }

  async function save() {
    if (!brief || !previewed || saving.current) return
    const current = getSelectedOrgFromStorage()
    if (workspaceChanged(pinnedOrg?.id ?? null, current?.id ?? null)) {
      setBrief(null)
      setError(
        `The workspace changed to ${current?.name ?? "another workspace"} since this plan was made. Nothing was saved. Preview again to plan in this workspace.`,
      )
      return
    }
    saving.current = true
    setBusy("save")
    setError(null)
    try {
      const created = await objectivesApi.create(
        { ...previewed, metricKey: brief.contract.metricKey, definitionConfirmed: confirmed },
        pinnedOrg?.id ?? null,
      )
      router.push(`/objectives/${encodeURIComponent(created.objectiveId)}`)
    } catch (err) {
      setError(errorMessage(err))
      saving.current = false
      setBusy(null)
    }
  }

  const facts = brief ? objectiveFacts(brief) : null
  // The saved objective must be the one that was planned, not later edits to the form.
  const edited = previewed !== null && sameRequest(request({ metricKey: previewed.metricKey }), previewed) === false
  const verdict = brief?.feasibility ? verdictPresentation(brief.feasibility.verdict) : null
  const steps = brief?.plan ? rankSteps(brief.plan.steps) : []
  const alternatives = brief?.contract.alternatives ?? brief?.contract.candidates ?? []
  const unavailable = brief?.context?.unavailableProviders ?? []

  return (
    <AppShell title="New objective">
      <div className="mx-auto max-w-5xl space-y-5 pb-8" data-composition="understand">
        <GravitrePageHeader
          eyebrow="Objective"
          title="What result do you want to change?"
          description="Describe it in your own words. Gravitre shows what it knows, what is missing and what it could do. Nothing is saved or run until you choose."
          icon={<Target className="h-5 w-5" />}
        />
        <div className="space-y-6 px-[var(--np-page-pad-sm)] sm:px-[var(--np-page-pad)]">
          <form
            id={formId}
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault()
              setMetricKey(undefined)
              void preview({ metricKey: undefined })
            }}
          >
            <div className="space-y-1.5">
              <label htmlFor={`${formId}-statement`} className="block text-sm font-medium">
                Objective
              </label>
              <Textarea
                id={`${formId}-statement`}
                value={statement}
                onChange={(event) => setStatement(event.target.value)}
                placeholder="For example: book 20 more qualified meetings this month"
                rows={3}
                maxLength={500}
                aria-describedby={`${formId}-statement-hint`}
              />
              <p id={`${formId}-statement-hint`} className={TYPE.meta}>
                A number and a time frame help, but you can leave them out.
              </p>
            </div>
            <div className="flex flex-wrap items-end gap-4">
              <div className="space-y-1.5">
                <label htmlFor={`${formId}-target`} className="block text-sm font-medium">
                  Target <span className="font-normal text-muted-foreground">(optional)</span>
                </label>
                <input
                  id={`${formId}-target`}
                  inputMode="decimal"
                  value={target}
                  onChange={(event) => setTarget(event.target.value.replace(/[^\d.]/g, ""))}
                  className="h-10 w-36 rounded-md border border-input bg-background px-3 text-sm"
                />
              </div>
              <div className="space-y-1.5">
                <label htmlFor={`${formId}-period`} className="block text-sm font-medium">
                  Measured over
                </label>
                <select
                  id={`${formId}-period`}
                  value={period}
                  onChange={(event) => setPeriod(event.target.value as Period)}
                  className="h-10 rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="week">The last 7 days</option>
                  <option value="month">The last 30 days</option>
                  <option value="quarter">The last 90 days</option>
                  <option value="year">The last 365 days</option>
                </select>
              </div>
              <Button type="submit" disabled={busy !== null} className="min-h-10">
                {busy === "preview" ? "Checking…" : brief ? "Check again" : "See what Gravitre can do"}
              </Button>
            </div>
          </form>

          <div aria-live="polite" className="space-y-2">
            {error ? (
              <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-danger-text">
                {error}
              </p>
            ) : null}
            {busy === "preview" ? <p className={TYPE.meta}>Checking your connections and Plays…</p> : null}
          </div>

          {brief ? (
            <div className="space-y-6" data-testid="objective-brief">
              {brief.contract.status === "needs_metric" ? (
                <ObjectiveClarify question={brief.contract.question} orgId={pinnedOrg?.id ?? null} disabled={busy !== null} onChoose={chooseMetric} />
              ) : null}

              {facts ? (
                <section aria-labelledby="objective-known" className="space-y-3">
                  <h2 id="objective-known" className="text-base font-semibold">
                    What Gravitre knows
                  </h2>
                  <p className={TYPE.bodyMuted}>
                    Read as <strong className="font-semibold text-foreground">{facts.metric}</strong>, measured over the {facts.window}.
                  </p>
                  {alternatives.length > 0 ? (
                    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Other ways to read this objective">
                      <span className={TYPE.meta}>Not what you meant? Read it as:</span>
                      {alternatives.slice(0, 4).map((alt) => (
                        <Button key={alt.metricKey} type="button" size="sm" variant="outline" disabled={busy !== null} onClick={() => chooseMetric(alt.metricKey)}>
                          {alt.label}
                        </Button>
                      ))}
                    </div>
                  ) : null}
                  <dl className="grid gap-4 border-y border-divide py-4 sm:grid-cols-3">
                    <div>
                      <dt className={TYPE.meta}>Starting point, verified</dt>
                      <dd className="text-2xl font-semibold tabular-nums">{facts.baseline}</dd>
                      <dd className={TYPE.meta}>{facts.baselineNote}</dd>
                    </div>
                    <div>
                      <dt className={TYPE.meta}>Target</dt>
                      <dd className="text-2xl font-semibold tabular-nums">{facts.target}</dd>
                      <dd className={TYPE.meta}>A target, not a promise.</dd>
                    </div>
                    <div>
                      <dt className={TYPE.meta}>Gap</dt>
                      <dd className="text-2xl font-semibold tabular-nums">{facts.gap}</dd>
                      <dd className={TYPE.meta}>{facts.gap === "Unknown" ? "Unknown until both numbers are known." : "Target minus the verified starting point."}</dd>
                    </div>
                  </dl>
                  {brief.contract.definition ? (
                    <p className={TYPE.bodyMuted}>
                      <span className="font-medium text-foreground">How a result counts: </span>
                      {brief.contract.definition}
                      {brief.contract.definitionSource === "org" ? " (your workspace’s definition)" : " (Gravitre’s default definition)"}
                    </p>
                  ) : null}
                </section>
              ) : null}

              {facts ? <ObjectiveEvidence brief={brief} /> : null}

              {brief.feasibility && verdict ? (
                <section aria-labelledby="objective-feasibility" className={`space-y-3 rounded-md border p-4 ${TONE_CLASS[verdict.tone]}`}>
                  <h2 id="objective-feasibility" className="text-base font-semibold">
                    {verdict.label}
                  </h2>
                  <p className={TYPE.body}>{brief.summary}</p>
                  {brief.feasibility.constraints.length > 0 ? (
                    <div>
                      <h3 className="text-sm font-semibold">What is missing or uncertain</h3>
                      <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">
                        {brief.feasibility.constraints.map((c, i) => (
                          <li key={`${c.kind}-${c.play ?? ""}-${i}`}>{c.message}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  {unavailable.length > 0 ? (
                    <p className={TYPE.meta}>
                      Unavailable right now: {unavailable.map((u) => `${u.vendor} (${u.state.replace(/_/g, " ")})`).join(", ")}.
                    </p>
                  ) : null}
                  <p className={TYPE.meta}>{brief.feasibility.explanation}</p>
                </section>
              ) : null}

              {brief.plan ? (
                <section aria-labelledby="objective-steps" className="space-y-3">
                  <h2 id="objective-steps" className="text-base font-semibold">
                    Recommended steps
                  </h2>
                  <p className={TYPE.bodyMuted}>Proposed, not started. Steps that move the main number come first.</p>
                  {steps.length === 0 ? (
                    <p className={TYPE.bodyMuted}>No Play can move this number with your current connections.</p>
                  ) : (
                    <ol className="space-y-2">
                      {steps.map((step, index) => (
                        <li key={step.playKey} className="rounded-md border border-[color:var(--g-border)] p-3">
                          <p className="text-sm font-medium">
                            {index + 1}. {step.name}
                          </p>
                          {step.why ? <p className={TYPE.bodyMuted}>{step.why}</p> : null}
                          <p className={TYPE.meta}>
                            {STEP_READINESS[step.status] ?? step.status} · {step.movesPrimary ? "Moves the main number" : "Supporting"} · {approvalSummary(step)}
                          </p>
                        </li>
                      ))}
                    </ol>
                  )}
                  {brief.plan.unlocks.length > 0 ? (
                    <p className={TYPE.meta}>
                      Blocked steps need a connection first. <Link href="/connectors" className="underline underline-offset-2">Manage connections</Link>
                    </p>
                  ) : null}
                </section>
              ) : null}

              <ObjectiveSolution brief={brief} />
              <ObjectiveRunPreview brief={brief} />

              {brief.plan ? (
                <section aria-labelledby="objective-save" className="space-y-3 border-t border-divide pt-5">
                  <h2 id="objective-save" className="text-base font-semibold">
                    Save this objective
                  </h2>
                  {brief.contract.definition ? (
                    <label className="flex items-start gap-2 text-sm">
                      <Checkbox checked={confirmed} onCheckedChange={(value) => setConfirmed(value === true)} className="mt-0.5" />
                      <span>This is how a result should count. Without this, the objective is saved as a draft.</span>
                    </label>
                  ) : null}
                  <p className={TYPE.meta}>
                    Saving runs nothing. You start ready steps from the objective, and writes to your systems still wait for approval.
                    {pinnedOrg ? ` Saved in ${pinnedOrg.name}.` : ""}
                  </p>
                  {edited ? (
                    <p role="status" className="text-sm font-medium">
                      You changed the objective after this plan was made. Check again before saving.
                    </p>
                  ) : null}
                  <Button type="button" onClick={() => void save()} disabled={busy !== null || edited}>
                    {busy === "save" ? "Saving…" : confirmed ? "Save objective" : "Save as draft"}
                  </Button>
                </section>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </AppShell>
  )
}
