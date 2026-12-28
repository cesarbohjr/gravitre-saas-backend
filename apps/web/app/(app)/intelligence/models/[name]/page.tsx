"use client"

import { withoutCodes } from "@/lib/intelligence/plain-memory"
import { plainLabel } from "@/lib/display-names"
import { useState } from "react"
import useSWR from "swr"
import Link from "next/link"
import { useParams } from "next/navigation"
import { ArrowLeft, ChartLineUp, Cpu, Play } from "@phosphor-icons/react"
import { toast } from "@/components/intelligence/overlays/toast"
import { AppShell } from "@/components/gravitre/app-shell"
import { EmptyState } from "@/components/gravitre/empty-state"
import { GravitreMetric, GravitrePageHeader } from "@/components/gravitre/nodus-product"
import { Button } from "@/components/ui/button"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Progress } from "@/components/ui/progress"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { useAuth } from "@/lib/auth-context"
import { intelligenceApi, mlAdminApi } from "@/lib/api"
import { APP_ROUTES } from "@/lib/app-routes"
import { SURFACE_COPY } from "@/lib/surface-copy"
import {
  formatPercent,
  formatScore,
  plainDecisionReasoning,
  readNumber,
  readString,
} from "@/lib/intelligence/helpers"
import { getBuiltInModelGuide, orgModelRuntimeStatus } from "@/lib/built-in-model-catalog"
import { ModelStatusBadge } from "@/components/intelligence/model-status-badge"
import { useOrgAdmin } from "@/lib/use-org-admin"
import { SixQuestionsPanel, type SixQuestionsAnswer } from "@/components/intelligence/six-questions-panel"

