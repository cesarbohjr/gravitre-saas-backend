"use client"

import { use, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { reportedCount } from "@/lib/workflow-evidence"
import useSWR from "swr"
import Link from "next/link"
import { toast } from "@/components/agents/overlays/toast"
import { approvalDecisionReceipt } from "@/lib/approvals/approval-receipt"
import { UNCONFIRMED_DECISION_NOTICE, useUnconfirmedDecisions } from "@/lib/approvals/unconfirmed-decisions"
import { AppShell } from "@/components/gravitre/app-shell"
import { StatusBadge } from "@/components/gravitre/status-badge"
import { PulseDot } from "@/components/gravitre/visual"
import { EnvironmentBadge } from "@/components/gravitre/environment-badge"
import {
  GravitreMetric,
  GravitrePageHeader,
  GravitreSurface,
} from "@/components/gravitre/nodus-product"
import { DataFreshness } from "@/components/gravitre/data-freshness"
import { Illustration } from "@/components/gravitre/illustration"
import { NucleoWorkflow } from "@/components/icons/nucleo/semantic"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import {
  ArrowLeft,
  RefreshCw,
  XCircle,
  Clock,
  CheckCircle,
  AlertCircle,
  Play,
  Pause,
  RotateCcw,
  AlertTriangle,
  Loader2,
} from "lucide-react"
import { fetcher } from "@/lib/fetcher"
import { approvalsApi, runsApi, workflowsApi } from "@/lib/api"
import { interruptRequestedDescription, interruptRequestedMessage } from "@/lib/agent-interrupts"
import { getSelectedOrgFromStorage } from "@/lib/org-context"
import { getSelectedEnvironmentFromStorage } from "@/lib/environment-context"
import { sameRequestWorkspace, type RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { useApprovalWorkspace, type ApprovalWorkspaceIdentity } from "@/lib/use-approval-workspace"
import { followRunOutcomeTransition, formatRunOutcomeProjection, outcomeMatchesRun, presentRunOutcomeProjection, runMatchesWorkspace, scopedDurableEffects } from "@/lib/runs/scoped-run-outcome"
import { useAuth } from "@/lib/auth-context"
import { useOrgAdmin } from "@/lib/use-org-admin"
import { APP_ROUTES } from "@/lib/app-routes"
import { cn } from "@/lib/utils"
import { ExecutionTimeline, type ExecutionStepView } from "@/components/runs/execution-timeline"
import { RunObservabilityConsole } from "@/components/runs/run-observability-console"
import { ApprovalBatchPanel } from "@/components/runs/approval-batch-panel"
import {
  BusinessOutcomeView,
  type BusinessOutcomeDto,
} from "@/components/gravitre/business-outcome/business-outcome-view"
import { summarizeStepError, humanizeLogLine, normalizeStepLogs } from "@/lib/runs/step-summary"
import {
  collectRunActions,
  collectRunSystems,
  lastCompletedStepSummary,
  runDetailRefreshInterval,
  runOutcomeHeadline,
  rollbackRunReceipt,
  compensationForContext,
  graphApprovalMode,
  recoveryRunHref,
  runRetryPresentation,
  runRecoveryReceipt,
  runProgressPresentation,
  refreshRunEvidence,
} from "@/lib/runs/run-outcome-display"
import { TYPE } from "@/lib/design-system"
import { EvidenceChip, grammarToneForStepStatus } from "@/components/gravitre/creative-grammar"
import type { ApprovalBatchView, RunCompensationSummary, RunDetailResponse, RunStatus } from "@/types/api"

type StepStatus = ExecutionStepView["status"]

interface RunView {
  id: string
  workflowId: string
  workflowName: string
  status: RunStatus
  environment: "production" | "staging" | string
  triggeredBy: string
  duration: string
  recordsProcessed: number | null
  stepsCompleted: number
  stepsTotal: number
  errorMessage?: string
  startedAt: string
  /** Chat orchestration durable overview fields */
  isChatOrchestration?: boolean
  goal?: string
  conversationId?: string
}

function formatDurationMs(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return "Not reported"
  if (ms < 1000) return `${ms}ms`
  const seconds = Math.round(ms / 1000)
  if (seconds < 60) return `${seconds}s`
  const minutes = Math.floor(seconds / 60)
  const rem = seconds % 60
  return `${minutes}m ${rem}s`
}

function formatTimestamp(value: string | null | undefined): string {
  if (!value || !Number.isFinite(Date.parse(value))) return "Not reported"
  return new Date(value).toLocaleString()
}

function normalizeStepStatus(status: string): StepStatus {
  const normalized = status.toLowerCase()
  if (normalized === "completed" || normalized === "success") return "completed"
  if (normalized === "running") return "running"
  if (normalized === "failed" || normalized === "error") return "failed"
  if (normalized === "skipped") return "skipped"
  if (normalized === "awaiting_approval" || normalized === "pending_approval") return "awaiting_approval"
  return "pending"
}

function normalizeRunDetail(payload: RunDetailResponse, runId: string): { run: RunView; steps: ExecutionStepView[] } {
  const rawRun = payload.run
  const steps = (payload.steps ?? []).map((step) => {
    const started = step.startedAt ?? null
    const completed = step.completedAt ?? null
    let duration = "-"
    if (started && completed) {
      const ms = new Date(completed).getTime() - new Date(started).getTime()
      duration = formatDurationMs(ms)
    }
    const rawLogs = normalizeStepLogs(step.logs)
    const logs = [
      ...rawLogs.map((line) => humanizeLogLine(line)),
      ...(step.errorMessage && !rawLogs.some((line) => line.includes(step.errorMessage!))
        ? [humanizeLogLine(step.errorMessage)]
        : []),
    ].filter(Boolean)
    return {
      id: step.id,
      name: step.name || "Step",
      stepType: step.stepType || undefined,
      status: normalizeStepStatus(step.status),
      duration,
      startedAt: formatTimestamp(started),
      logs: logs.length > 0 ? logs : undefined,
      errorMessage: step.errorMessage,
      inputSnapshot: step.inputSnapshot ?? null,
      outputSnapshot: step.outputSnapshot ?? null,
      isRetryable: step.isRetryable,
    }
  })

  const stepsCompleted = steps.filter((s) => s.status === "completed" || s.status === "skipped").length
  const durationMs = rawRun.durationMs ?? rawRun.duration_ms ?? null
  const parameters = (rawRun.parameters ?? {}) as Record<string, unknown>
  const definition = (rawRun.definitionSnapshot ?? rawRun.definition_snapshot ?? {}) as Record<
    string,
    unknown
  >
  const isChatOrchestration =
    parameters.source === "chat_orchestration" || definition.source === "chat_orchestration"
  const goal = String(parameters.goal || parameters.label || definition.name || "").trim() || undefined
  const conversationId =
    String(
      parameters.conversation_id || parameters.conversationId || definition.conversation_id || "",
    ).trim() || undefined

  return {
    run: {
      id: String(rawRun.id ?? runId),
      workflowId: String(rawRun.workflowId ?? rawRun.workflow_id ?? ""),
      workflowName: String(rawRun.workflowName ?? rawRun.workflow_name ?? goal ?? "Workflow run"),
      status: String(rawRun.status ?? "Not reported") as RunStatus,
      environment: String(rawRun.environment ?? "Not reported"),
      triggeredBy: String(rawRun.triggeredBy ?? rawRun.triggered_by ?? "Unknown"),
      duration: formatDurationMs(durationMs),
      recordsProcessed: reportedCount(rawRun.recordsProcessed ?? rawRun.records_processed),
      stepsCompleted,
      stepsTotal: steps.length,
      errorMessage: String(rawRun.errorMessage ?? rawRun.error ?? rawRun.error_message ?? "") || undefined,
      startedAt: formatTimestamp(rawRun.startedAt ?? rawRun.started_at ?? rawRun.created_at),
      isChatOrchestration,
      goal,
      conversationId,
    },
    steps,
  }
}

const stepStatusIcons = {
  completed: CheckCircle,
  running: Play,
  failed: AlertCircle,
  pending: Clock,
  skipped: Pause,
  awaiting_approval: Clock,
}

const stepStatusColors: Record<StepStatus, string> = {
  completed: "text-success",
  running: "text-info",
  failed: "text-destructive",
  pending: "text-warning",
  skipped: "text-muted-foreground",
  awaiting_approval: "text-warning",
}

const statusVariants: Record<string, "success" | "error" | "warning" | "info"> = {
  completed: "success",
  partial_success: "warning",
  verification_inconclusive: "warning",
  failed: "error",
  running: "info",
  verifying: "info",
  queued: "info",
  needs_approval: "warning",
  flagged_for_review: "warning",
  pending: "warning",
  paused: "warning",
  cancelled: "error",
  rejected: "error",
  pending_approval: "warning",
  awaiting_approval: "warning",
  approved: "info",
}

export default function RunDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params)
  const { identity, loading } = useApprovalWorkspace()
  if (!identity) {
    return (
      <AppShell title="Run detail">
        <div className="px-[var(--np-page-pad)] py-8">
          {loading ? <Spinner size="lg" /> : <p>Select a workspace and sign in to view this run.</p>}
        </div>
      </AppShell>
    )
  }

  return <ScopedRunDetail key={JSON.stringify([id, identity.key])} id={id} identity={identity} />
}

