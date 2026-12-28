"use client"

import { use, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { ProposedWritesPanel } from "@/components/runs/proposed-writes-panel"
import { proposedWritesGateClosed, readProposedWrites } from "@/lib/proposed-writes"
import { readInRunTargetConfirmation } from "@/lib/in-run-target-confirmation"
import { reportedCount } from "@/lib/workflow-evidence"
import useSWR from "swr"
import Link from "next/link"
import { toast } from "@/components/agents/overlays/toast"
import { approvalDecisionReceipt } from "@/lib/approvals/approval-receipt"
import { UNCONFIRMED_DECISION_NOTICE, useUnconfirmedDecisions } from "@/lib/approvals/unconfirmed-decisions"
import { AppShell } from "@/components/gravitre/app-shell"
import { PulseDot } from "@/components/gravitre/visual"
import { GravitreSurface } from "@/components/gravitre/nodus-product"
import { WsPage } from "@/components/workspace/ws-page"
import { ActivityArt, ApprovalsArt, HeroArt } from "@/components/agents/art/agents-art"
import { AskGravitreSummonButton } from "@/components/intelligence/ask-gravitre-summon-button"
import { DataFreshness } from "@/components/gravitre/data-freshness"
import { Illustration } from "@/components/gravitre/illustration"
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
  ChevronRight,
  CircleDashed,
  Copy,
  ExternalLink,
  ShieldCheck,
  History,
} from "lucide-react"
import { ACCESS_REMOVED_MESSAGE, isMembershipDenied } from "@/lib/api-error-message"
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
  collectRunSystems,
  lastCompletedStepSummary,
  runDetailRefreshInterval,
  isPlaceholderTitle,
  runOutcomeHeadline,
  rollbackRunReceipt,
  compensationForContext,
  graphApprovalMode,
  recoveryRunHref,
  canRunAgain,
  runRecoveryReceipt,
  runProgressPresentation,
  refreshRunEvidence,
} from "@/lib/runs/run-outcome-display"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Textarea } from "@/components/ui/textarea"
import { changeNeverStarted, everyStepRecorded, runChange } from "@/lib/planned-change"
import {
  isApprovalWait,
  noOutcomeDetail,
  outcomeCheck,
  runArtKind,
  runDidWork,
  runExecutionLead,
  runReachedOutcome,
  runStatusLabel,
  runStatusTone,
} from "@/lib/runs/run-outcome-story"
import { EvidenceChip, grammarToneForStepStatus } from "@/components/gravitre/creative-grammar"
import type { ApprovalBatchView, RunCompensationSummary, RunDetailResponse, RunStatus } from "@/types/api"
import { INTERRUPTED_ATTEMPT_LABEL, interruptedAttemptNote, isInterruptedAttempt, supersededByOf } from "@/lib/runs/step-attempt"
import "@/components/workspace/ops-v4.css"
import "@/components/workspace/automate-v1.css"
import "@/components/runs/run-outcome.css"

/** Core's refusal once a membership has ended. */
const ACCESS_LOST = /no longer have access/i
/** The pressed button is gone, so focus goes to what replaced it. */
const accessLostRef = (node: HTMLElement | null) => { node?.focus() }

/** Who started the run, by name. An account id means nothing to a person, so it's never shown. */
function startedBy(run: Pick<RunView, "triggeredBy" | "triggeredByName">, viewerId: string): string {
  if (run.triggeredBy === viewerId) return "Started by you"
  if (run.triggeredByName) return `Started by ${run.triggeredByName}`
  return /^[0-9a-f-]{36}$/i.test(run.triggeredBy) ? "Started by a teammate" : `Triggered by ${run.triggeredBy}`
}

/** The element that says why Approve is unavailable while the exact writes aren't shown. */
const WRITES_GATE_REASON_ID = "proposed-writes-gate-reason"

type StepStatus = ExecutionStepView["status"]

interface RunView {
  /** Core's in-run approval context (run parameters), read for the writes the gate seals. */
  approvalContext?: unknown
  /** The exact change this run was built to make, in words. */
  plannedChange?: string | null
  /** The run stopped before that change was attempted. */
  changeNotStarted?: boolean
  /** False when a planned step has no record, so it may still be waiting to run. */
  everyStepRecorded?: boolean
  goalId?: string
  triggeredByName?: string | null
  rejection?: NonNullable<RunDetailResponse["run"]["rejection"]>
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
  /** Started by a Goal: a new one starts from the Goal, not from a copy of this run. */
  fromGoal?: boolean
  /** Core's answer on whether this person may approve the waiting run. Left out when it isn't known. */
  viewerCanApprove?: boolean
  planChanged?: boolean
  /** A Goal run for which Core couldn't say whether this person may approve it. */
  approverUnknown?: boolean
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
      // Core keeps an interrupted attempt's stored status as "running"; its optional disposition says it's history.
      status: isInterruptedAttempt(step) ? ("interrupted" as const) : normalizeStepStatus(step.status),
      supersededBy: supersededByOf(step),
      duration,
      startedAt: formatTimestamp(started),
      logs: logs.length > 0 ? logs : undefined,
      errorMessage: step.errorMessage,
      inputSnapshot: step.inputSnapshot ?? null,
      outputSnapshot: step.outputSnapshot ?? null,
      isRetryable: step.isRetryable,
      // Same as Core's own check: sent, or cut off, without saying whether it took effect.
      unconfirmed: step.errorCode === "outcome_uncertain" || (step.errorCode === "interrupted" && step.isRetryable !== true),
    }
  })

  // An interrupted attempt is history, replaced by a later attempt of the same step: it isn't a step of its own.
  const countedSteps = steps.filter((s) => s.status !== "interrupted")
  const stepsCompleted = countedSteps.filter((s) => s.status === "completed" || s.status === "skipped").length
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
      stepsTotal: countedSteps.length,
      errorMessage: String(rawRun.errorMessage ?? rawRun.error ?? rawRun.error_message ?? "") || undefined,
      startedAt: formatTimestamp(rawRun.startedAt ?? rawRun.started_at ?? rawRun.created_at),
      isChatOrchestration,
      goal,
      conversationId,
      approvalContext: parameters.approval_context,
      fromGoal: Boolean(parameters._core_objective_environment),
      goalId: parameters._core_objective_environment
        ? String((parameters.play as { objective_id?: string } | undefined)?.objective_id ?? "") || undefined
        : undefined,
      plannedChange: runChange(definition),
      changeNotStarted: changeNeverStarted(definition, steps),
      everyStepRecorded: everyStepRecorded(definition, countedSteps.map((s) => s.name)),
      triggeredByName: rawRun.triggeredByName ?? null,
      rejection: rawRun.rejection ?? undefined,
      viewerCanApprove: rawRun.viewerCanApprove ?? undefined,
      planChanged: rawRun.planChanged === true,
      approverUnknown: rawRun.viewerCanApprove == null && Boolean(parameters._core_objective_environment),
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
  interrupted: History,
}

