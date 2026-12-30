"use client"

/**
 * Enterprise > Command center (design p18): health ring, weighted dimensions
 * and recommendations from GET /api/enterprise/integration-health and
 * /integration-suggestions, plus the existing score history, active risks and
 * workflow failure predictions. Nothing here is sample data.
 */
import { useCallback, useEffect, useRef, useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import useSWR from "swr"
import { toast } from "@/components/agents/overlays/toast"
import { Activity, AlertTriangle, Camera, Gauge, Lightbulb, RefreshCw, ShieldAlert, Sparkles, TrendingUp } from "lucide-react"
import { ApiRequestError, enterpriseApi, workflowsApi } from "@/lib/api"
import { revalidateOrgRole } from "@/lib/use-org-admin"
import type { IntegrationHealthGrade, IntegrationSuggestionApplyResponse } from "@/types/api"
import {
  DIMENSION_LABELS,
  healthBand,
  recommendationLevel,
  scoreTone,
} from "@/lib/settings-api/enterprise"
import { ApplySuggestionResultSheet } from "@/components/enterprise/apply-suggestion-result-sheet"
import {
  FailureAlertRow,
  FAILURE_SEVERITY_META,
  groupFailureAlertsBySeverity,
} from "@/components/workflows/failure-prediction-alerts"
import { SetError, SetPill, SetSkeleton, formatMoment } from "./settings-kit"

const LOOKBACK_DAYS = 30
const RING_C = 440

/** The backend's short summaries, in plain words. The numbers are untouched. */
function plainSummary(text: string): string {
  return text
    .replace(/^p95 approval latency ([\d.]+) minutes$/, "95% of approvals take $1 minutes or less")
    .replace("No agent jobs in window", "No agent work in this period")
    .replace(/connectors active$/, "apps working")
}

type Scored = { score: number; grade: IntegrationHealthGrade }

function HealthRing({ health }: { health: Scored }) {
  const band = healthBand(health.grade)
  const score = Math.max(0, Math.min(100, Math.round(health.score)))
  return (
    <svg width="170" height="170" role="img" aria-label={`Integration health score ${score} of 100, ${band.label}`}>
      <circle cx="85" cy="85" r="70" fill="none" className="ent-ring-track" strokeWidth="12" />
      <circle
        cx="85"
        cy="85"
        r="70"
        fill="none"
        className={`gs-ring ent-ring-${band.tone}`}
        strokeWidth="12"
        strokeLinecap="round"
        strokeDasharray={`${Math.round((score / 100) * RING_C)} ${RING_C}`}
        transform="rotate(-90 85 85)"
      />
      <text x="85" y="88" textAnchor="middle" className="ent-ring-num">
        {score}
      </text>
      <text x="85" y="112" textAnchor="middle" className={`ent-ring-band ${band.tone}`}>
        {band.label}
      </text>
    </svg>
  )
}

/** Core refused because the caller is not an admin here (any more): say so and re-read the role. */
function reportAdminRefusal(error: unknown, fallback: string): boolean {
  if (error instanceof ApiRequestError && error.status === 403) {
    toast.error("Only workspace admins can do this. Your access may have changed.")
    void revalidateOrgRole()
    return true
  }
  toast.error(fallback)
  return false
}

export function EnterpriseCommandCenter({ canMaintain = false }: {
  /**
   * Server-confirmed admin in the selected workspace (`useOrgAdmin().isWorkspaceAdmin`). Core
   * requires it for scan, dismiss and health snapshots; reading stays open to everyone here.
   */
  canMaintain?: boolean
}) {
  const router = useRouter()
  const [busy, setBusy] = useState<string | null>(null)
  const [applyingId, setApplyingId] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [applyResult, setApplyResult] = useState<IntegrationSuggestionApplyResponse | null>(null)
  const [applyOpen, setApplyOpen] = useState(false)
  const [dismissingFailure, setDismissingFailure] = useState<string | null>(null)
  // After Core refuses (403) and the re-read role removes the control that had focus, keep
  // keyboard and screen-reader users where they were instead of dropping focus to the page.
  const refreshRef = useRef<HTMLButtonElement>(null)
  const recommendationsHeadingRef = useRef<HTMLHeadingElement>(null)
  const [refusedFrom, setRefusedFrom] = useState<"snapshot" | "recommendations" | null>(null)
  useEffect(() => {
    if (!refusedFrom || canMaintain) return
    const target = refusedFrom === "snapshot" ? refreshRef.current : recommendationsHeadingRef.current
    const active = document.activeElement
    if (target && (!active || active === document.body || !active.isConnected)) target.focus()
    setRefusedFrom(null)
  }, [refusedFrom, canMaintain])

  const health = useSWR("enterprise-integration-health", () => enterpriseApi.getIntegrationHealth(LOOKBACK_DAYS), {
    revalidateOnFocus: false,
  })
  const history = useSWR("enterprise-integration-health-history", () => enterpriseApi.getIntegrationHealthHistory(30), {
    revalidateOnFocus: false,
  })
  const suggestions = useSWR(
    "enterprise-integration-suggestions",
    () => enterpriseApi.getIntegrationSuggestions({ status: "open" }),
    { revalidateOnFocus: false },
  )
  const failures = useSWR("workflow-failure-predictions", () => workflowsApi.listFailurePredictions({ status: "open" }), {
    revalidateOnFocus: false,
  })

  const refreshAll = useCallback(async () => {
    setBusy("refresh")
    try {
      await Promise.all([health.mutate(), history.mutate(), suggestions.mutate(), failures.mutate()])
    } finally {
      setBusy(null)
    }
  }, [health, history, suggestions, failures])

  const recordSnapshot = async () => {
    setBusy("snapshot")
    try {
      const recorded = await enterpriseApi.recordIntegrationHealthSnapshot(LOOKBACK_DAYS)
      await Promise.all([health.mutate(), history.mutate()])
      if (recorded.snapshot) toast.success("Health snapshot recorded")
      else toast.message("Nothing to record yet", { description: "There’s nothing to measure in this workspace." })
    } catch (error) {
      if (reportAdminRefusal(error, "Could not record a snapshot")) setRefusedFrom("snapshot")
    } finally {
      setBusy(null)
    }
  }

  const scanSuggestions = async () => {
    setBusy("scan")
    try {
      await enterpriseApi.scanIntegrationSuggestions(LOOKBACK_DAYS)
      await suggestions.mutate()
      toast.success("Recommendations updated from audit data")
    } catch (error) {
      if (reportAdminRefusal(error, "Could not scan audit data")) setRefusedFrom("recommendations")
    } finally {
      setBusy(null)
    }
  }

  const scanFailures = async () => {
    setBusy("failure-scan")
    try {
      const result = await workflowsApi.scanAllFailurePredictions()
      await failures.mutate()
      const skipped = result.errors.length > 0 ? `, ${result.errors.length} skipped` : ""
      toast.success(`Scanned ${result.scannedCount} workflows: ${result.alertCount} alerts${skipped}`)
    } catch {
      toast.error("Could not scan workflows")
    } finally {
      setBusy(null)
    }
  }

  const dismissSuggestion = async (id: string) => {
    setBusy(id)
    try {
      await enterpriseApi.dismissIntegrationSuggestion(id)
      await suggestions.mutate()
    } catch (error) {
      if (reportAdminRefusal(error, "Could not dismiss the recommendation")) setRefusedFrom("recommendations")
    } finally {
      setBusy(null)
    }
  }

  const applySuggestion = async (id: string) => {
    setApplyingId(id)
    try {
      const result = await enterpriseApi.applyIntegrationSuggestion(id)
      await suggestions.mutate()
      setApplyResult(result)
      setApplyOpen(true)
      if (result.requiresApproval) toast.message("Approval required before this write can run")
    } catch {
      toast.error("Could not apply the recommendation")
    } finally {
      setApplyingId(null)
    }
  }

  const confirmSuggestion = async () => {
    const id = applyResult?.suggestion?.id
    if (!id) return
    setConfirming(true)
    try {
      const result = await enterpriseApi.confirmIntegrationSuggestion(id)
      await suggestions.mutate()
      setApplyResult(result)
      toast.success("Recommendation applied")
    } catch {
      toast.error("Could not confirm the recommendation")
    } finally {
      setConfirming(false)
    }
  }

  const continueAfterApply = () => {
    if (applyResult) {
      const suggestionId = applyResult.suggestion?.id
      if (applyResult.workflowId) {
        const suffix = suggestionId ? `?suggestionId=${encodeURIComponent(suggestionId)}` : ""
        router.push(`/workflows/${applyResult.workflowId}/builder${suffix}`)
      } else if (applyResult.redirectPath) {
        router.push(applyResult.redirectPath)
      }
    }
    setApplyOpen(false)
    setApplyResult(null)
  }

  const dismissFailure = async (id: string) => {
    setDismissingFailure(id)
    try {
      await workflowsApi.dismissFailurePrediction(id)
      await failures.mutate()
    } catch {
      toast.error("Could not dismiss the alert")
    } finally {
      setDismissingFailure(null)
    }
  }

  const data = health.data
  // No score yet is not a bad score, so it gets neither a number nor a grade.
  const scored: Scored | null = data && data.score != null && data.grade != null ? { score: data.score, grade: data.grade } : null
  const band = scored ? healthBand(scored.grade) : null
  const dims = Object.entries(data?.dimensions ?? {})
  const weights = data?.weights ?? {}
  const recs = suggestions.data?.suggestions ?? []
  const risks = data?.risks ?? []
  const snapshots = [...(history.data?.snapshots ?? [])].reverse()
  const alerts = failures.data?.alerts ?? []

  return (
    <>
      <div className="ent-intro">
        <p>What needs fixing across your integrations and workflows.</p>
        <div className="ent-actions">
          <button ref={refreshRef} type="button" className="gs-btn line sm" disabled={!!busy} onClick={() => void refreshAll()}>
            <RefreshCw size={15} className={busy === "refresh" ? "animate-spin" : undefined} aria-hidden />
            Refresh
          </button>
          {canMaintain ? (
          <button type="button" className="gs-btn line sm" disabled={!!busy || (!!data && !scored)} onClick={() => void recordSnapshot()}>
            <Camera size={15} aria-hidden />
            {busy === "snapshot" ? "Recording…" : "Record snapshot"}
          </button>
          ) : null}
        </div>
      </div>

      <section className="gs-card" aria-busy={health.isLoading}>
        {health.error && !data ? (
          <SetError message="Integration health did not load." onRetry={() => void health.mutate()} />
        ) : !data ? (
          <SetSkeleton rows={3} label="Loading integration health" />
        ) : (
          <div className="ent-hero">
            {scored ? <HealthRing health={scored} /> : null}
            <div className="ent-hero-text">
              <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                <h3>Integration health</h3>
                {band ? <SetPill tone={band.tone}>{band.label}</SetPill> : <SetPill tone="neutral">Not scored yet</SetPill>}
              </div>
              <p>
                Connector health, workflow success, agent use and approval speed over the last {data.lookbackDays ?? LOOKBACK_DAYS} days.
              </p>
              {formatMoment(data.computedAt) ? (
                <div className="ent-updated">Updated {formatMoment(data.computedAt)}</div>
              ) : null}
            </div>
          </div>
        )}
      </section>

      <div className="ent-grid2">
        <section className="gs-card ent-card">
          <div className="ent-title">
            <Gauge size={17} aria-hidden />
            <h3>What’s behind the score</h3>
          </div>
          
          {!data ? (
            health.error ? <p className="gs-sub">Shows once health loads.</p> : <SetSkeleton rows={4} />
          ) : dims.length === 0 ? (
            <p className="gs-sub">None yet</p>
          ) : (
            dims.map(([key, dim], index) => {
              const tone = dim.score == null ? null : scoreTone(dim.score)
              const weight = weights[key]
              return (
                <div key={key} className="ent-dim">
                  <div className="ent-dim-head">
                    <span>
                      {DIMENSION_LABELS[key] ?? dim.label ?? key}
                      {weight != null ? <span className="w"> · {Math.round(weight * 100)}%</span> : null}
                    </span>
                    <span className="gs-mono">{dim.score ?? "Not measured"}</span>
                  </div>
                  {tone ? (
                    <div className="gs-track" role="presentation">
                      <span
                        className={tone === "green" ? undefined : tone}
                        style={{ width: `${Math.max(0, Math.min(100, dim.score ?? 0))}%`, animationDelay: `${index * 90}ms` }}
                      />
                    </div>
                  ) : null}
                  {dim.summary ? <div className="ent-dim-sum">{plainSummary(dim.summary)}</div> : null}
                </div>
              )
            })
          )}
        </section>

        <section className="gs-card ent-card">
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <div className="ent-title">
              <Lightbulb size={17} aria-hidden />
              <h3 ref={recommendationsHeadingRef} tabIndex={-1}>Recommendations</h3>
            </div>
            {canMaintain ? (
              <button type="button" className="gs-btn text sm" disabled={!!busy} onClick={() => void scanSuggestions()}>
                <Sparkles size={14} aria-hidden />
                {busy === "scan" ? "Scanning…" : "Scan audit data"}
              </button>
            ) : null}
          </div>
          <p className="ent-card-sub">Suggested fixes for reviews and QBRs</p>
          {suggestions.error && !suggestions.data ? (
            <SetError message="Recommendations did not load." onRetry={() => void suggestions.mutate()} />
          ) : !suggestions.data ? (
            <SetSkeleton rows={3} />
          ) : recs.length === 0 ? (
            <div className="gs-empty" style={{ padding: "18px 8px" }}>
              <b>None yet</b>
              <p>
                {canMaintain
                  ? "Scan after your team has used some connectors to get next steps."
                  : "A workspace admin can scan audit data for tailored next steps."}
              </p>
            </div>
          ) : (
            recs.map((rec) => {
              const level = recommendationLevel(rec.priority)
              const install =
                rec.suggestionType === "install_department_pack"
                  ? rec.packId
                    ? `/marketplace/assets/${encodeURIComponent(rec.packId)}`
                    : "/marketplace/assets?type=department_pack"
                  : null
              return (
                <div key={rec.id} className="ent-rec">
                  <span className={`gs-mono ent-rec-level ${level.tone}`}>{level.label}</span>
                  <div className="ent-rec-text">
                    <b>{rec.title}.</b> {rec.message}
                    <div className="ent-rec-acts">
                      <button
                        type="button"
                        className="gs-btn text sm"
                        disabled={applyingId === rec.id || busy === rec.id}
                        onClick={() => void applySuggestion(rec.id)}
                      >
                        {applyingId === rec.id ? "Applying…" : "Apply"}
                      </button>
                      {install ? (
                        <Link className="gs-btn text sm" href={install}>
                          Install pack
                        </Link>
                      ) : null}
                      {rec.connectorType ? (
                        <Link className="gs-btn text sm" href={`/connectors?type=${encodeURIComponent(rec.connectorType)}`}>
                          Open connectors
                        </Link>
                      ) : null}
                      {canMaintain ? (
                        <button
                          type="button"
                          className="gs-btn text sm"
                          disabled={busy === rec.id}
                          onClick={() => void dismissSuggestion(rec.id)}
                        >
                          {busy === rec.id ? "Dismissing…" : "Dismiss"}
                        </button>
                      ) : null}
                    </div>
                  </div>
                </div>
              )
            })
          )}
        </section>
      </div>

      <div className="ent-grid2">
        <section className="gs-card ent-card">
          <div className="ent-title">
            <TrendingUp size={17} aria-hidden />
            <h3>Score history</h3>
          </div>
          <p className="ent-card-sub">Recorded snapshots for trend reviews</p>
          {history.error && !history.data ? (
            <SetError message="Snapshots did not load." onRetry={() => void history.mutate()} />
          ) : !history.data ? (
            <SetSkeleton rows={2} />
          ) : snapshots.length < 2 ? (
            <p className="gs-sub">Record at least two snapshots to chart the trend.</p>
          ) : (
            <>
              <div className="ent-spark" role="img" aria-label={`${snapshots.length} snapshots, latest ${snapshots[snapshots.length - 1].score}`}>
                {snapshots.map((snap, i) => (
                  <span
                    key={snap.id}
                    title={`${formatMoment(snap.recordedAt) ?? ""}: ${snap.score}`}
                    style={{ height: `${Math.max(4, snap.score)}%`, animationDelay: `${i * 30}ms` }}
                  />
                ))}
              </div>
              <div className="ent-axis gs-mono">
                <span>{formatMoment(snapshots[0].recordedAt)}</span>
                <span>{formatMoment(snapshots[snapshots.length - 1].recordedAt)}</span>
              </div>
            </>
          )}
        </section>

        <section className="gs-card ent-card">
          <div className="ent-title">
            <AlertTriangle size={17} aria-hidden />
            <h3>Active risks</h3>
          </div>
          <p className="ent-card-sub">Areas scoring below 70</p>
          {!data ? (
            health.error ? <p className="gs-sub">No risks until health loads.</p> : <SetSkeleton rows={2} />
          ) : risks.length === 0 ? (
            <p className="gs-sub">{scored ? "None right now." : "Shows after the first score."}</p>
          ) : (
            risks.map((risk) => (
              <div key={risk.dimension} className="ent-rec">
                <span className={`gs-mono ent-rec-level ${risk.severity === "high" ? "red" : "amber"}`}>
                  {risk.severity === "high" ? "HIGH" : "MEDIUM"}
                </span>
                <div className="ent-rec-text">
                  <b>{DIMENSION_LABELS[risk.dimension] ?? risk.dimension}</b>
                  {risk.summary ? `: ${plainSummary(risk.summary)}` : ""} ({risk.score}/100)
                </div>
              </div>
            ))
          )}
        </section>
      </div>

      <section className="gs-card ent-card">
        <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <div className="ent-title">
            <ShieldAlert size={17} aria-hidden />
            <h3>Workflow failure predictions</h3>
          </div>
          <div className="ent-actions">
            <Link className="gs-btn line sm" href="/activity?tab=failures">
              View all
            </Link>
            <button type="button" className="gs-btn line sm" disabled={!!busy} onClick={() => void scanFailures()}>
              <Activity size={15} aria-hidden />
              {busy === "failure-scan" ? "Scanning…" : "Scan workflows"}
            </button>
          </div>
        </div>
        <p className="ent-card-sub">Early warnings from expiring sign ins, rate limits and missing scopes</p>
        {failures.error && !failures.data ? (
          <SetError message="Failure predictions did not load." onRetry={() => void failures.mutate()} />
        ) : !failures.data ? (
          <SetSkeleton rows={2} />
        ) : alerts.length === 0 ? (
          <p className="gs-sub">No open failure alerts.</p>
        ) : (
          <div style={{ display: "grid", gap: 12 }}>
            {groupFailureAlertsBySeverity(alerts).map((group) => (
              <div key={group.severity} style={{ display: "grid", gap: 8 }}>
                <span className="gs-eyebrow">
                  {FAILURE_SEVERITY_META[group.severity].label} · {group.items.length}
                </span>
                {group.items.map((alert) => (
                  <FailureAlertRow
                    key={alert.id}
                    alert={alert}
                    onDismiss={(id) => void dismissFailure(id)}
                    dismissing={dismissingFailure}
                  />
                ))}
              </div>
            ))}
          </div>
        )}
      </section>

      <ApplySuggestionResultSheet
        result={applyResult}
        open={applyOpen}
        onOpenChange={setApplyOpen}
        onContinue={continueAfterApply}
        onConfirm={() => void confirmSuggestion()}
        confirming={confirming}
      />
    </>
  )
}