function ScopedRunDetail({ id, identity }: { id: string; identity: ApprovalWorkspaceIdentity }) {
  const mounted = useRef(false)
  useLayoutEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const scope = useMemo<RequestWorkspaceScope>(() => {
    const [orgId, environment] = JSON.parse(identity.workspace) as [string, string]
    const selected = { orgId, environment }
    return {
      ...selected,
      isCurrent: () => mounted.current && sameRequestWorkspace(
        selected, getSelectedOrgFromStorage()?.id ?? null, getSelectedEnvironmentFromStorage(),
      ),
    }
  }, [identity.workspace])
  const { loading: authLoading } = useAuth()
  const { isAdmin } = useOrgAdmin()
  const [traceOpen, setTraceOpen] = useState(false)

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    if (params.get("trace") === "1") setTraceOpen(true)
  }, [])

  const [showRollbackConfirm, setShowRollbackConfirm] = useState(false)
  const [isRollingBack, setIsRollingBack] = useState(false)
  const [rollbackError, setRollbackError] = useState<string | null>(null)
  const [submittedRollback, setSubmittedRollback] = useState<ReturnType<typeof rollbackRunReceipt> | null>(null)
  const rollbackReceipt = submittedRollback?.originalRunId === id ? submittedRollback : null
  const [isRetryingStep, setIsRetryingStep] = useState(false)
  const [isPausing, setIsPausing] = useState(false)
  const [isCancelling, setIsCancelling] = useState(false)
  const [isCompensating, setIsCompensating] = useState(false)
  const [compensationReceipt, setCompensationReceipt] = useState<{
    runId: string
    environment: string
    summary: RunCompensationSummary
  } | null>(null)
  const [isResolvingApproval, setIsResolvingApproval] = useState(false)
  // An approval decision with no answer from Core may have gone through: it is never retried and
  // no second decision is offered on this run until a reload shows what Core recorded.
  const unconfirmedDecisions = useUnconfirmedDecisions()
  const decisionUnconfirmed = unconfirmedDecisions.has(id)
  const unconfirmedNoticeRef = useRef<HTMLParagraphElement | null>(null)
  useEffect(() => {
    if (decisionUnconfirmed) unconfirmedNoticeRef.current?.focus()
  }, [decisionUnconfirmed])
  const [isResuming, setIsResuming] = useState(false)

  const { data: runData, error, isLoading, mutate, isValidating } = useSWR<RunDetailResponse>(
    [`/api/runs/${id}`, identity.key] as const,
    async ([url]: readonly [string, string]) => {
      const payload = await fetcher<RunDetailResponse>(url, { workspaceScope: scope })
      if (!runMatchesWorkspace(payload?.run, id, scope)) throw new Error("Run scope does not match")
      return payload
    },
    {
      keepPreviousData: false,
      refreshInterval: (latest) => runDetailRefreshInterval(latest?.run?.status),
    },
  )

  const data = error ? undefined : runData

  const { run, steps } = useMemo(() => {
    if (!data) {
      return {
        run: {
          id,
          workflowId: "",
          workflowName: "Workflow run",
          status: "pending" as RunStatus,
          environment: "staging",
          triggeredBy: "-",
          duration: "-",
          recordsProcessed: null,
          stepsCompleted: 0,
          stepsTotal: 0,
          startedAt: "-",
        },
        steps: [] as ExecutionStepView[],
      }
    }
    return normalizeRunDetail(data, id)
  }, [data, id])

  const compensationSummary = compensationForContext(compensationReceipt, id, run.environment)
  const runErrorSummary = useMemo(() => summarizeStepError(run.errorMessage), [run.errorMessage])

  const canInterrupt =
    run.status === "running" ||
    run.status === "verifying" ||
    run.status === "paused" ||
    run.status === "pending" ||
    run.status === "pending_approval" ||
    run.status === "approved"
  const canPause = run.status === "running"
  const canCancel =
    run.status === "running" ||
    run.status === "verifying" ||
    run.status === "paused" ||
    run.status === "pending" ||
    run.status === "pending_approval" ||
    run.status === "approved"
  const canResumePaused = run.status === "paused"
  const canCompensate = run.status === "failed" && isAdmin
  const canResolveGraphApproval = run.status === "awaiting_approval" && isAdmin
  const canResolveExecuteApproval = run.status === "pending_approval" && isAdmin

  const { data: approvalBatchData, error: approvalBatchError, mutate: mutateApprovalBatch } = useSWR<{ batch: ApprovalBatchView | null }>(
    data && canResolveGraphApproval ? [`/api/workflows/runs/${id}/approval-batch`, identity.key] as const : null,
    ([url]: readonly [string, string]) => fetcher(url, { workspaceScope: scope }),
    { refreshInterval: canResolveGraphApproval ? 2000 : 0, keepPreviousData: false },
  )
  const approvalMode = graphApprovalMode(id, approvalBatchData, Boolean(approvalBatchError))
  const approvalBatch = approvalMode === "batch" ? approvalBatchData?.batch : null
  const retry = runRetryPresentation(run.status)
  const canRetry = Boolean(data && !error && isAdmin && !authLoading && run.workflowId)
  const canRetryStep = Boolean(data && !error && isAdmin && !authLoading)
  const progress = runProgressPresentation(run.status)

  const { data: businessOutcomePayload, error: businessOutcomeError, isLoading: outcomeLoading, isValidating: isValidatingBusinessOutcome, mutate: refreshOutcome } =
    useSWR<{ businessOutcome?: BusinessOutcomeDto; durableEvidence?: unknown }>(
      data ? [`/api/business-outcomes/${id}`, identity.key] as const : null,
      ([url]: readonly [string, string]) => fetcher(url, { workspaceScope: scope, cache: "no-store" }),
      { keepPreviousData: false },
    )
  const previousOutcomeRunStatus = useRef<string | undefined>(undefined)
  const outcomeRunStatus = data?.run?.status?.toLowerCase()
  useEffect(() => {
    const previous = previousOutcomeRunStatus.current
    // A transient run read error cancels scheduled reads but does not erase an
    // already observed transition source when the run is fetched again.
    if (outcomeRunStatus) previousOutcomeRunStatus.current = outcomeRunStatus
    return followRunOutcomeTransition(previous, outcomeRunStatus,
      () => scope.isCurrent?.() === true,
      () => { void refreshOutcome().catch(() => undefined) },
    )
  }, [outcomeRunStatus, refreshOutcome, scope])
  const projected = businessOutcomePayload?.businessOutcome
  const businessOutcome = data && !businessOutcomeError && outcomeMatchesRun(projected, id, scope)
    ? projected
    : undefined
  const displayedOutcome = businessOutcome ? presentRunOutcomeProjection(businessOutcome) : undefined
  const projectionExport = businessOutcome ? formatRunOutcomeProjection(businessOutcome) : null
  const durableEffects = businessOutcome && !businessOutcomeError && scope.isCurrent?.()
    ? scopedDurableEffects(businessOutcomePayload?.durableEvidence, data?.run, id, scope)
    : []
  const outcomeHeadline = runOutcomeHeadline({
    businessTitle: businessOutcome?.title,
    goal: run.goal,
    lastCompletedSummary: lastCompletedStepSummary(steps),
  })
  const recordedSystems = collectRunSystems(steps)
  const recordedActions = collectRunActions(steps)
  const recordedOutput = lastCompletedStepSummary(steps)

  const mutationLock = useRef(false)

  // Reject delayed UI actions before dispatch. Core remains the execution
  // authority and the existing POST transport retains the captured scope.
  const canActInCurrentScope = () => Boolean(data && !authLoading && scope.isCurrent?.())

  async function handlePause() {
    if (!canActInCurrentScope()) return
    if (!isAdmin) {
      toast.error("Admin access required to pause runs")
      return
    }
    if (mutationLock.current) return
    mutationLock.current = true
    setIsPausing(true)
    try {
      const result = await runsApi.pause(id, scope)
      if (!canActInCurrentScope()) return
      toast.success(interruptRequestedMessage("pause", { appliedEagerly: result.appliedEagerly }), {
        description: interruptRequestedDescription({ appliedEagerly: result.appliedEagerly }),
      })
      await Promise.allSettled([mutate()])
    } catch (err) {
      if (!canActInCurrentScope()) return
      toast.error("Pause failed", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
    } finally {
      mutationLock.current = false
      setIsPausing(false)
    }
  }

  async function handleCancel() {
    if (!canActInCurrentScope()) return
    if (!isAdmin) {
      toast.error("Admin access required to cancel runs")
      return
    }
    if (mutationLock.current) return
    mutationLock.current = true
    setIsCancelling(true)
    try {
      const result = await runsApi.cancel(id, scope)
      if (!canActInCurrentScope()) return
      toast.success(interruptRequestedMessage("cancel", { appliedEagerly: result.appliedEagerly }), {
        description: interruptRequestedDescription({ appliedEagerly: result.appliedEagerly }),
      })
      await Promise.allSettled([mutate()])
    } catch (err) {
      if (!canActInCurrentScope()) return
      toast.error("Cancel failed", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
    } finally {
      mutationLock.current = false
      setIsCancelling(false)
    }
  }

  const handleRetry = async () => {
    if (!canActInCurrentScope() || !canRetry || mutationLock.current) return
    mutationLock.current = true
    setIsRetryingStep(true)
    try {
      const result = await runsApi.retry(id, scope)
      if (!canActInCurrentScope()) return
      const href = recoveryRunHref(id, result?.run_id)
      if (!href) {
        toast.error("Retry run not identified", {
          description: "Check Activity before requesting another retry.",
        })
        await refreshRunEvidence(mutate, refreshOutcome)
        return
      }
      toast.success("Execution retry requested")
      window.location.assign(href)
    } catch (err) {
      if (!canActInCurrentScope()) return
      toast.error("Retry failed", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
    } finally {
      mutationLock.current = false
      setIsRetryingStep(false)
    }
  }

  const handleRetryStep = async (stepId: string) => {
    if (!canActInCurrentScope() || !canRetryStep || mutationLock.current) return
    mutationLock.current = true
    setIsRetryingStep(true)
    try {
      const result = await runsApi.retryStep(id, stepId, scope)
      if (!canActInCurrentScope()) return
      const receipt = runRecoveryReceipt("Step retry", result)
      if (receipt.failed) toast.error(receipt.message)
      else toast.message(receipt.message)
      await refreshRunEvidence(mutate, refreshOutcome)
    } catch (err) {
      if (!canActInCurrentScope()) return
      toast.error("Step retry failed", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
    } finally {
      mutationLock.current = false
      setIsRetryingStep(false)
    }
  }

  const handleResumePaused = async () => {
    if (!canActInCurrentScope() || !canResumePaused || !isAdmin || authLoading || error || mutationLock.current) return
    mutationLock.current = true
    setIsResuming(true)
    try {
      const result = await runsApi.resumePaused(id, scope)
      if (!canActInCurrentScope()) return
      const receipt = runRecoveryReceipt("Resume", result)
      if (receipt.failed) toast.error(receipt.message)
      else toast.message(receipt.message)
      await refreshRunEvidence(mutate, refreshOutcome)
    } catch (err) {
      if (!canActInCurrentScope()) return
      toast.error("Resume failed", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
    } finally {
      mutationLock.current = false
      setIsResuming(false)
    }
  }

  const handleRequestRollback = () => {
    if (!canActInCurrentScope() || !isAdmin || authLoading || rollbackReceipt) return
    setShowRollbackConfirm(true)
    setRollbackError(null)
  }

  const handleConfirmRollback = async () => {
    if (!canActInCurrentScope() || !isAdmin || authLoading || rollbackReceipt || mutationLock.current) return
    mutationLock.current = true
    setIsRollingBack(true)
    setRollbackError(null)
    try {
      if (!canActInCurrentScope()) return
      const result = await runsApi.rollback(id, scope)
      setSubmittedRollback(rollbackRunReceipt(id, result))
      setShowRollbackConfirm(false)
    } catch (err) {
      if (!canActInCurrentScope()) return
      setRollbackError(err instanceof Error ? err.message : "Failed to initiate rollback. Please try again.")
    } finally {
      mutationLock.current = false
      setIsRollingBack(false)
    }
  }

  const handleCompensate = async () => {
    if (!canActInCurrentScope()) return
    if (!isAdmin || authLoading) {
      toast.error("Admin access required to run compensations")
      return
    }
    if (mutationLock.current) return
    mutationLock.current = true
    setIsCompensating(true)
    setCompensationReceipt(null)
    try {
      const summary = await runsApi.compensate(id, scope)
      if (!canActInCurrentScope()) return
      setCompensationReceipt({ runId: id, environment: run.environment, summary })
      toast.success("Compensation run finished", {
        description: `${summary.compensated} compensated · ${summary.failed} failed · ${summary.skipped} skipped`,
      })
      await refreshRunEvidence(mutate, refreshOutcome)
    } catch (err) {
      if (!canActInCurrentScope()) return
      toast.error("Compensation failed", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
    } finally {
      mutationLock.current = false
      setIsCompensating(false)
    }
  }

  const showApprovalReceipt = (result: unknown) => {
    const receipt = approvalDecisionReceipt(result)
    toast[receipt.tone](receipt.title, { description: receipt.description })
  }

  const handleGraphApproval = async (decision: "approved" | "rejected") => {
    if (!canActInCurrentScope() || !canResolveGraphApproval || authLoading || approvalMode !== "single") return
    if (unconfirmedDecisions.has(id)) return
    if (mutationLock.current) return
    mutationLock.current = true
    setIsResolvingApproval(true)
    try {
      const result = await workflowsApi.resumeRun(id, { decision }, scope)
      if (!canActInCurrentScope()) return
      showApprovalReceipt(result)
      await Promise.allSettled([mutate(), mutateApprovalBatch()])
    } catch (err) {
      if (!canActInCurrentScope()) return
      if (unconfirmedDecisions.hold(id, err)) return
      toast.error("Could not resolve approval", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
    } finally {
      mutationLock.current = false
      setIsResolvingApproval(false)
    }
  }

  const handleBatchApproval = async (
    decisions: Array<{ itemKey: string; decision: "approved" | "rejected"; comment?: string }>,
  ) => {
    if (!canActInCurrentScope() || !canResolveGraphApproval || authLoading || approvalMode !== "batch" || !approvalBatch?.batchId) return
    if (unconfirmedDecisions.has(id)) return
    if (mutationLock.current) return
    mutationLock.current = true
    setIsResolvingApproval(true)
    try {
      const result = await workflowsApi.decideApprovalBatch(id, {
        batchId: approvalBatch.batchId,
        decisions: decisions.map((entry) => ({
          itemKey: entry.itemKey,
          decision: entry.decision,
          comment: entry.comment,
        })),
        resume: true,
      }, scope)
      if (!canActInCurrentScope()) return
      showApprovalReceipt(result)
      await Promise.allSettled([mutate(), mutateApprovalBatch()])
    } catch (err) {
      if (!canActInCurrentScope()) return
      if (unconfirmedDecisions.hold(id, err)) return
      toast.error("Could not submit batch approval", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
    } finally {
      mutationLock.current = false
      setIsResolvingApproval(false)
    }
  }

  const handleExecuteApproval = async (decision: "approved" | "rejected") => {
    if (!canActInCurrentScope() || !canResolveExecuteApproval || unconfirmedDecisions.has(id)) return
    if (!isAdmin) {
      toast.error("Admin access required to approve execute runs")
      return
    }
    if (mutationLock.current) return
    mutationLock.current = true
    setIsResolvingApproval(true)
    try {
      const result = decision === "approved"
        ? await approvalsApi.approve(id, undefined, scope)
        : await approvalsApi.reject(id, undefined, scope)
      if (!canActInCurrentScope()) return
      showApprovalReceipt(result)
      await Promise.allSettled([mutate()])
    } catch (err) {
      if (!canActInCurrentScope()) return
      if (unconfirmedDecisions.hold(id, err)) return
      toast.error("Approval action failed", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
    } finally {
      mutationLock.current = false
      setIsResolvingApproval(false)
    }
  }

  const handleCancelRollback = () => {
    if (mutationLock.current) return
    setShowRollbackConfirm(false)
    setRollbackError(null)
  }

  const headerTitle =
    run.isChatOrchestration
      ? run.goal || "Chat orchestration"
      : run.workflowName || run.workflowId || "Workflow run"

  const headerDescription = run.isChatOrchestration
    ? `Triggered by ${run.triggeredBy}`
    : `Workflow run · Triggered by ${run.triggeredBy}`

  const runActions = (
    <div className="flex flex-wrap items-center gap-2">
      <DataFreshness
        updatedAt={data ? Date.now() : null}
        isRefreshing={isValidating || isValidatingBusinessOutcome}
        onRefresh={() => void refreshRunEvidence(mutate, refreshOutcome)}
      />
      {canResumePaused && (
        <Button
          size="sm"
          className="h-8 gap-2"
          onClick={handleResumePaused}
          disabled={!isAdmin || isResuming}
        >
          {isResuming ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Play className="h-3.5 w-3.5" />
          )}
          Resume
        </Button>
      )}
      {canPause && (
        <Button
          variant="outline"
          size="sm"
          className="h-8 gap-2"
          onClick={handlePause}
          disabled={!isAdmin || isPausing}
        >
          {isPausing ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Pause className="h-3.5 w-3.5" />
          )}
          Pause
        </Button>
      )}
      {canCancel && (
        <Button
          variant="outline"
          size="sm"
          className="h-8 gap-2"
          onClick={handleCancel}
          disabled={!isAdmin || isCancelling}
        >
          {isCancelling ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <XCircle className="h-3.5 w-3.5" />
          )}
          Cancel
        </Button>
      )}
      {canRetry && (
        <Button size="sm" className="h-8 gap-2" onClick={handleRetry} disabled={isRetryingStep}>
          {isRetryingStep ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <RefreshCw className="h-3.5 w-3.5" />
          )}
          {retry}
        </Button>
      )}
    </div>
  )

  if (!data) {
    return (
      <AppShell title={`Run ${id}`}>
        <div className="flex h-full min-h-0 w-full flex-col bg-[color:var(--g-canvas)]" data-composition="operate">
          <GravitrePageHeader
            eyebrow="Execution"
            title="Run detail"
            icon={<NucleoWorkflow className="h-5 w-5" />}
            description={isLoading ? "Loading run…" : "Run details are unavailable in this workspace."}
          />
          <div className="flex flex-1 items-center justify-center px-[var(--np-page-pad)] py-8">
            {isLoading ? <Spinner size="lg" /> : (
              <Button variant="outline" onClick={() => void mutate()}>Retry</Button>
            )}
          </div>
        </div>
      </AppShell>
    )
  }

  return (
    <AppShell title={`Run ${id}`}>
      <div className="flex h-full min-h-0 w-full flex-col bg-[color:var(--g-canvas)]" data-composition="operate">
        <GravitrePageHeader
          className="shrink-0"
          eyebrow="Outcome"
          title={outcomeHeadline ?? headerTitle}
          description="Workflow execution and business outcome verification are reported separately."
          icon={<NucleoWorkflow className="h-5 w-5" />}
          actions={runActions}
        >
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href={APP_ROUTES.activity}
              className="inline-flex min-h-11 items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground md:min-h-0"
            >
              <ArrowLeft className="h-4 w-4" />
              Back to activity
            </Link>
            <span className="text-border">·</span>
            <code className="font-mono text-xs text-muted-foreground">{id}</code>
            <StatusBadge variant={statusVariants[run.status] ?? "error"} dot>
              {run.status.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())}
            </StatusBadge>
            {["production", "staging"].includes(run.environment) ? <EnvironmentBadge environment={run.environment === "production" ? "production" : "staging"} /> : <span className="text-xs text-muted-foreground">Environment not reported</span>}
            <span className="text-xs text-muted-foreground">{headerTitle}</span>
          </div>
        </GravitrePageHeader>

        <div className="flex min-h-0 flex-1 flex-col gap-[var(--np-kpi-gap)] overflow-auto px-[var(--np-page-pad-sm)] py-3 sm:px-[var(--np-page-pad)] sm:py-3.5">
          {canInterrupt && !isAdmin && (
            <div className="flex items-center gap-2 rounded-[var(--np-radius-lg)] border border-warning/30 bg-warning/10 px-4 py-3 text-sm text-warning">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Pause and cancel require admin access.
            </div>
          )}

          <section data-review-surface="run-outcome" className="space-y-2 border-b border-divide pb-4">
            <p className={TYPE.eyebrow}>Evidence</p>
            <p className={cn(TYPE.meta)}>{headerDescription}</p>
            <dl className="mt-3 grid grid-cols-[minmax(0,7rem)_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm">
              {(
                [
                  ["Run status", run.status.replace(/_/g, " ")],
                  ["Systems", recordedSystems.length ? recordedSystems.join(", ") : null],
                  ["Actions", recordedActions.length ? recordedActions.join(" → ") : null],
                  ["Output", recordedOutput ?? null],
                  [
                    "Recoveries",
                    compensationSummary
                      ? `${compensationSummary.compensated} compensated · ${compensationSummary.failed} failed`
                      : null,
                  ],
                ] as Array<[string, string | null]>
              ).map(([label, value]) => (
                <div key={label} className="contents">
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd
                    className={cn(
                      "min-w-0 text-pretty first-letter:uppercase",
                      value ? "text-foreground" : "text-muted-foreground/70",
                    )}
                  >
                    {value ?? "None recorded"}
                  </dd>
                </div>
              ))}
            </dl>
          </section>

          {businessOutcomeError && (
            <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-destructive">
              <span>Could not refresh outcome evidence. Verification status is unavailable.</span>
              <Button
                variant="ghost"
                size="sm"
                className="h-7"
                disabled={isValidatingBusinessOutcome}
                onClick={() => void refreshOutcome().catch(() => undefined)}
              >
                Retry outcome evidence
              </Button>
            </div>
          )}

          {durableEffects.length > 0 && (
            <section aria-label="Independently verified business effects" className="space-y-2">
              <p className={TYPE.eyebrow}>Independently verified business effects</p>
              <p className={TYPE.meta}>These are measured effects, not a verdict on the whole workflow.</p>
              <ul className="space-y-1">
                {durableEffects.map((effect) => (
                  <li key={effect.outcomeId} className={TYPE.meta}>
                    {effect.result === "success" ? "Measured target met" : "Measured target not met"}
                    {" · "}<time dateTime={effect.verifiedAt}>{new Date(effect.verifiedAt).toLocaleString()}</time>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {displayedOutcome ? (
            <section aria-label="Core outcome projection" className="space-y-2">
              <p className={TYPE.eyebrow}>Core outcome projection</p>
              <p className={TYPE.meta}>This summary reflects the workflow run. It is not independent verification of the outcome.</p>
              <BusinessOutcomeView outcome={displayedOutcome} density="timeline" />
              {projectionExport === null ? (
                <p className={TYPE.meta}>Export unavailable: the source summary reports verification without an independent record.</p>
              ) : (
                <Button
                  size="sm"
                  variant="outline"
                  className="h-8"
                  onClick={async () => {
                    try {
                      if (!scope.isCurrent?.()) return
                      await navigator.clipboard.writeText(projectionExport)
                      if (!scope.isCurrent?.()) return
                      toast.success("Core outcome projection copied")
                    } catch (err) {
                      if (!scope.isCurrent?.()) return
                      toast.error("Export failed", {
                        description: err instanceof Error ? err.message : "Please try again.",
                      })
                    }
                  }}
                >
                  Copy projection export
                </Button>
              )}
            </section>
          ) : (
            <p className={TYPE.meta}>
              {outcomeLoading ? "Loading Core outcome projection…" : "No Core outcome projection available for this run."}
            </p>
          )}

          {run.stepsTotal > 0 ? (
            <GravitreSurface className="p-4" padded={false}>
              <div className="mb-2 flex items-center justify-between gap-3 text-xs text-muted-foreground">
                <span>
                  {progress.label}
                </span>
                <span className="font-mono text-foreground">
                  {run.stepsCompleted}/{run.stepsTotal} steps
                </span>
              </div>
              <div
                className="h-2 overflow-hidden rounded-full bg-[color:var(--g-surface-2)]"
                role="progressbar"
                aria-label="Execution step progress, not outcome verification"
                aria-valuemin={0}
                aria-valuemax={run.stepsTotal}
                aria-valuenow={Math.min(run.stepsCompleted, run.stepsTotal)}
              >
                <div
                  className={cn(
                    "h-full rounded-full transition-all motion-reduce:transition-none",
                    progress.tone === "failed" && "bg-[color:var(--status-failed)]",
                    progress.tone === "warning" && "bg-warning",
                    progress.tone === "active" && "bg-[color:var(--status-running)]",
                    progress.tone === "neutral" && "bg-muted-foreground",
                  )}
                  style={{
                    width: `${Math.min(
                      100,
                      Math.round((run.stepsCompleted / Math.max(run.stepsTotal, 1)) * 100),
                    )}%`,
                  }}
                />
              </div>
              {run.status === "running" && run.stepsCompleted === 0 ? (
                <p className="mt-2 text-xs text-muted-foreground">
                  Waiting for the first step to finish. Cancellation may take effect before the next step; check the returned run status before retrying.
                </p>
              ) : null}
            </GravitreSurface>
          ) : null}

          <details>
            <summary className="g-disclosure cursor-pointer border-b border-divide py-2">
              <p className={TYPE.eyebrow}>Run metrics</p>
              <p className={cn(TYPE.meta, "mt-0.5")}>Duration and counts for this run.</p>
            </summary>
          <section className="grid grid-cols-2 gap-[var(--np-kpi-gap)] py-4 lg:grid-cols-4">
            <GravitreMetric label="Duration" value={run.duration} icon={<Clock className="h-4 w-4" />} />
            <GravitreMetric
              label="Records processed"
              value={run.recordsProcessed?.toLocaleString() ?? "Not reported"}
              icon={<CheckCircle className="h-4 w-4" />}
            />
            <GravitreMetric
              label="Steps completed"
              value={`${run.stepsCompleted} / ${run.stepsTotal}`}
              icon={<Play className="h-4 w-4" />}
            />
            <GravitreMetric label="Started" value={run.startedAt} icon={<Clock className="h-4 w-4" />} />
          </section>
          </details>

          <GravitreSurface className="p-4" padded={false}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-foreground">Completed work</h2>
                <p className="mt-1 text-xs text-muted-foreground">
                  What landed in connected tools (Apollo, HubSpot, Outlook, Ads, Analytics, etc.) —
                  not just whether the run finished. Open each item in the source system when a link
                  is available.
                </p>
              </div>
              {run.conversationId ? (
                <Button asChild size="sm" variant="outline" className="h-8">
                  <Link href={`/ai?c=${encodeURIComponent(run.conversationId)}`}>
                    Open conversation
                  </Link>
                </Button>
              ) : null}
            </div>
            {run.isChatOrchestration && run.goal ? (
              <p className="mb-3 text-sm text-foreground">
                <span className="text-muted-foreground">Goal: </span>
                {run.goal}
              </p>
            ) : null}
            {steps.length === 0 ? (
              <div className="flex flex-col items-center py-2 text-center">
              <Illustration name="moment-focus-time" width={140} className="mx-auto mb-3" />
              <p className="max-w-xl text-sm text-muted-foreground">
                No step outputs recorded yet. If this run shows completed with empty work, the tools
                may not have written durable records — check connector connection and approval queue.
              </p>
              </div>
            ) : (
              <ol className="space-y-2">
                {steps.map((step, index) => {
                  const snap = step.outputSnapshot || {}
                  const summary =
                    typeof snap.summary === "string"
                      ? snap.summary
                      : typeof snap.message === "string"
                        ? snap.message
                        : step.errorMessage || null
                  const external =
                    typeof snap.external_url === "string"
                      ? snap.external_url
                      : typeof snap.result_url === "string" &&
                          String(snap.result_url).startsWith("http")
                        ? String(snap.result_url)
                        : null
                  const effect =
                    typeof snap.outcome_effect === "string" ? snap.outcome_effect : null
                  const alreadyExisted = snap.already_existed === true
                  const action =
                    typeof snap.invoke_action === "string"
                      ? snap.invoke_action
                      : typeof snap.action === "string"
                        ? snap.action
                        : null
                  const portalOk =
                    !external ||
                    !external.includes("app.hubspot.com") ||
                    /^https:\/\/app\.hubspot\.com\/contacts\/\d+\//.test(external)
                  const honesty =
                    alreadyExisted || effect === "already_existed"
                      ? "Existing record — no new create proven"
                      : effect === "unknown"
                        ? "Write returned without durable proof"
                        : effect === "noop"
                          ? "No-op — vendor reported no change"
                          : effect === "accepted_async"
                            ? "Accepted asynchronously — completion not proven"
                            : null
                  return (
                    <li
                      key={step.id}
                      className="flex flex-wrap items-start justify-between gap-2 rounded-[var(--np-radius-md)] border border-divide bg-[color:var(--g-surface-2)] px-3 py-2 text-sm"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="font-medium text-foreground">
                          {index + 1}. {step.name}
                          <span className="ml-2 text-xs font-normal capitalize text-muted-foreground">
                            {step.status.replace(/_/g, " ")}
                          </span>
                        </p>
                        {action ? (
                          <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                            {action}
                          </p>
                        ) : null}
                        {summary ? (
                          <p className="mt-0.5 whitespace-pre-wrap text-xs text-muted-foreground">
                            {summary}
                          </p>
                        ) : null}
                        {honesty ? (
                          <p className="mt-1 text-[11px] font-medium text-warning">{honesty}</p>
                        ) : null}
                      </div>
                      {external && portalOk ? (
                        <Button asChild size="sm" variant="outline" className="h-7 shrink-0 text-xs">
                          <a href={external} target="_blank" rel="noopener noreferrer">
                            Open in source
                          </a>
                        </Button>
                      ) : null}
                    </li>
                  )
                })}
              </ol>
            )}
          </GravitreSurface>

          {runErrorSummary ? (
            <div className="flex items-center gap-4 rounded-[var(--np-radius-lg)] border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              <Illustration name="moment-error" width={120} className="hidden shrink-0 sm:block" />
              <div className="min-w-0">
                <p className="font-medium">{runErrorSummary.title}</p>
                {runErrorSummary.fix ? (
                  <p className="mt-2 text-xs text-destructive/90">{runErrorSummary.fix}</p>
                ) : null}
              </div>
            </div>
          ) : null}

          {canResumePaused && (
            <div className="rounded-[var(--np-radius-lg)] border border-warning/30 bg-warning/10 p-4">
              <div className="mb-3 flex items-center gap-2">
                <Pause className="h-4 w-4 text-warning" />
                <h2 className="text-sm font-semibold text-foreground">Run paused</h2>
              </div>
              <p className="mb-4 text-sm text-muted-foreground">
                This run was paused by an operator. Resume to continue from the saved checkpoint.
              </p>
              <Button
                size="sm"
                className="h-8 gap-2"
                disabled={!isAdmin || isResuming}
                onClick={handleResumePaused}
              >
                {isResuming ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Play className="h-3.5 w-3.5" />
                )}
                Resume run
              </Button>
            </div>
          )}

          {(canResolveGraphApproval || canResolveExecuteApproval) && (
            <div className="rounded-[var(--np-radius-lg)] border border-warning/30 bg-warning/10 p-4">
              <div className="mb-3 flex items-center gap-2">
                <PulseDot tone="approval" size="md" label="Approval required" />
                <h2 className="text-sm font-semibold text-foreground">
                  {canResolveGraphApproval
                    ? "In-graph approval required"
                    : "Execute approval required"}
                </h2>
              </div>
              <p className="mb-4 text-sm text-muted-foreground">
                {canResolveGraphApproval
                  ? approvalBatch
                    ? "Review each deliverable below. Approved items continue; rejected items can re-enter upstream agents."
                    : approvalMode === "single"
                      ? "This run paused at an approval node in the workflow graph. Approve to continue execution or reject to stop."
                      : "Checking how this run must be approved."
                  : "This run is waiting for admin approval before it can execute."}
              </p>
              {decisionUnconfirmed ? (
                <p
                  ref={unconfirmedNoticeRef}
                  tabIndex={-1}
                  role="status"
                  className="mb-4 flex items-start gap-2 text-sm font-medium text-foreground"
                >
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
                  {UNCONFIRMED_DECISION_NOTICE}
                </p>
              ) : null}
              {approvalBatch ? (
                <ApprovalBatchPanel
                  batch={approvalBatch}
                  disabled={!isAdmin || authLoading || decisionUnconfirmed}
                  isSubmitting={isResolvingApproval}
                  onSubmit={handleBatchApproval}
                />
              ) : null}
              {canResolveGraphApproval && approvalMode === "unavailable" && (
                <div role="alert" className="flex items-center gap-2 text-sm text-destructive">
                  Approval actions are unavailable until the details load.
                  <Button size="sm" variant="ghost" onClick={() => void mutateApprovalBatch().catch(() => undefined)}>
                    Retry approval details
                  </Button>
                </div>
              )}
              {(canResolveExecuteApproval || approvalMode === "single") && (
                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    className="h-8 gap-2"
                    disabled={!isAdmin || authLoading || isResolvingApproval || decisionUnconfirmed}
                    onClick={() =>
                      canResolveGraphApproval
                        ? handleGraphApproval("approved")
                        : handleExecuteApproval("approved")
                    }
                  >
                    {isResolvingApproval ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <CheckCircle className="h-3.5 w-3.5" />
                    )}
                    Approve
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-8 gap-2"
                    disabled={!isAdmin || authLoading || isResolvingApproval || decisionUnconfirmed}
                    onClick={() =>
                      canResolveGraphApproval
                        ? handleGraphApproval("rejected")
                        : handleExecuteApproval("rejected")
                    }
                  >
                    <XCircle className="h-3.5 w-3.5" />
                    Reject
                  </Button>
                </div>
              )}
            </div>
          )}

          <details
            open={traceOpen}
            onToggle={(event) => setTraceOpen((event.target as HTMLDetailsElement).open)}
            data-review-surface="run-trace"
          >
            <summary className="g-disclosure cursor-pointer border-b border-divide py-2">
              <p className={TYPE.eyebrow}>Trace</p>
              <p className={cn(TYPE.meta, "mt-0.5")}>
                Drill-down into this run’s recorded steps. No invented waterfall.
              </p>
            </summary>
            <div className="space-y-4 pt-4">
          <GravitreSurface padded={false}>
            <div className="border-b border-divide p-4">
              <h2 className="text-sm font-semibold text-foreground">Execution flow</h2>
              <p className="mt-0.5 text-xs text-muted-foreground">
                Steps in execution order with status
              </p>
            </div>
            <div className="p-4">
              {steps.length === 0 ? (
                <p className="text-sm text-muted-foreground">No steps recorded yet.</p>
              ) : (
                <div className="flex items-center gap-2 overflow-x-auto pb-2" data-creative-grammar="1">
                  {steps.map((step, index) => {
                    const StatusIcon = stepStatusIcons[step.status]
                    const grammarKey = grammarToneForStepStatus(step.status)
                    return (
                      <div key={step.id} className="flex items-center gap-2">
                        <div
                          className={cn(
                            "flex items-center gap-2 rounded-[var(--np-radius-md)] border bg-[color:var(--g-surface-2)] px-3 py-2",
                            grammarKey === "failed" && "border-destructive/50",
                            grammarKey === "waiting" && "border-warning/50",
                            ["completed", "approved", "verified"].includes(grammarKey) && "border-[color:var(--g-brand-border)]",
                            grammarKey === "running" && "border-info/40",
                            grammarKey === "pending" && "border-divide",
                          )}
                          data-grammar-tone={grammarKey}
                        >
                          <StatusIcon className={`h-3.5 w-3.5 ${stepStatusColors[step.status]}`} />
                          <span className="whitespace-nowrap text-xs font-medium text-foreground">
                            {step.name}
                          </span>
                          {grammarKey === "waiting" ? (
                            <EvidenceChip label="Needs approval" tone="waiting" />
                          ) : grammarKey === "verified" ? (
                            <EvidenceChip label="Verified" tone="evidence" />
                          ) : grammarKey === "failed" ? (
                            <EvidenceChip label="Failed" tone="error" />
                          ) : (
                            <span className="rounded-[var(--np-radius-md)] bg-[color:var(--g-surface-1)] px-1.5 py-0.5 text-[10px] text-muted-foreground">
                              {step.status}
                            </span>
                          )}
                        </div>
                        {index < steps.length - 1 && (
                          <div
                            className={cn(
                              "h-px w-4 shrink-0",
                              grammarKey === "verified"
                                ? "bg-[color:var(--g-brand)]"
                                : "bg-[color:var(--g-border-default)]",
                            )}
                          />
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          </GravitreSurface>

          <RunObservabilityConsole runId={id} />

          <GravitreSurface padded={false}>
            <div className="border-b border-divide p-4">
              <h2 className="text-sm font-semibold text-foreground">Execution timeline</h2>
              <p className="mt-0.5 text-xs text-muted-foreground">
                Full step trace with payloads, logs, and connector details. Expand steps for raw
                data.
              </p>
            </div>
            <ExecutionTimeline
              steps={steps}
              onRetryStep={canRetryStep ? handleRetryStep : undefined}
              isRetrying={isRetryingStep}
            />
          </GravitreSurface>
            </div>
          </details>

          {canCompensate && (
            <GravitreSurface padded={false}>
              <div className="border-b border-divide px-4 py-3">
                <div className="flex items-center gap-2">
                  <RotateCcw className="h-4 w-4 text-muted-foreground" />
                  <h2 className="text-sm font-semibold text-foreground">Compensation</h2>
                </div>
              </div>
              <div className="p-4">
                <p className="mb-4 text-sm text-muted-foreground">
                  Run compensating actions for side effects recorded during this failed run.
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  className="h-8 gap-2"
                  onClick={handleCompensate}
                  disabled={!isAdmin || isCompensating}
                >
                  {isCompensating ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RotateCcw className="h-3.5 w-3.5" />
                  )}
                  {isAdmin ? "Run compensation" : "Compensation (Admin only)"}
                </Button>
                {compensationSummary && (
                  <div className="mt-4 rounded-[var(--np-radius-md)] border border-divide bg-[color:var(--g-surface-2)] p-3 text-sm">
                    <p className="mb-2 font-medium text-foreground">
                      {compensationSummary.compensated} compensated · {compensationSummary.failed}{" "}
                      failed · {compensationSummary.skipped} skipped
                    </p>
                    {compensationSummary.results.length > 0 && (
                      <ul className="space-y-1 font-mono text-xs text-muted-foreground">
                        {compensationSummary.results.map((result) => (
                          <li key={result.recordId}>
                            {result.action}: {result.status}
                            {result.error ? ` — ${result.error}` : ""}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>
            </GravitreSurface>
          )}

          <GravitreSurface padded={false}>
            <div className="border-b border-divide px-4 py-3">
              <div className="flex items-center gap-2">
                <RotateCcw className="h-4 w-4 text-muted-foreground" />
                <h2 className="text-sm font-semibold text-foreground">Rollback</h2>
              </div>
            </div>
            <div className="p-4">
              <div className="mb-4 flex items-start gap-2 rounded-[var(--np-radius-md)] border border-warning/20 bg-warning/10 px-3 py-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
                <p className="text-xs text-warning">
                  Rollback requests a separate execution that may require approval. Check its outcome before assuming changes were reversed.
                </p>
              </div>

              {rollbackError && (
                <div className="mb-4 flex items-center gap-2 text-sm text-destructive">
                  <AlertCircle className="h-4 w-4" />
                  {rollbackError}
                </div>
              )}

              {rollbackReceipt ? (
                <div role="status" className="space-y-2 text-sm text-muted-foreground">
                  {rollbackReceipt.href ? (
                    <>
                      <p>Rollback requested. Track approval, execution, and verification in the rollback run.</p>
                      <Link href={rollbackReceipt.href} className="font-medium text-foreground underline">
                        Open rollback run
                      </Link>
                    </>
                  ) : (
                    <p>The rollback response did not identify a separate run. Check Activity before requesting another rollback.</p>
                  )}
                </div>
              ) : !showRollbackConfirm ? (
                <Button
                  variant="outline"
                  size="sm"
                  className="h-8 gap-2"
                  onClick={handleRequestRollback}
                  disabled={!isAdmin}
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  {isAdmin ? "Request rollback" : "Rollback (Admin only)"}
                </Button>
              ) : (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm text-muted-foreground">
                    Are you sure you want to rollback this run?
                  </span>
                  <Button
                    variant="destructive"
                    size="sm"
                    className="h-8"
                    onClick={handleConfirmRollback}
                    disabled={isRollingBack}
                  >
                    {isRollingBack ? (
                      <>
                        <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" />
                        Rolling back...
                      </>
                    ) : (
                      "Confirm"
                    )}
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-8"
                    onClick={handleCancelRollback}
                    disabled={isRollingBack}
                  >
                    Dismiss
                  </Button>
                </div>
              )}
            </div>
          </GravitreSurface>
        </div>
      </div>
    </AppShell>
  )
}