const stepStatusColors: Record<StepStatus, string> = {
  completed: "text-success",
  running: "text-info",
  failed: "text-destructive",
  pending: "text-warning",
  skipped: "text-muted-foreground",
  awaiting_approval: "text-warning",
  interrupted: "text-muted-foreground",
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
  const traceRef = useRef<HTMLDetailsElement | null>(null)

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
  // After a decision made here, the approval card goes away and takes keyboard focus with it. Put focus on
  // the page title then, so a keyboard or screen-reader user keeps their place and hears the new state.
  const titleRef = useRef<HTMLHeadingElement | null>(null)
  const decidedHereRef = useRef(false)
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
  const accessRemoved = error instanceof Error && isMembershipDenied(error.message)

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
  // Core says this person can't approve it, for example because they asked for it. Reject stays available.
  // Out of date is the same for everyone: an approval can no longer start this run, and only rejecting it helps.
  const approverElsewhere = run.viewerCanApprove === false || Boolean(run.planChanged)
  /** Core's own words once it says this person was removed: nothing on this page can be decided after that. */
  const [accessLost, setAccessLost] = useState<string | null>(null)
  const canResolveGraphApproval = run.status === "awaiting_approval" && isAdmin && !accessLost
  const canResolveExecuteApproval = run.status === "pending_approval" && isAdmin && !accessLost

  const { data: approvalBatchData, error: approvalBatchError, mutate: mutateApprovalBatch } = useSWR<{ batch: ApprovalBatchView | null }>(
    data && canResolveGraphApproval ? [`/api/workflows/runs/${id}/approval-batch`, identity.key] as const : null,
    ([url]: readonly [string, string]) => fetcher(url, { workspaceScope: scope }),
    { refreshInterval: canResolveGraphApproval ? 2000 : 0, keepPreviousData: false },
  )
  const approvalMode = graphApprovalMode(id, approvalBatchData, Boolean(approvalBatchError))
  // F1b option a: the approver sees each exact write before Approve can be used.
  const proposedWrites = readProposedWrites(run.approvalContext)
  const [shownWritesKey, setShownWritesKey] = useState<string | null>(null)
  const targetOffer = readInRunTargetConfirmation(run.approvalContext)
  const [confirmedTargetKey, setConfirmedTargetKey] = useState<string | null>(null)
  const targetKey = targetOffer.state === "ready" ? JSON.stringify([identity.key, id, targetOffer.key]) : null
  const targetGateClosed = canResolveGraphApproval && targetOffer.state !== "none" &&
    (targetOffer.state !== "ready" || confirmedTargetKey !== targetKey)
  const writesGateClosed = canResolveGraphApproval && proposedWritesGateClosed(proposedWrites, shownWritesKey)
  const approvalBatch = approvalMode === "batch" ? approvalBatchData?.batch : null
  const canRetry = Boolean(data && !error && isAdmin && !authLoading && run.workflowId && !run.fromGoal && canRunAgain(run.status))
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
  // Before any step ran there is nothing the run can have reported.
  const didWork = runDidWork(run.status, steps)
  // The run ended before its change was attempted: there is no result to report and nothing to undo.
  const stoppedBeforeChange = Boolean(run.changeNotStarted) && ["failed", "cancelled", "rejected"].includes(run.status)
  const displayedOutcome = businessOutcome && didWork && !stoppedBeforeChange ? presentRunOutcomeProjection(businessOutcome) : undefined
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
      // The button may be gone now; if so, focus goes to the new result.
      decidedHereRef.current = true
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

  const handleGraphApproval = async (decision: "approved" | "rejected", comment?: string) => {
    if (!canActInCurrentScope() || !canResolveGraphApproval || authLoading || approvalMode !== "single") return
    // Backstop for the button: never approve writes that weren't shown in full.
    if (decision === "approved" && (writesGateClosed || targetGateClosed)) return
    if (unconfirmedDecisions.has(id)) return
    if (mutationLock.current) return
    mutationLock.current = true
    setIsResolvingApproval(true)
    // Before the request: the page's own refresh can show the run past approval before Core's answer arrives.
    decidedHereRef.current = true
    try {
      const result = await workflowsApi.resumeRun(id, {
        decision,
        ...(comment ? { comment } : {}),
        ...(decision === "approved" && targetOffer.state === "ready" ? { targetConfirmation: targetOffer.selection } : {}),
      }, scope)
      if (!canActInCurrentScope()) return
      showApprovalReceipt(result)
      await Promise.allSettled([mutate(), mutateApprovalBatch()])
    } catch (err) {
      if (!canActInCurrentScope()) return
      if (unconfirmedDecisions.hold(id, err)) return
      // Core refused: no decision was made here. (A held, unconfirmed decision keeps the mark.)
      decidedHereRef.current = false
      if (err instanceof Error && ACCESS_LOST.test(err.message)) {
        setAccessLost(err.message)
        void mutate().catch(() => undefined)
        return
      }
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
    if ((writesGateClosed || targetGateClosed) && decisions.some((entry) => entry.decision === "approved")) return
    if (unconfirmedDecisions.has(id)) return
    if (mutationLock.current) return
    mutationLock.current = true
    setIsResolvingApproval(true)
    decidedHereRef.current = true
    try {
      const result = await workflowsApi.decideApprovalBatch(id, {
        batchId: approvalBatch.batchId,
        decisions: decisions.map((entry) => ({
          itemKey: entry.itemKey,
          decision: entry.decision,
          comment: entry.comment,
        })),
        resume: true,
        ...(targetOffer.state === "ready" && !targetGateClosed && decisions.every(entry => entry.decision === "approved")
          ? { targetConfirmation: targetOffer.selection } : {}),
      }, scope)
      if (!canActInCurrentScope()) return
      showApprovalReceipt(result)
      await Promise.allSettled([mutate(), mutateApprovalBatch()])
    } catch (err) {
      if (!canActInCurrentScope()) return
      if (unconfirmedDecisions.hold(id, err)) return
      // Core refused: no decision was made here. (A held, unconfirmed decision keeps the mark.)
      decidedHereRef.current = false
      if (err instanceof Error && ACCESS_LOST.test(err.message)) {
        setAccessLost(err.message)
        void mutate().catch(() => undefined)
        return
      }
      toast.error("Could not submit batch approval", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
    } finally {
      mutationLock.current = false
      setIsResolvingApproval(false)
    }
  }

  const handleExecuteApproval = async (decision: "approved" | "rejected", comment?: string) => {
    if (!canActInCurrentScope() || !canResolveExecuteApproval || unconfirmedDecisions.has(id)) return
    if (!isAdmin) {
      toast.error("Admin access required to approve execute runs")
      return
    }
    if (mutationLock.current) return
    mutationLock.current = true
    setIsResolvingApproval(true)
    decidedHereRef.current = true
    try {
      const result = decision === "approved"
        ? await approvalsApi.approve(id, undefined, scope)
        : await approvalsApi.reject(id, comment ? { comment } : undefined, scope)
      if (!canActInCurrentScope()) return
      showApprovalReceipt(result)
      await Promise.allSettled([mutate()])
    } catch (err) {
      if (!canActInCurrentScope()) return
      if (unconfirmedDecisions.hold(id, err)) return
      // Core refused: no decision was made here. (A held, unconfirmed decision keeps the mark.)
      decidedHereRef.current = false
      if (err instanceof Error && ACCESS_LOST.test(err.message)) {
        setAccessLost(err.message)
        void mutate().catch(() => undefined)
        return
      }
      toast.error("Approval action failed", {
        description: err instanceof Error ? err.message : "Please try again.",
      })
      // The refusal may mean this person can no longer see the run either. Read it again now.
      void mutate().catch(() => undefined)
    } finally {
      mutationLock.current = false
      setIsResolvingApproval(false)
    }
  }

  // The same question the Approvals page asks: a rejection ends the run, so it takes a reason and a second step.
  const [rejectOpen, setRejectOpen] = useState(false)
  const [rejectReason, setRejectReason] = useState("")
  const confirmReject = () => {
    const reason = rejectReason.trim()
    if (!reason) return
    setRejectOpen(false)
    void (canResolveGraphApproval ? handleGraphApproval("rejected", reason) : handleExecuteApproval("rejected", reason))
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
  const headline = outcomeHeadline ?? headerTitle
  // The workflow name is only worth repeating when the headline is an outcome, not the workflow itself.
  const showWorkflowName = headline.trim().toLowerCase() !== headerTitle.trim().toLowerCase()

  const statusTone = runStatusTone(run.status)
  const storySteps = steps.map((step) => ({ name: step.name, status: step.status }))
  const changeUnconfirmed = run.status === "verification_inconclusive" || steps.some((step) => step.unconfirmed)
  // Finishing a partly completed run repeats only what failed. A fresh run would make the finished changes again.
  // Offered only when it's the last step and everything else finished, so nothing else runs with it.
  const recorded = steps.filter((step) => step.status !== "interrupted")
  const partly = run.status === "partial_success"
  const stepToFinish = partly && !changeUnconfirmed && recorded.at(-1)?.status === "failed" &&
    recorded.slice(0, -1).every((step) => step.status === "completed") &&
    run.everyStepRecorded ? recorded.at(-1) : undefined
  const check = outcomeCheck({
    loading: outcomeLoading,
    error: Boolean(businessOutcomeError),
    effects: durableEffects,
    hasProjection: Boolean(displayedOutcome),
    unconfirmed: changeUnconfirmed,
    onGoal: Boolean(run.goalId),
  })
  const heroLead = [
    runExecutionLead(run.status, storySteps),
    runReachedOutcome(run.status) || durableEffects.length > 0 || displayedOutcome ? check.sentence : "",
  ].filter(Boolean).join(" ")
  const artKind = runArtKind(run.status)
  const awaitingStep = steps.find((step) => step.status === "awaiting_approval")
  const approvalWaiting = isApprovalWait(run.status)
  // After every render, not only when the waiting state changes: the decision controls can go before the
  // run's status does (the approval check fails once Core has the decision), and focus went with them.
  useEffect(() => {
    if (!decidedHereRef.current) return
    // Only when focus was dropped (the focused button is gone); never take it from somewhere the person moved to.
    const active = document.activeElement
    if (!active || active === document.body) {
      decidedHereRef.current = false
      titleRef.current?.focus()
    } else if (!approvalWaiting) {
      decidedHereRef.current = false
    }
  })
  // Display counts only steps that actually ran; skipped steps are called out on their own.
  const stepsDone = steps.filter((step) => step.status === "completed").length
  const stepsSkipped = steps.filter((step) => step.status === "skipped").length
  const progressPct = Math.min(100, Math.round((stepsDone / Math.max(run.stepsTotal, 1)) * 100))
  const checkValue = check.value !== "None reported" || runReachedOutcome(run.status)
    ? check.value
    : ["rejected", "cancelled", "failed"].includes(run.status) ? "None" : "Not yet"
  const progressTone =
    progress.tone === "failed" ? "red" : progress.tone === "warning" ? "amber" : progress.tone === "neutral" && run.status !== "completed" ? "neutral" : undefined
  const startedRelative = data?.run ? relativeStart(data.run.startedAt ?? data.run.started_at ?? data.run.created_at) : null

  const heroArt = (
    <HeroArt
      art={
        artKind === "decision-waiting" ? <ApprovalsArt waiting={1} />
          : artKind === "decision-done" ? <ApprovalsArt waiting={0} />
            : <ActivityArt failed={artKind === "timeline-failed"} open={artKind === "timeline-open"} />
      }
      status={`${runStatusLabel(run.status)} · ${stepsDone} of ${run.stepsTotal} steps done`}
      tone={statusTone === "neutral" ? undefined : statusTone}
      action={{ label: traceOpen ? "Hide trace" : "Open trace", onClick: () => openTrace(!traceOpen) }}
    />
  )

  function openTrace(open: boolean) {
    setTraceOpen(open)
    if (open) requestAnimationFrame(() => traceRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }))
  }

  const heroActions = (
    <div className="ov-actions">
      {canResumePaused && (
        <button type="button" className="ov-btn sm dark" onClick={handleResumePaused} disabled={!isAdmin || isResuming}>
          {isResuming ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
          Resume
        </button>
      )}
      {canPause && (
        <button type="button" className="ov-btn sm" onClick={handlePause} disabled={!isAdmin || isPausing}>
          {isPausing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Pause className="h-4 w-4" />}
          Pause
        </button>
      )}
      {canCancel && (
        <button type="button" className="ov-btn sm" onClick={handleCancel} disabled={!isAdmin || isCancelling}>
          {isCancelling ? <Loader2 className="h-4 w-4 animate-spin" /> : <XCircle className="h-4 w-4" />}
          Cancel run
        </button>
      )}
      {canRetryStep && stepToFinish && (
        <button type="button" className="ov-btn sm" onClick={() => void handleRetryStep(stepToFinish.id)} disabled={isRetryingStep} aria-describedby="run-finish-note">
          {isRetryingStep ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
          Retry the failed step
        </button>
      )}
      {canRetry && !partly && !changeUnconfirmed && (
        <button
          type="button"
          className={cn("ov-btn sm", ["failed", "rejected", "cancelled"].includes(run.status) && "dark")}
          onClick={handleRetry}
          disabled={isRetryingStep}
        >
          {isRetryingStep ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
          Run again
        </button>
      )}
      {run.goalId ? (
        <Link className="ov-btn sm" href={`/goals/${encodeURIComponent(run.goalId)}`}>
          Open the Goal
        </Link>
      ) : null}
      {run.conversationId ? (
        <Link className="ov-btn sm" href={`/ai?c=${encodeURIComponent(run.conversationId)}`}>
          Open conversation
        </Link>
      ) : null}
      <AskGravitreSummonButton
        className="au-ask"
        label="Ask Gravitre about this run"
        prompt={`Explain run ${id} (${headerTitle}): what it did, whether its outcome was verified, and what I should do next.`}
      />
    </div>
  )

  if (!data) {
    return (
      <AppShell title={`Run ${id}`}>
        <WsPage wide={false}>
          <div className="ov-page ro-page" data-composition="operate">
            <section className="ov-panel">
              <div className="ov-band">
                <div className="ov-band-l">
                  <span className="ov-dots" aria-hidden><i /><i /><i /></span>
                  <h2>Run outcome</h2>
                </div>
                <Link href={APP_ROUTES.activity} className="ro-back">
                  <ArrowLeft className="h-4 w-4" aria-hidden />
                  Back to activity
                </Link>
              </div>
              <div className="ov-empty" aria-busy={isLoading}>
                {isLoading ? (
                  <>
                    <Spinner size="lg" />
                    <span>Loading run…</span>
                  </>
                ) : (
                  <>
                    {/* eslint-disable-next-line @next/next/no-img-element -- static library scene */}
                    <img src="/illustrations/moment-error.svg" alt="" width={160} />
                    <b>Run details are unavailable</b>
                    {accessRemoved ? (
                      // Found out by the page's own refresh: the decision buttons, and the focus on them, are gone. Trying again can't help.
                      <span role="alert" tabIndex={-1} ref={accessLostRef}>{ACCESS_REMOVED_MESSAGE} Ask a workspace owner to add you again, or switch to another workspace.</span>
                    ) : (
                      <>
                        <span>This run could not be loaded in this workspace. Check that the right workspace is selected.</span>
                        <button type="button" className="ov-btn sm" onClick={() => void mutate()}>Try again</button>
                      </>
                    )}
                  </>
                )}
              </div>
            </section>
          </div>
        </WsPage>
      </AppShell>
    )
  }

  return (
    <AppShell title={`Run ${id}`}>
      <WsPage wide={false}>
        <div className="ov-page ro-page" data-composition="operate">
          <section aria-labelledby="run-outcome-title" className="ov-hero" data-review-surface="run-outcome">
            {heroArt}
            <div className="ov-hero-copy">
              <div className="ov-hero-eb">
                <span className="ro-eb-l">
                  <Link href={APP_ROUTES.activity} className="ro-back">
                    <ArrowLeft className="h-4 w-4" aria-hidden />
                    Activity
                  </Link>
                  <span className="ov-eyebrow">Run outcome</span>
                </span>
                <DataFreshness
                  updatedAt={data ? Date.now() : null}
                  isRefreshing={isValidating || isValidatingBusinessOutcome}
                  onRefresh={() => void refreshRunEvidence(mutate, refreshOutcome)}
                />
              </div>
              <h1 id="run-outcome-title" ref={titleRef} tabIndex={-1}>{headline}</h1>
              <div className="ro-meta">
                <span className={cn("ov-pill", statusTone)}>
                  <span className="ro-dot" aria-hidden />
                  {runStatusLabel(run.status)}
                </span>
                {["production", "staging"].includes(run.environment)
                  ? <span className="au-tag">{run.environment === "production" ? "Production" : "Staging"}</span>
                  : <span className="au-tag">Environment not reported</span>}
                {showWorkflowName ? <span className="au-tag">{headerTitle}</span> : null}
                <span>{run.isChatOrchestration ? "Started from chat" : startedBy(run, identity.userId)}</span>
                <span aria-hidden>·</span>
                <code>{id}</code>
              </div>
              <p className="ov-lead">{heroLead}</p>
              {run.plannedChange ? (
                <p className="ro-change" data-testid="run-planned-change">
                  <b>{approvalWaiting ? "If approved, this run will" : stoppedBeforeChange || (!didWork && ["rejected", "cancelled"].includes(run.status)) ? "Not done. This run was asked to" : didWork ? "This run was asked to" : "This run will"}</b>{" "}
                  {run.plannedChange.charAt(0).toLowerCase() + run.plannedChange.slice(1)}.
                </p>
              ) : null}
              <div className="ov-stats">
                <div className={cn("ov-stat", progressTone === "red" ? "red" : progressTone === "amber" ? "amber" : run.status === "completed" ? "green" : undefined)}>
                  <span className="v">
                    {stepsDone}<small>/ {run.stepsTotal}</small>
                  </span>
                  <span className="k">{stepsSkipped ? `Steps done · ${stepsSkipped} skipped` : "Steps done"}</span>
                </div>
                <div className={cn("ov-stat", check.tone === "neutral" ? undefined : check.tone)}>
                  <span className="v">{checkValue}</span>
                  <span className="k">Outcome check</span>
                </div>
                <div className="ov-stat">
                  <span className="v">{run.duration === "Not reported" ? "—" : run.duration}</span>
                  <span className="k">{run.duration === "Not reported" ? "Duration not reported" : "Duration"}</span>
                </div>
                <div className="ov-stat" title={run.startedAt}>
                  <span className="v">{startedRelative ?? "—"}</span>
                  <span className="k">{startedRelative ? "Started" : "Start not reported"}</span>
                </div>
              </div>
              {heroActions}
              {canRetryStep && stepToFinish ? (
                <p id="run-finish-note" className="m">Retrying repeats only “{stepToFinish.name}”. The finished steps aren&apos;t done again.</p>
              ) : partly && !changeUnconfirmed && !run.fromGoal ? (
                <p className="m">Check what each step did below before you start this again. A new run repeats every step, including the finished ones.</p>
              ) : null}
            </div>
          </section>

          {canInterrupt && !isAdmin && !approvalWaiting && (
            <p className="ro-note" role="note">Pausing or cancelling a run needs admin access.</p>
          )}

          {approvalWaiting && (
            <section className="ov-panel ro-attn" aria-labelledby="run-approval-title">
              <div className="ov-band amber">
                <div className="ov-band-l">
                  <PulseDot tone="approval" size="md" label="Approval required" />
                  <h2 id="run-approval-title">
                    {accessLost ? "You can't decide this any more" : !(canResolveGraphApproval || canResolveExecuteApproval) ? "Waiting for an admin to approve" : run.planChanged ? "This request is out of date" : approverElsewhere ? "Waiting for an approver" : run.approverUnknown ? "This run needs approval" : "Your approval is needed"}
                  </h2>
                </div>
                {awaitingStep ? <span className="note">Step: {awaitingStep.name}</span> : null}
              </div>
              <div className="ro-attn-body">
                {accessLost ? (
                  <p role="alert" tabIndex={-1} ref={accessLostRef}>{accessLost} To decide this, ask a workspace owner to add you again, or switch to another workspace.</p>
                ) : !(canResolveGraphApproval || canResolveExecuteApproval) ? (
                  <p className="m">
                    Only workspace admins can approve or reject this run. Nothing changes until one of them decides.
                  </p>
                ) : run.planChanged ? (
                  <p>The goal&apos;s plan changed after this request was made, so approving it can&apos;t start it. Reject it, then start the new plan from the Goal.</p>
                ) : approverElsewhere ? (
                  <p>
                    {run.triggeredBy === identity.userId ? "You asked for this run, so someone else has to approve it." : "Someone else has to approve this run."}{" "}
                    Nothing changes until they do. You can still reject it, and then nothing runs.
                  </p>
                ) : canResolveGraphApproval ? (
                  approvalBatch ? (
                    <p>Review each item below. Approved items continue; rejected items can go back to the agents that made them.</p>
                  ) : approvalMode === "single" ? (
                    <p>
                      {awaitingStep ? <>The run stopped at <strong>{awaitingStep.name}</strong>. </> : null}
                      Approve to let the remaining steps run, or reject to stop the run here.
                    </p>
                  ) : approvalMode === "checking" ? (
                    <span className="ro-wait" role="status">
                      <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                      Loading the approval details…
                    </span>
                  ) : null
                ) : (
                  <p>This run needs an admin&apos;s approval before it can start. Approve to run it now, or reject to stop it. Approving records your decision; this page then shows what the run did.</p>
                )}
                {canResolveGraphApproval && targetOffer.state === "ready" ? (
                  <label className="flex items-start gap-2">
                    <input type="checkbox" checked={confirmedTargetKey === targetKey}
                      onChange={event => setConfirmedTargetKey(event.target.checked ? targetKey : null)} />
                    <span>Confirm measurement target of {targetOffer.currency} {targetOffer.amount} from {targetOffer.start} through the day before {targetOffer.endExclusive} (UTC).
                      This is not a forecast or permission to make any additional changes.</span>
                  </label>
                ) : null}
                {canResolveGraphApproval && targetOffer.state === "unavailable" ? (
                  <p role="alert" className="err">A verified measurement target is unavailable. Approval is paused; reject stays available.</p>
                ) : null}
                {canResolveGraphApproval && proposedWrites.state === "ready" ? (
                  <ProposedWritesPanel writes={proposedWrites.writes} writesKey={proposedWrites.key} onShown={setShownWritesKey} />
                ) : null}
                {canResolveGraphApproval && proposedWrites.state === "unreadable" ? (
                  <p role="alert" className="err" id={WRITES_GATE_REASON_ID}>
                    The exact changes this approval allows didn&apos;t load, so approving is paused. Reject stays available.
                  </p>
                ) : null}
                {canResolveGraphApproval && proposedWrites.state === "ready" && writesGateClosed ? (
                  <p className="sr-only" id={WRITES_GATE_REASON_ID}>
                    Approve becomes available once the changes above are shown.
                  </p>
                ) : null}
                {decisionUnconfirmed ? (
                  <p
                    ref={unconfirmedNoticeRef}
                    tabIndex={-1}
                    role="status"
                    className="flex items-start gap-2 font-medium"
                  >
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
                    {UNCONFIRMED_DECISION_NOTICE}
                  </p>
                ) : null}
                {approvalBatch ? (
                  <ApprovalBatchPanel
                    batch={approvalBatch}
                    disabled={!isAdmin || authLoading || decisionUnconfirmed}
                    approveDisabled={writesGateClosed || targetGateClosed || approverElsewhere}
                    approveDisabledReasonId={writesGateClosed ? WRITES_GATE_REASON_ID : undefined}
                    isSubmitting={isResolvingApproval}
                    onSubmit={handleBatchApproval}
                  />
                ) : null}
                {canResolveGraphApproval && approvalMode === "unavailable" && (
                  <div role="alert" className="flex flex-wrap items-center gap-3">
                    <p className="err">The approval details didn&apos;t load, so approving is paused for now.</p>
                    <button type="button" className="ov-btn sm" onClick={() => void mutateApprovalBatch().catch(() => undefined)}>
                      Try again
                    </button>
                  </div>
                )}
                {(canResolveExecuteApproval || (canResolveGraphApproval && approvalMode === "single")) && (
                  <div className="ov-actions">
                    {approverElsewhere ? null : <button
                      type="button"
                      className="ov-btn sm dark"
                      data-review-cta="approve"
                      disabled={!isAdmin || authLoading || isResolvingApproval || decisionUnconfirmed || writesGateClosed || targetGateClosed}
                      aria-describedby={writesGateClosed ? WRITES_GATE_REASON_ID : undefined}
                      onClick={() => canResolveGraphApproval ? handleGraphApproval("approved") : handleExecuteApproval("approved")}
                    >
                      {isResolvingApproval ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle className="h-4 w-4" />}
                      Approve and continue
                    </button>}
                    <button
                      type="button"
                      className="ov-btn sm danger"
                      disabled={!isAdmin || authLoading || isResolvingApproval || decisionUnconfirmed}
                      onClick={() => { setRejectReason(""); setRejectOpen(true) }}
                    >
                      <XCircle className="h-4 w-4" />
                      Reject
                    </button>
                  </div>
                )}
                <AlertDialog open={rejectOpen} onOpenChange={setRejectOpen}>
                  <AlertDialogContent>
                    <AlertDialogHeader>
                      <AlertDialogTitle>Reject this request?</AlertDialogTitle>
                      <AlertDialogDescription>
                        {canResolveGraphApproval
                          ? "This step won't be approved. What the run does next depends on how the workflow is set up. Say why; your reason is kept with this step."
                          : `${run.plannedChange ? `${run.plannedChange}: this won't be done.` : "The run stops here."} Say why, so the person who asked knows what to change.`}
                      </AlertDialogDescription>
                    </AlertDialogHeader>
                    <Textarea
                      aria-label="Reason for rejecting"
                      value={rejectReason}
                      onChange={(event) => setRejectReason(event.target.value)}
                      autoFocus
                      rows={4}
                    />
                    <AlertDialogFooter>
                      <AlertDialogCancel>Cancel</AlertDialogCancel>
                      <AlertDialogAction
                        disabled={!rejectReason.trim()}
                        className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
                        onClick={confirmReject}
                      >
                        Reject
                      </AlertDialogAction>
                    </AlertDialogFooter>
                  </AlertDialogContent>
                </AlertDialog>
              </div>
            </section>
          )}

          {run.rejection ? (
            <section className="ov-panel ro-attn" aria-labelledby="run-rejected-title">
              <div className="ov-band red">
                <div className="ov-band-l">
                  <span className="ov-dots" aria-hidden><i /><i /><i /></span>
                  <h2 id="run-rejected-title">Why it was rejected</h2>
                </div>
              </div>
              <div className="ro-attn-body">
                <p>{run.rejection.reason ?? "No reason was recorded."}</p>
                <p className="m">
                  Rejected by {run.rejection.byId === identity.userId ? "you" : run.rejection.byName ?? "a teammate"}.
                  {run.goalId ? " To ask for a different change, open the Goal and choose the ticket again." : ""}
                </p>
              </div>
            </section>
          ) : runErrorSummary ? (
            <section className="ov-panel ro-attn" aria-labelledby="run-error-title">
              <div className="ov-band red">
                <div className="ov-band-l">
                  <span className="ov-dots" aria-hidden><i /><i /><i /></span>
                  <h2 id="run-error-title">What went wrong</h2>
                </div>
              </div>
              <div className="ro-attn-body">
                <p className="err">{runErrorSummary.title}</p>
                {runErrorSummary.fix ? <p className="m">{runErrorSummary.fix}</p> : null}
              </div>
            </section>
          ) : null}

          {canResumePaused && (
            <section className="ov-panel ro-attn" aria-labelledby="run-paused-title">
              <div className="ov-band amber">
                <div className="ov-band-l">
                  <Pause className="h-4 w-4" aria-hidden />
                  <h2 id="run-paused-title">Run paused</h2>
                </div>
              </div>
              <div className="ro-attn-body">
                <p>This run was paused by an operator. Resume to continue from the saved checkpoint.</p>
                <div className="ov-actions">
                  <button type="button" className="ov-btn sm dark" disabled={!isAdmin || isResuming} onClick={handleResumePaused}>
                    {isResuming ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                    Resume run
                  </button>
                </div>
              </div>
            </section>
          )}

          <div className="ro-grid">
            <section className="ov-panel" aria-labelledby="run-steps-title">
              <div className="ov-band">
                <div className="ov-band-l">
                  <span className="ov-dots" aria-hidden><i /><i /><i /></span>
                  <h2 id="run-steps-title">
                    What happened <span className="n">· execution</span>
                  </h2>
                </div>
                {run.stepsTotal > 0 ? <span className="note">{progress.label}</span> : null}
              </div>
              {run.stepsTotal > 0 ? (
                <div className="ro-progress">
                  <div className="row">
                    <span>{stepsSkipped ? `Steps done (${stepsSkipped} skipped)` : "Steps done"}</span>
                    <b>{stepsDone} of {run.stepsTotal}</b>
                  </div>
                  <div
                    className={cn("ro-track", progressTone)}
                    role="progressbar"
                    aria-label="Execution step progress, not outcome verification"
                    aria-valuemin={0}
                    aria-valuemax={run.stepsTotal}
                    aria-valuenow={Math.min(stepsDone, run.stepsTotal)}
                  >
                    <i style={{ width: `${progressPct}%` }} />
                  </div>
                  {run.status === "running" && run.stepsCompleted === 0 ? (
                    <p className="ro-note">
                      Waiting for the first step to finish. Cancelling may take effect before the next step; check the run status before retrying.
                    </p>
                  ) : null}
                </div>
              ) : null}
              {run.isChatOrchestration && run.goal ? (
                <p className="ro-sec-sub">
                  <strong>Goal:</strong> {run.goal}
                </p>
              ) : null}
              {steps.length === 0 ? (
                <div className="ov-empty">
                  <Illustration name="moment-focus-time" width={140} className="mx-auto" />
                  <b>No steps recorded yet</b>
                  <span>
                    If this run shows completed with no work, its tools may not have written records. Check the connector and the approval queue.
                  </span>
                </div>
              ) : (
                <ol className="ro-steps">
                  {steps.map((step, index) => {
                    const detail = stepResultDetail(step)
                    // Core leaves the approval step unresolved on a rejected run; that step is where it was rejected.
                    const rejectedHere = run.status === "rejected" && step.stepType?.toLowerCase() === "approval" &&
                      ["pending", "awaiting_approval"].includes(step.status)
                    const tone = rejectedHere ? "red" : step.unconfirmed ? "amber" : stepTone(step.status)
                    const interrupted = step.status === "interrupted"
                    const laterAttempt = interrupted && step.supersededBy ? steps.find((s) => s.id === step.supersededBy) : undefined
                    return (
                      <li key={step.id} id={`run-step-${step.id}`} className="ro-step" data-attempt={interrupted ? "interrupted" : undefined}>
                        <span className={cn("ro-num", tone)} aria-hidden>
                          {step.status === "completed" ? <CheckCircle className="h-4 w-4" /> : index + 1}
                        </span>
                        <div className="body">
                          <span className="name">
                            <span className="sr-only">Step {index + 1}: </span>
                            {step.name}
                          </span>
                          {step.stepType ? <span className="kind">{stepKindLabel(step.stepType)}</span> : null}
                          {detail.action ? <span className="act">{detail.action}</span> : null}
                          {detail.summary ? <p className="sum">{detail.summary}</p> : null}
                          {detail.honesty ? <span className="warn">{detail.honesty}</span> : null}
                          {interrupted ? (
                            <p className="sum" data-testid="interrupted-attempt-note">
                              {interruptedAttemptNote(!!step.supersededBy)}
                              {laterAttempt ? (
                                <>
                                  {" "}
                                  <a href={`#run-step-${laterAttempt.id}`}>Go to the later attempt</a>
                                </>
                              ) : null}
                            </p>
                          ) : null}
                        </div>
                        <div className="side">
                          <span className={cn("ov-pill", tone)}>{rejectedHere ? "Rejected" : step.unconfirmed ? "Not confirmed" : STEP_STATUS_LABELS[step.status]}</span>
                          {detail.external ? (
                            <a className="ov-btn sm quiet" href={detail.external} target="_blank" rel="noopener noreferrer">
                              Open in source
                              <ExternalLink className="h-3.5 w-3.5" aria-hidden />
                            </a>
                          ) : null}
                        </div>
                      </li>
                    )
                  })}
                </ol>
              )}
              {recordedSystems.length > 0 || recordedOutput || compensationSummary ? (
                <dl className="ro-facts">
                  {recordedSystems.length > 0 ? (
                    <>
                      <dt>Systems</dt>
                      <dd>{recordedSystems.join(", ")}</dd>
                    </>
                  ) : null}
                  {recordedOutput ? (
                    <>
                      <dt>Last output</dt>
                      <dd>{recordedOutput}</dd>
                    </>
                  ) : null}
                  {compensationSummary ? (
                    <>
                      <dt>Recoveries</dt>
                      <dd>{compensationSummary.compensated} compensated · {compensationSummary.failed} failed</dd>
                    </>
                  ) : null}
                </dl>
              ) : null}
            </section>

            <section className="ov-panel" aria-labelledby="run-check-title">
              <div className="ov-band">
                <div className="ov-band-l">
                  <span className="ov-dots" aria-hidden><i /><i /><i /></span>
                  <h2 id="run-check-title">
                    Outcome check <span className="n">· verification</span>
                  </h2>
                </div>
              </div>
              <p className="ro-sec-sub">
                Finishing the steps and proving the business result are checked separately. A run can finish while its result is still unchecked.
              </p>
              <div className="ro-check">
                {businessOutcomeError ? (
                  <div role="alert" className="ro-card red">
                    <div className="hd">
                      <b>
                        <AlertCircle className="h-4 w-4 ic-bad" aria-hidden />
                        Couldn&apos;t load the outcome check
                      </b>
                    </div>
                    <p>We don&apos;t know yet whether this run&apos;s result was verified.</p>
                    <div>
                      <button
                        type="button"
                        className="ov-btn sm"
                        disabled={isValidatingBusinessOutcome}
                        onClick={() => void refreshOutcome().catch(() => undefined)}
                      >
                        Try again
                      </button>
                    </div>
                  </div>
                ) : null}

                {durableEffects.length > 0 ? (
                  <section
                    aria-label="Independently verified business effects"
                    className={cn("ro-card", durableEffects.some((e) => e.result === "failure") ? "red" : "green")}
                  >
                    <div className="hd">
                      <b>
                        <ShieldCheck className="h-4 w-4 ic-ok" aria-hidden />
                        Independently measured
                      </b>
                      <span className={cn("ov-pill", durableEffects.some((e) => e.result === "failure") ? "red" : "green")}>
                        {check.value}
                      </span>
                    </div>
                    <ul>
                      {durableEffects.map((effect) => (
                        <li key={effect.outcomeId}>
                          {effect.result === "success" ? "Measured target met" : "Measured target not met"}
                          {" · "}
                          <time dateTime={effect.verifiedAt}>{formatCheckTime(effect.verifiedAt)}</time>
                        </li>
                      ))}
                    </ul>
                    <p className="m">These are measured effects in your systems, not a verdict on the whole workflow.</p>
                  </section>
                ) : null}

                {displayedOutcome ? (
                  <section aria-label="Core outcome projection" className="ro-card">
                    <div className="hd">
                      <b>Reported by the run</b>
                      <span className="ov-pill amber">Not independently checked</span>
                    </div>
                    {displayedOutcome.title && displayedOutcome.title !== headline && !isPlaceholderTitle(displayedOutcome.title) ? (
                      <span className="t">{displayedOutcome.title}</span>
                    ) : null}
                    {changeUnconfirmed ? (
                      <p>
                        The connected app never confirmed the change, so Gravitre can&apos;t say whether it was made. Open the record there and check before you run it again.
                      </p>
                    ) : projectionExport === null ? (
                      <p>
                        {run.status === "partial_success" ? "The run reported the part it finished." : "The run says it finished its change."} It is not independent proof of the result. {run.goalId ? "Open the Goal to see whether the source system confirmed it." : "Check the record in the connected app before you rely on it."}
                      </p>
                    ) : (
                      <>
                        {displayedOutcome.sections?.summary ? <p>{displayedOutcome.sections.summary}</p> : null}
                        <p className="m">
                          This is the workflow&apos;s own summary of what it did. It is not independent proof of the result.
                        </p>
                      </>
                    )}
                    <details>
                      <summary>Full outcome record</summary>
                      <BusinessOutcomeView outcome={displayedOutcome} density="timeline" />
                    </details>
                    {projectionExport === null ? null : (
                      <div>
                        <button
                          type="button"
                          className="ov-btn sm"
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
                          <Copy className="h-4 w-4" aria-hidden />
                          Copy summary
                        </button>
                      </div>
                    )}
                  </section>
                ) : null}

                {!businessOutcomeError && durableEffects.length === 0 && !displayedOutcome ? (
                  outcomeLoading ? (
                    <span className="ro-wait" role="status">
                      <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                      Loading the outcome check…
                    </span>
                  ) : (
                    <div className="ro-none">
                      <span className="ic" aria-hidden><CircleDashed className="h-4 w-4" /></span>
                      <div>
                        <b>No outcome reported</b>
                        <p>{noOutcomeDetail(run.status)}</p>
                      </div>
                    </div>
                  )
                ) : null}
              </div>
            </section>
          </div>

          <details
            ref={traceRef}
            open={traceOpen}
            onToggle={(event) => setTraceOpen((event.target as HTMLDetailsElement).open)}
            className="ov-panel ro-disc"
            data-review-surface="run-trace"
          >
            <summary>
              <div className="ov-band">
                <div className="ov-band-l">
                  <ChevronRight className="chev h-4 w-4" aria-hidden />
                  <h2>Trace and logs</h2>
                </div>
                <span className="note">Drill-down into this run’s recorded steps, payloads and logs. No invented waterfall.</span>
              </div>
            </summary>
            <div className="ro-disc-body">
              <GravitreSurface padded={false}>
                <div className="border-b border-divide p-4">
                  <h3 className="text-sm font-semibold text-foreground">Execution flow</h3>
                  <p className="mt-0.5 text-xs text-muted-foreground">Steps in execution order with status</p>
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
                              <span className="whitespace-nowrap text-xs font-medium text-foreground">{step.name}</span>
                              {grammarKey === "waiting" ? (
                                <EvidenceChip label="Needs approval" tone="waiting" />
                              ) : grammarKey === "verified" ? (
                                <EvidenceChip label="Verified" tone="evidence" />
                              ) : grammarKey === "failed" ? (
                                <EvidenceChip label={step.unconfirmed ? "Not confirmed" : "Failed"} tone={step.unconfirmed ? "waiting" : "error"} />
                              ) : (
                                <span className="rounded-[var(--np-radius-md)] bg-[color:var(--g-surface-1)] px-1.5 py-0.5 text-[10px] text-muted-foreground">
                                  {STEP_STATUS_LABELS[step.status]}
                                </span>
                              )}
                            </div>
                            {index < steps.length - 1 && (
                              <div
                                className={cn(
                                  "h-px w-4 shrink-0",
                                  grammarKey === "verified" ? "bg-[color:var(--g-brand)]" : "bg-[color:var(--g-border-default)]",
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
                  <h3 className="text-sm font-semibold text-foreground">Execution timeline</h3>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    Full step trace with payloads, logs, and connector details. Expand steps for raw data.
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

          {didWork && !(stoppedBeforeChange && run.fromGoal) ? <section className="ov-panel" aria-labelledby="run-recover-title">
            <div className="ov-band">
              <div className="ov-band-l">
                <RotateCcw className="h-4 w-4" aria-hidden />
                <h2 id="run-recover-title">Undo or repair</h2>
              </div>
              {!isAdmin ? <span className="note">Admins only</span> : null}
            </div>
            <div className="ro-recover">
              <div className="ro-card">
                <div className="hd">
                  <b>Roll back this run</b>
                </div>
                <p>
                  Starts a separate run that reverses this run&apos;s changes. It may need approval, so check that run&apos;s outcome before assuming anything was reversed.
                </p>
                {rollbackError && (
                  <p className="flex items-center gap-2 text-destructive" role="alert">
                    <AlertCircle className="h-4 w-4" aria-hidden />
                    {rollbackError}
                  </p>
                )}
                {rollbackReceipt ? (
                  <div role="status" className="space-y-2">
                    {rollbackReceipt.href ? (
                      <>
                        <p>Rollback requested. Track its approval, execution and verification in the rollback run.</p>
                        <Link href={rollbackReceipt.href} className="ov-btn sm">
                          Open rollback run
                        </Link>
                      </>
                    ) : (
                      <p>The rollback response did not identify a separate run. Check Activity before requesting another rollback.</p>
                    )}
                  </div>
                ) : !showRollbackConfirm ? (
                  <div className="acts">
                    <button type="button" className="ov-btn sm" onClick={handleRequestRollback} disabled={!isAdmin}>
                      <RotateCcw className="h-4 w-4" aria-hidden />
                      Request rollback
                    </button>
                  </div>
                ) : (
                  <div className="acts">
                    <span className="text-sm">Start a rollback run for this run?</span>
                    <button type="button" className="ov-btn sm danger" onClick={handleConfirmRollback} disabled={isRollingBack}>
                      {isRollingBack ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : null}
                      {isRollingBack ? "Requesting…" : "Yes, request rollback"}
                    </button>
                    <button type="button" className="ov-btn sm quiet" onClick={handleCancelRollback} disabled={isRollingBack}>
                      Keep as is
                    </button>
                  </div>
                )}
              </div>

              {canCompensate && (
                <div className="ro-card">
                  <div className="hd">
                    <b>Run compensation</b>
                  </div>
                  <p>Runs compensating actions for the side effects this failed run recorded.</p>
                  <div className="acts">
                    <button type="button" className="ov-btn sm" onClick={handleCompensate} disabled={!isAdmin || isCompensating}>
                      {isCompensating ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : <RotateCcw className="h-4 w-4" aria-hidden />}
                      Run compensation
                    </button>
                  </div>
                  {compensationSummary && (
                    <div className="space-y-2">
                      <p className="font-medium">
                        {compensationSummary.compensated} compensated · {compensationSummary.failed} failed · {compensationSummary.skipped} skipped
                      </p>
                      {compensationSummary.results.length > 0 && (
                        <ul className="font-mono text-xs">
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
              )}
            </div>
          </section> : null}
        </div>
      </WsPage>
    </AppShell>
  )
}

const STEP_STATUS_LABELS: Record<StepStatus, string> = {
  completed: "Done",
  running: "Running",
  failed: "Failed",
  pending: "Not started",
  skipped: "Skipped",
  awaiting_approval: "Needs approval",
  interrupted: INTERRUPTED_ATTEMPT_LABEL,
}

function stepTone(status: StepStatus): "green" | "amber" | "red" | "neutral" {
  if (status === "completed") return "green"
  if (status === "failed") return "red"
  if (status === "awaiting_approval" || status === "running") return "amber"
  return "neutral"
}

const STEP_KIND_LABELS: Record<string, string> = {
  approval: "Approval",
  connector: "Writes to a connected app",
  agent: "Agent step",
  source: "Reads data",
  task: "Task",
}

function stepKindLabel(stepType: string): string {
  return STEP_KIND_LABELS[stepType.toLowerCase()] ?? stepType.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase())
}

/** What a step wrote, and anything that stops its write being taken as proof. */
function stepResultDetail(step: ExecutionStepView) {
  const snap = step.outputSnapshot || {}
  const summary =
    typeof snap.summary === "string"
      ? snap.summary
      : typeof snap.message === "string"
        ? snap.message
        : step.errorMessage || null
  const rawExternal =
    typeof snap.external_url === "string"
      ? snap.external_url
      : typeof snap.result_url === "string" && String(snap.result_url).startsWith("http")
        ? String(snap.result_url)
        : null
  const effect = typeof snap.outcome_effect === "string" ? snap.outcome_effect : null
  const alreadyExisted = snap.already_existed === true
  const action =
    typeof snap.invoke_action === "string"
      ? snap.invoke_action
      : typeof snap.action === "string"
        ? snap.action
        : null
  const portalOk =
    !rawExternal ||
    !rawExternal.includes("app.hubspot.com") ||
    /^https:\/\/app\.hubspot\.com\/contacts\/\d+\//.test(rawExternal)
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
  return { summary, action, honesty, external: rawExternal && portalOk ? rawExternal : null }
}

function relativeStart(value: string | null | undefined): string | null {
  if (!value || !Number.isFinite(Date.parse(value))) return null
  const minutes = Math.round((Date.now() - Date.parse(value)) / 60000)
  if (minutes < 1) return "Just now"
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  return new Date(value).toLocaleDateString(undefined, { month: "short", day: "numeric" })
}

function formatCheckTime(value: string): string {
  return new Date(value).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })
}
