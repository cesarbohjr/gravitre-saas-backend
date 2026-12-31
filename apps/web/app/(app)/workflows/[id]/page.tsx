"use client"

import { use, useRef, useState } from "react"
import useSWR from "swr"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { AppShell } from "@/components/gravitre/app-shell"
import { EnvironmentBadge } from "@/components/gravitre/environment-badge"
import { runStatusLabel, stepTypeLabel } from "@/components/workflows/workflow-fleet-model"
import { plainLabel } from "@/lib/display-names"
import { StatusChip } from "@/components/gravitre/visual"
import { HeroPill, PageHero } from "@/components/gravitre/page-hero"
import { BandPanel } from "@/components/workspace/band-panel"
import { WorkflowsArt } from "@/components/dashboard/art/dashboard-art"
import { Illustration } from "@/components/gravitre/illustration"
import { AskGravitreSummonButton } from "@/components/intelligence/ask-gravitre-summon-button"
import { usePublishGravitreAISelection } from "@/components/gravitre/ai-workspace-provider"
import { Button } from "@/components/ui/button"
import { WorkDecisionDialog } from "@/components/gravitre/work-decision-dialog"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { HeldEventsNote } from "@/components/workflows/held-events-note"
import { WorkflowPreRunPanel } from "@/components/workflows/workflow-pre-run-panel"
import type { IntelligenceDrawerNode } from "@/components/workflows/intelligence-drawer"
import { workflowsApi, runsApi } from "@/lib/api"
import { useAuth } from "@/lib/auth-context"
import { toast } from "@/components/agents/overlays/toast"
import { Calendar, ChevronRight, Loader2, Rocket, GitBranch } from "lucide-react"