export default function ModelProfilePage() {
  const { isAdmin } = useOrgAdmin()
  const { user } = useAuth()
  const params = useParams<{ name: string }>()
  const modelName = decodeURIComponent(params.name)
  const guide = getBuiltInModelGuide(modelName)
  const [training, setTraining] = useState(false)

  const { data: catalogData, error, isLoading, mutate: mutateCatalog } = useSWR(user ? "intelligence/models/catalog" : null, () =>
    intelligenceApi.modelCatalog(),
  )
  const { data: readiness, error: readinessError, mutate: mutateReadiness } = useSWR(user ? "intelligence/training-readiness" : null, () =>
    intelligenceApi.trainingReadiness(),
  )
  const { data: evaluations, error: evaluationError, mutate: mutateEvaluations } = useSWR(user ? ["intelligence/evaluations", 30] : null, () =>
    intelligenceApi.intelligenceEvaluations({ periodDays: 30 }),
  )
  const { data: outcomes, error: outcomeError, mutate: mutateOutcomes } = useSWR(user ? ["intelligence/outcomes", 30] : null, () =>
    intelligenceApi.outcomes({ periodDays: 30 }),
  )

  if (!user) {
    return (
      <AppShell title="Model profile">
        <EmptyState title="Sign in required" description="Log in to view this model profile." />
      </AppShell>
    )
  }

  if (isLoading && !catalogData) return <AppShell title="Model profile"><p className="p-6 text-sm text-muted-foreground">Loading model…</p></AppShell>
  const rawCatalogEntry = catalogData?.catalog?.[modelName]
  const catalogEntry = (rawCatalogEntry ?? {}) as Record<string, unknown>
  const statusEntry = catalogData?.orgTrainingStatus?.[modelName]
  if (!rawCatalogEntry && !statusEntry && catalogData) {
    return (
      <AppShell title="Model profile">
        <EmptyState title="Model not found" description={"This model isn’t available in your workspace."} />
      </AppShell>
    )
  }

  if (error && !catalogData) {
    return (
      <AppShell title="Model profile">
        <WorkSectionErrorCard title="Unable to load model" error={error} onRetry={() => void mutateCatalog()} />
      </AppShell>
    )
  }

  // Module C / STA-331: prefer runtime_status (artifact load) over catalog TRAINED.
  const status = orgModelRuntimeStatus(statusEntry)
  const isPlanned = status.toUpperCase() === "PLANNED" || status.toUpperCase() === "DISABLED"
  const readinessEntry = ((readiness?.by_model as Record<string, Record<string, unknown>> | undefined) ?? {})[
    modelName
  ]
  const signalsAvailable = readNumber(readinessEntry?.signals_available, NaN)
  const minRequired = readNumber(readinessEntry?.min_required, NaN)
  const readinessStatus = readString(readinessEntry?.status, "")
  const hasGate = Number.isFinite(signalsAvailable) && signalsAvailable >= 0 && Number.isFinite(minRequired) && minRequired > 0
  const progress = isPlanned || !hasGate ? null : Math.min(100, Math.round((signalsAvailable / minRequired) * 100))
  const activationRequirement = readString(
    catalogEntry.min_data,
    readString(statusEntry?.activation, "See catalog requirements"),
  )
  const lastTrainedRaw = readString(readinessEntry?.last_trained_at, "")
  const lastTrainedParsed = lastTrainedRaw ? new Date(lastTrainedRaw) : null
  const lastTrainedDisplay =
    lastTrainedParsed && !Number.isNaN(lastTrainedParsed.getTime())
      ? lastTrainedParsed.toLocaleString()
      : lastTrainedRaw || "—"
  const outcomeScore = catalogData?.outcomeScores?.[modelName]
  const outcomeScoreDisplay =
    outcomeScore == null || Number.isNaN(Number(outcomeScore)) ? "—" : formatScore(Number(outcomeScore))

  async function handleTrain() {
    if (training) return
    setTraining(true)
    try {
      const result = await mlAdminApi.trainModel(modelName)
      if (result.trained) { toast.success(`Training requested for ${guide.label}`); void mutateReadiness(); void mutateCatalog() }
      else toast.message(withoutCodes(result.message || result.reason) || "Training not started")
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not request training")
    } finally {
      setTraining(false)
    }
  }

  const modelPerformance = (evaluations?.model_performance as Record<string, unknown> | undefined) ?? {}
  const recentEvents = ((outcomes?.recent_events as Array<Record<string, unknown>> | undefined) ?? []).filter(
    (row) => readString(row.model_name) === modelName,
  )

  // Phase 2.5 — six-question structure sourced entirely from real, already-fetched
  // data. "Where used" only appears when the catalog lists uses.
    const inventory = catalogData?.inventory?.[modelName]
  const check = (value: string | null | undefined) =>
    !value || value === "not_verified" || value === "unknown" ? "not checked yet" : plainLabel(value).toLowerCase()
  const useCases = (catalogEntry.use_cases as string[] | undefined) ?? []
  const sixQuestionsAnswers: SixQuestionsAnswer[] = [
    { question: "what", answer: guide.summary },
    { question: "why", answer: guide.whyItMatters },
    {
      question: "learnsFrom",
      answer: guide.howToFeed ? `${guide.dataExplainer} ${guide.howToFeed}` : guide.dataExplainer,
    },
    isPlanned
      ? {
          question: "howWell",
          answer: "This model isn’t available yet.",
          isGap: true,
        }
      : outcomeScoreDisplay === "—"
        ? {
            question: "howWell",
            answer: "Not enough results yet to score it.",
            isGap: true,
          }
        : {
            question: "howWell",
            answer: outcomes ? `Outcome score ${outcomeScoreDisplay} from ${recentEvents.length} ${recentEvents.length === 1 ? "result" : "results"} in the last 30 days.` : `Outcome score ${outcomeScoreDisplay}.`,
          },
    ...(useCases.length > 0
      ? [{ question: "whereUsed" as const, answer: useCases.map((useCase) => plainLabel(useCase)).join(", ") }]
      : []),
    {
      question: "howToImprove",
      answer: isPlanned
        ? "Nothing to do yet."
        : guide.howToFeed || "Connect more apps and keep using Gravitre, then train it again.",
    },
  ]

  return (
    <AppShell title={guide.label}>
      <div>
        <GravitrePageHeader art="moment-focus-time"
          eyebrow={SURFACE_COPY.builtInModels.title}
          title={guide.label}
          description={guide.summary}
          icon={<Cpu className="h-5 w-5" weight="duotone" aria-hidden />}
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <Button className="min-h-11" variant="ghost" size="sm" asChild>
                <Link href={APP_ROUTES.builtInModels}>
                  <ArrowLeft className="mr-2 h-4 w-4" aria-hidden />
                  Back
                </Link>
              </Button>
              <ModelStatusBadge status={status} showDetail={false} />
              {isAdmin && catalogData?.inventory?.[modelName]?.manual_training_supported === true && !isPlanned ? (
                <Button className="min-h-11" size="sm" onClick={handleTrain} disabled={training}>
                  <Play className="mr-2 h-4 w-4" weight="fill" aria-hidden />
                  {training ? "Requesting…" : "Request training"}
                </Button>
              ) : null}
            </div>
          }
        >
          <p className="text-sm text-muted-foreground">
            Trained model: {check(inventory?.artifact_readiness)}. Working check: {check(inventory?.inference_health)}. Your data:{" "}
            {check(inventory?.data_eligibility.status)}. Confirmed results: {inventory?.verified_outcomes_count ?? "not checked yet"}.
          </p>
        </GravitrePageHeader>

        <div data-composition="understand" className="space-y-6 px-[var(--np-page-pad-sm)] pb-28 pt-6 sm:px-[var(--np-page-pad)]">
          {error ? <WorkSectionErrorCard title="Could not refresh this model" error={error} onRetry={() => void mutateCatalog()} /> : null}
          {readinessError ? <WorkSectionErrorCard title="Training progress isn’t available" error={readinessError} onRetry={() => void mutateReadiness()} /> : null}
          {evaluationError ? <WorkSectionErrorCard title="Performance isn’t available" error={evaluationError} onRetry={() => void mutateEvaluations()} /> : null}
          {outcomeError ? <WorkSectionErrorCard title="Results aren’t available" error={outcomeError} onRetry={() => void mutateOutcomes()} /> : null}
          <section className="grid grid-cols-1 gap-[var(--np-kpi-gap)] sm:grid-cols-2 lg:grid-cols-4">
            <GravitreMetric
              label="Readiness"
              value={progress == null ? "Not available" : `${progress}%`}
              hint={isPlanned ? "Not trainable yet" : (readinessStatus ? plainLabel(readinessStatus) : undefined)}
            />
            <GravitreMetric
              label="Examples" value={isPlanned || !hasGate ? "Not available" : `${signalsAvailable} of ${minRequired}`} hint="Needed to train"
            />
            <GravitreMetric label="Outcome score" value={outcomeScoreDisplay}  />
            <GravitreMetric label="Last trained" value={lastTrainedDisplay}  />
          </section>

          {isPlanned ? (
            <EmptyState
              iconSlot={
                <span className="flex h-16 w-16 items-center justify-center rounded-xl bg-warning/10">
                  <ChartLineUp className="h-8 w-8 text-warning" weight="duotone" aria-hidden />
                </span>
              }
              title={`${guide.label} isn’t active yet`}
              description={plainDecisionReasoning(guide.dataExplainer || activationRequirement)}
            />
          ) : null}

          <Tabs defaultValue="overview">
            <TabsList className="flex h-auto w-full flex-wrap justify-start">
              <TabsTrigger className="min-h-11" value="overview">Overview</TabsTrigger>
              <TabsTrigger className="min-h-11" value="performance">Performance</TabsTrigger>
              <TabsTrigger className="min-h-11" value="readiness">Training</TabsTrigger>
              <TabsTrigger className="min-h-11" value="impact">Results</TabsTrigger>
            </TabsList>

            <TabsContent value="overview" className="mt-6 space-y-4">
              <div>
                <SixQuestionsPanel answers={sixQuestionsAnswers} />
              </div>
                  <div className="flex flex-wrap gap-2">
                    <Button className="min-h-11" size="sm" variant="outline" asChild>
                      <Link href={APP_ROUTES.models}>Add custom models</Link>
                    </Button>
                    <Button className="min-h-11" size="sm" variant="ghost" asChild>
                      <Link href={`${APP_ROUTES.models}#training`}>Training runs</Link>
                    </Button>
                  </div>
              <section className="grid grid-cols-1 gap-[var(--np-kpi-gap)] sm:grid-cols-3">
                <GravitreMetric
                  label="Model type"
                  value={plainLabel(readString(catalogEntry.model_type, ""), "—")}
                />
                <GravitreMetric
                  label="Can act on its own" value={statusEntry?.advisory_only === true ? "No, it only suggests" : statusEntry?.advisory_only === false ? "Yes" : "Not available"}
                />
                <GravitreMetric
                  label="Until it’s trained"
                  value={plainLabel(readString(statusEntry?.fallback, readString(catalogEntry.fallback, "")), "—")}
                />
              </section>
            </TabsContent>

            <TabsContent value="performance" className="mt-6 space-y-4">
              {readString(modelPerformance.status) === "insufficient_data" ? (
                <EmptyState
                  title="Not enough predictions measured yet"
                  description="Scores appear here as this model is used."
                />
              ) : (
                <section className="grid grid-cols-1 gap-[var(--np-kpi-gap)] sm:grid-cols-3">
                  <GravitreMetric label="Status" value={plainLabel(readString(modelPerformance.status, ""), "—")} />
                  <GravitreMetric label="Predictions checked" value={Number.isFinite(readNumber(modelPerformance.samples, NaN)) ? readNumber(modelPerformance.samples, NaN) : "Not available"} />
                  <GravitreMetric
                    label="Suggestions approved"
                    value={formatPercent(evaluations?.recommendation_approval_rate as number | null)}
                  />
                </section>
              )}
            </TabsContent>

            <TabsContent value="readiness" className="mt-6 space-y-4">
              {progress == null ? (
                <p className="text-sm text-muted-foreground">
                  {isPlanned ? "This model isn’t available yet." : "Training progress isn’t available right now."}
                </p>
              ) : (
                <>
                  <Progress value={progress} className="h-2" />
                  <p className="text-sm text-muted-foreground tabular-nums">
                    {signalsAvailable} of {minRequired} examples needed to train
                  </p>
                  <p className="text-xs text-muted-foreground">{guide.dataExplainer}</p>
                </>
              )}
            </TabsContent>

            <TabsContent value="impact" className="mt-6 space-y-4">
              <section className="grid grid-cols-1 gap-[var(--np-kpi-gap)] sm:grid-cols-3">
                <GravitreMetric label="Results" value={outcomes ? recentEvents.length : "Not available"} />
                <GravitreMetric
                  label="Average confidence"
                  value={formatScore(Number.isFinite(readNumber(outcomes?.avg_confidence, NaN)) ? readNumber(outcomes?.avg_confidence, NaN) : null)}
                />
                <GravitreMetric
                  label="Uses"
                  value={(catalogEntry.use_cases as string[] | undefined)?.length ?? "—"}
                />
              </section>
              {!outcomes ? <p className="text-sm text-muted-foreground">Results aren’t available right now.</p> : recentEvents.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No results in the last 30 days.
                </p>
              ) : (
                <ul className="space-y-2 text-sm">
                  {recentEvents.slice(0, 8).map((row, index) => (
                    <li key={String(row.id ?? index)} className="rounded-lg border border-border/60 px-3 py-2">
                      {plainLabel(readString(row.outcome_event, "Result"))}
                      {row.created_at && !Number.isNaN(Date.parse(String(row.created_at))) ? ` · ${new Date(String(row.created_at)).toLocaleDateString("en-US", { month: "short", day: "numeric" })}` : ""}
                    </li>
                  ))}
                </ul>
              )}
            </TabsContent>
          </Tabs>
        </div>
      </div>
    </AppShell>
  )
}