export default function WorkflowDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params)
  const { user } = useAuth()
  const router = useRouter()
  const mutationLock = useRef(false)
  const [decision, setDecision] = useState<"run" | "cancel" | null>(null)
  const [isRunning, setIsRunning] = useState(false)

  const {
    data: workflow,
    error,
    isLoading,
    mutate: mutateWorkflow,
  } = useSWR(user ? ["workflow-detail", id] : null, () => workflowsApi.get(id))
  usePublishGravitreAISelection({
    kind: "workflow",
    id,
    label: workflow?.name?.trim() || "Workflow",
  })

  const {
    data: builder,
    error: builderError,
    isLoading: builderLoading,
    mutate: mutateBuilder,
  } = useSWR(user ? ["workflow-builder", id] : null, () => workflowsApi.getBuilder(id))

  const {
    data: latestRuns,
    error: latestError,
    isLoading: latestLoading,
    mutate: mutateLatestRuns,
  } = useSWR(
    user ? ["workflow-latest-run", id] : null,
    () => runsApi.list({ workflow_id: id, limit: 1 }),
    { refreshInterval: 5000 },
  )
  const latestRun = latestRuns?.runs?.[0]

  const {
    data: activeRuns,
    error: activeError,
    isLoading: activeLoading,
    mutate: mutateActiveRuns,
  } = useSWR(
    user ? ["workflow-active-run", id] : null,
    () => runsApi.list({ workflow_id: id, status: "running", limit: 1 }),
    { refreshInterval: 4000 },
  )
  const activeRun = activeRuns?.runs?.[0]
  const activeRunId = activeRun?.id ? String(activeRun.id) : null

  const intelligenceNodes: IntelligenceDrawerNode[] = (builder?.nodes ?? []).map((node) => ({
    id: String(node.id),
    name: String(node.name ?? node.title ?? "Step"),
    type: String(node.node_type ?? "task"),
  }))

  const isActive = String(workflow?.status ?? "").toLowerCase() === "active"
  const canRunLive =
    intelligenceNodes.length > 0 &&
    !builderError &&
    !builderLoading &&
    !activeError &&
    !activeLoading &&
    Boolean(activeRuns) &&
    Boolean(workflow) &&
    !error
  const hasActiveRun = Boolean(activeRunId)

  const handleRunNow = async () => {
    if (!canRunLive || hasActiveRun || mutationLock.current) throw new Error("This workflow changed. Refresh the page and try again.")
    mutationLock.current = true
    setIsRunning(true)
    try {
      if (!isActive) {
        await workflowsApi.update(id, { status: "active" })
        void mutateWorkflow().catch(() => undefined)
      }
      const result = await workflowsApi.execute({ workflow_id: id })
      const runId = result.run_id
      if (!runId)
        throw new Error(
          "Couldn't confirm that the run started. Check run history before trying again.",
        )
      if (result.start_confirmed === false) toast.warning("Start not confirmed", { description: result.message })
      else toast.success("Run requested", {
        description: result.status
          ? runStatusLabel(result.status)
          : "Follow it in run history.",
      })
      void Promise.allSettled([mutateLatestRuns(), mutateActiveRuns()])
      if (runId) {
        router.push(`/runs/${runId}`)
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not start this run"
      const payload =
        err && typeof err === "object" && "payload" in err
          ? (err as { payload?: { detail?: { active_run_id?: string } } }).payload
          : undefined
      const blockedId =
        typeof payload?.detail?.active_run_id === "string"
          ? payload.detail.active_run_id
          : activeRunId
      toast.error(message, {
        action: blockedId
          ? {
              label: "Open run",
              onClick: () => router.push(`/runs/${blockedId}`),
            }
          : undefined,
      })
      void mutateActiveRuns().catch(() => undefined)
      throw err
    } finally {
      mutationLock.current = false
      setIsRunning(false)
    }
  }

  const handleCancelActiveRun = async () => {
    if (!activeRunId || mutationLock.current) return
    mutationLock.current = true
    setIsRunning(true)
    try {
      const result = await runsApi.cancel(activeRunId)
      toast.success(result.appliedEagerly ? "Run cancelled." : "Cancel requested.", {
        description: result.appliedEagerly
          ? "You can start a new run now."
          : "The run stops before its next step.",
      })
      void Promise.allSettled([mutateLatestRuns(), mutateActiveRuns()])
    } catch (err) {
      throw err
    } finally {
      mutationLock.current = false
      setIsRunning(false)
    }
  }

  return (
    <AppShell title={workflow?.name ?? "Workflow"}>
      <div
        className="mx-auto max-w-6xl pb-24 pt-5 [&_[data-slot=button]]:min-h-11"
        data-composition="operate"
      >
        <div className="space-y-5 px-[var(--np-page-pad-sm)] sm:px-[var(--np-page-pad)]">
          <PageHero
            art={<WorkflowsArt />}
            eyebrow="Workflow"
            back={{ href: "/workflows", label: "Workflows" }}
            title={
              isLoading
                ? "Loading…"
                : error && !workflow
                  ? "Workflow unavailable"
                  : (workflow?.name ?? "Workflow")
            }
            pills={
              workflow ? (
                <>
                  {workflow.status ? (
                    <HeroPill tone={isActive ? "green" : undefined}>{plainLabel(String(workflow.status))}</HeroPill>
                  ) : null}
                  {["production", "staging"].includes(workflow.environment ?? "") ? (
                    <EnvironmentBadge
                      environment={workflow.environment === "production" ? "production" : "staging"}
                    />
                  ) : null}
                </>
              ) : null
            }
            description={workflow?.description || undefined}
            stats={
              workflow
                ? [
                    { label: "Steps", value: builder ? intelligenceNodes.length : builderLoading ? null : undefined },
                    {
                      label: "Latest run",
                      value: latestRun?.status
                        ? runStatusLabel(String(latestRun.stage ?? latestRun.status))
                        : latestLoading && !latestRuns ? null : latestRuns && !latestRun ? "No runs yet" : undefined,
                      tone: latestRun?.status === "completed" ? "green" : latestRun?.status === "failed" ? "red" : undefined,
                    },
                  ]
                : []
            }
            buttons={
              <>
                <Button
                  disabled={!canRunLive || isRunning || isLoading || Boolean(error) || hasActiveRun}
                  onClick={() => setDecision("run")}
                >
                  {isRunning ? (
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                  ) : (
                    <Rocket className="h-4 w-4" aria-hidden />
                  )}
                  Run now
                </Button>
                <Button variant="outline" asChild>
                  <Link href={`/workflows/${id}/builder`}>
                    <GitBranch className="h-4 w-4" aria-hidden />
                    Open builder
                  </Link>
                </Button>
                <Button variant="outline" asChild>
                  <Link href={`/runs?workflow_id=${encodeURIComponent(id)}`}>Run history</Link>
                </Button>
                <AskGravitreSummonButton className="px-2 text-sm" />
              </>
            }
          />

          {error && !workflow && !isLoading ? (
            <Illustration name="moment-error" width={160} />
          ) : null}
          {error ? (
            <WorkSectionErrorCard
              title="Couldn't refresh this workflow"
              error={error}
              onRetry={() => void mutateWorkflow()}
            />
          ) : null}
          {isLoading && !workflow ? (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading workflow…
            </div>
          ) : workflow ? (
            <>
              {builder ? <WorkflowPreRunPanel workflowId={id} nodes={intelligenceNodes} /> : null}
              {activeError ? (
                <WorkSectionErrorCard
                  title="Couldn't check for a run in progress"
                  message="Try again before you start another run."
                  error={activeError}
                  onRetry={() => void mutateActiveRuns()}
                />
              ) : activeLoading ? (
                <p role="status" className="text-sm text-muted-foreground">
                  Checking for a run in progress…
                </p>
              ) : null}

              {hasActiveRun ? (
                <section className="border-b border-divide py-4">
                  <h2 className="flex items-center gap-2 text-base font-medium">
                    <Loader2 className="h-4 w-4 animate-spin text-info" />
                    Run in progress
                  </h2>
                  <p className="mt-1 text-sm text-muted-foreground">
                    You can start another run when this one finishes.
                  </p>
                  <div className="mt-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                    <div className="flex flex-wrap gap-2 shrink-0">
                      <Button size="sm" variant="outline" asChild>
                        <Link href={`/runs/${activeRunId}`}>View progress</Link>
                      </Button>
                      <Button
                        size="sm"
                        variant="destructive"
                        disabled={isRunning}
                        onClick={() => setDecision("cancel")}
                      >
                        Cancel run
                      </Button>
                    </div>
                  </div>
                </section>
              ) : null}

              <HeldEventsNote workflowId={id} />

              <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_360px] lg:items-start">
              <BandPanel title="Steps">
                <div>
                  {builderError ? (
                    <WorkSectionErrorCard
                      title="Couldn't refresh the steps"
                      error={builderError}
                      onRetry={() => void mutateBuilder()}
                    />
                  ) : null}
                  {builderLoading && !builder ? (
                    <p role="status">Loading steps…</p>
                  ) : !builder ? null : intelligenceNodes.length === 0 ? (
                    <div>
                    <Illustration name="moment-welcome" width={140} className="mb-3" />
                    <p className="text-sm text-muted-foreground">
                      No steps yet.{" "}
                      <Link
                        href={`/workflows/${id}/builder`}
                        className="text-primary underline-offset-4 hover:underline"
                      >
                        Open the builder
                      </Link>{" "}
                      to design this workflow.
                    </p>
                    </div>
                  ) : (
                    <ol className="space-y-2">
                      {intelligenceNodes.map((node, index) => (
                        <li
                          key={node.id}
                          className="flex items-center justify-between gap-2 border-b border-divide py-2 text-sm"
                        >
                          <span>
                            <span className="text-muted-foreground mr-2">{index + 1}.</span>
                            {node.name}
                          </span>
                          <BadgeType type={node.type} />
                        </li>
                      ))}
                    </ol>
                  )}
                  <Button variant="link" className="mt-3 h-auto p-0" asChild>
                    <Link href={`/workflows/${id}/builder`}>
                      Edit in builder
                      <ChevronRight className="h-4 w-4 ml-0.5" />
                    </Link>
                  </Button>
                </div>
              </BandPanel>
              <div className="min-w-0 space-y-5">
              <BandPanel title="Run">
                <div className="flex flex-col gap-3">
                  <p className="text-sm text-muted-foreground max-w-xl">
                    {hasActiveRun
                      ? "A run is in progress. Wait for it to finish, or cancel it."
                      : isActive
                        ? "Runs once with your connected apps."
                        : "This workflow is off. Activate & run turns it on and runs it once."}
                    {builder && intelligenceNodes.length === 0 ? " Add a step in the builder first." : null}
                  </p>
                  <div className="flex flex-wrap gap-2 shrink-0">
                    <Button variant="outline" size="sm" asChild>
                      <Link href={`/workflows/${id}/schedules`}>
                        <Calendar className="h-4 w-4 mr-1" />
                        Schedule runs
                      </Link>
                    </Button>
                    <Button
                      size="sm"
                      disabled={!canRunLive || isRunning || hasActiveRun}
                      onClick={() => setDecision("run")}
                    >
                      {isRunning ? (
                        <Loader2 className="h-4 w-4 mr-1 animate-spin" />
                      ) : (
                        <Rocket className="h-4 w-4 mr-1" />
                      )}
                      {isActive ? "Run now" : "Activate & run"}
                    </Button>
                  </div>
                </div>
              </BandPanel>
              <BandPanel title="Latest run">
                <div className="space-y-3">
                  {latestError ? (
                    <WorkSectionErrorCard
                      title="Couldn't refresh run history"
                      error={latestError}
                      onRetry={() => void mutateLatestRuns()}
                    />
                  ) : null}
                  {latestLoading && !latestRuns ? (
                    <p role="status">Loading run history…</p>
                  ) : !latestRun && !latestError && latestRuns ? (
                    <div>
                      <Illustration name="moment-focus-time" width={140} className="mb-3" />
                      <p className="text-sm text-muted-foreground">
                        No runs yet. Use <span className="font-medium text-foreground">Run now</span>{" "}
                        or <span className="font-medium text-foreground">Schedule runs</span> above.
                      </p>
                    </div>
                  ) : latestRun ? (
                    <>
                      <div className="flex flex-wrap items-center gap-2">
                        {latestRun.status ? (
                          <StatusChip status={String(latestRun.status)}>
                            {runStatusLabel(String(latestRun.stage ?? latestRun.status))}
                          </StatusChip>
                        ) : null}
                        {latestRun.id ? (
                          <Button variant="link" className="h-auto p-0" asChild>
                            <Link href={`/runs/${latestRun.id}`}>
                              View run
                            </Link>
                          </Button>
                        ) : null}
                      </div>
                      {latestRun.status === "failed" || latestRun.status === "cancelled" ? (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={!canRunLive || isRunning || hasActiveRun}
                          onClick={() => setDecision("run")}
                        >
                          Run again
                        </Button>
                      ) : null}
                    </>
                  ) : null}
                </div>
              </BandPanel>
              </div>
              </div>
            </>
          ) : null}
        </div>
      </div>
      {decision ? (
        <WorkDecisionDialog
          title={
            decision === "cancel"
              ? "Cancel this run?"
              : isActive
                ? "Run this workflow in production?"
                : "Activate and run this workflow?"
          }
          description={
            decision === "cancel"
              ? "The run may stop before its next step. Steps that already finished are not undone."
              : `${workflow?.name ?? "This workflow"} will run once with your connected apps.${isActive ? "" : " This also turns the workflow on. It stays on if the run fails."}`
          }
          actionLabel={
            decision === "cancel"
              ? "Cancel run"
              : isActive
                ? "Run in production"
                : "Activate & run"
          }
          cancelLabel="Go back"
          busyLabel={decision === "cancel" ? "Cancelling…" : "Starting…"}
          destructive={decision === "cancel"}
          onCancel={() => setDecision(null)}
          onConfirm={decision === "cancel" ? handleCancelActiveRun : handleRunNow}
        />
      ) : null}
    </AppShell>
  )
}

function BadgeType({ type }: { type: string }) {
  return (
    <span className="rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground font-medium">
      {stepTypeLabel(type)}
    </span>
  )
}
