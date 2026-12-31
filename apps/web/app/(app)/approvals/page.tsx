"use client"

import { WorkspaceGate } from "@/components/gravitre/workspace-gate"
import { Fragment, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import Link from "next/link"
import { useSWRConfig } from "swr"
import { useRouter, useSearchParams } from "next/navigation"
import { toast } from "@/components/agents/overlays/toast"
import { AlertTriangle, Check, Clock, Lock, MoreHorizontal, PenLine, RefreshCw, Search, ShieldCheck, UserRoundPlus } from "lucide-react"
import { AppShell } from "@/components/gravitre/app-shell"
import { WsPage } from "@/components/workspace/ws-page"
import { WsArt } from "@/components/workspace/ws-art"
import { AskGravitreSummonButton } from "@/components/intelligence/ask-gravitre-summon-button"
import { usePublishGravitreAISelection } from "@/components/gravitre/ai-workspace-provider"
import { useApprovalWorkspace, useApprovalWorkspaceQueue, type ApprovalWorkspaceIdentity } from "@/lib/use-approval-workspace"
import { useOrgAdmin } from "@/lib/use-org-admin"
import { useMyCapability } from "@/lib/use-my-capability"
import { approvalsApi } from "@/lib/api"
import { UNCONFIRMED_DECISION_NOTICE, useUnconfirmedDecisions } from "@/lib/approvals/unconfirmed-decisions"
import { resolveProvider } from "@/lib/provider-registry"
import { SupportReference } from "@/components/gravitre/support-reference"
import { cn } from "@/lib/utils"
import { Textarea } from "@/components/ui/textarea"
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
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { ALREADY_DECIDED, ALREADY_DECIDED_NOTICE, approvalDecisionReceipt } from "@/lib/approvals/approval-receipt"
import { pausedRuns } from "@/lib/paused-runs"
import { DelegateDialog, EditApproveDialog } from "@/components/approvals/decision-queue/queue-actions"
import {
  decidedByLine,
  environmentLabel,
  formatDate,
  isExtensionGate,
  isPastSla,
  isSnoozed,
  lockNote,
  activity,
  matchesQuery,
  normalizeApprovals,
  parseTime,
  policyCopy,
  policyLine,
  riskLabel,
  slaLine,
  snoozeOptions,
  summarySentence,
  timeAgo,
  titleCase,
  approveOffered,
  cannotApproveNote,
  changeLine,
  changeSummary,
  exactRequest,
  whatWillHappen,
  reviewKey,
  reviewLabel,
  whoDecides,
  type Approval,
  type QueueTab,
  type RiskLevel,
} from "@/components/approvals/decision-queue/model"
import "@/components/workspace/ops-v4.css"
import "@/components/approvals/decision-queue/decision-queue.css"

const POLICIES_HREF = "/trust-safety?tab=policies"

/** Core's refusal once a membership has ended. */
/** The pressed button is gone, so focus goes to what replaced it. */
const accessLostRef = (node: HTMLElement | null) => { node?.focus() }
/** Same on almost every request, so they sit under "More details". */
const MORE_TERMS = new Set(["Action", "Workflow", "Environment", "Approvals needed", "App", "Proposed on"])

function updatedLabel(at: number | null, now: number): string {
  if (at == null) return "Not updated yet"
  const secs = Math.max(0, Math.floor((now - at) / 1000))
  if (secs < 45) return "Updated just now"
  const mins = Math.floor(secs / 60)
  if (mins < 60) return `Updated ${Math.max(1, mins)} min ago`
  return `Updated ${Math.floor(mins / 60)} h ago`
}

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target.isContentEditable) return true
  const tag = target.tagName
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT"
}

function appName(slug: string | null): string {
  if (!slug) return "Gravitre"
  return resolveProvider(slug)?.name ?? titleCase(slug)
}


export default function ApprovalsPage() {
  return (
    <AppShell title="Approvals">
      <Suspense fallback={null}>
        <DecisionQueue />
      </Suspense>
    </AppShell>
  )
}

/** Exported for reuse in the Trust & Safety tabbed view. */

function DecisionQueue() {
  const { identity } = useApprovalWorkspace()
  if (!identity) {
    return <WorkspaceGate loading={<p role="status">Loading approvals…</p>} signedOut="Sign in to view approvals." />
  }
  return <ScopedDecisionQueue key={identity.key} identity={identity} />
}

function ScopedDecisionQueue({ identity }: { identity: ApprovalWorkspaceIdentity }) {
  const { userId } = identity
  const { pending: pendingQueue, history: historyQueue, scope, isCurrent, accessLost, loseAccess } = useApprovalWorkspaceQueue(identity)
  const searchParams = useSearchParams()
  const router = useRouter()
  const { mutate: mutateCache } = useSWRConfig()
  const { isWorkspaceAdmin, loading: adminLoading } = useOrgAdmin()
  const canApproveWrites = useMyCapability("approve_writes")
  const [tab, setTab] = useState<QueueTab>("pending")
  const [query, setQuery] = useState("")
  const [oldestFirst, setOldestFirst] = useState(true)
  const [risk, setRisk] = useState<RiskLevel | "all">("all")
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  // Decisions sent without an answer from Core: they may or may not have gone through, so they
  // are not offered again until the person reloads and sees what Core recorded. Never retried.
  const unconfirmed = useUnconfirmedDecisions()
  /** Something was sent from this page, answered or not, so it can't say nothing was decided here. */
  const [decidedHere, setDecidedHere] = useState(false)
  const holdUnconfirmed = (a: Approval, err: unknown): boolean => {
    const held = unconfirmed.hold(a.id, err)
    if (held) setDecidedHere(true)
    return held
  }
  const [rejectTarget, setRejectTarget] = useState<Approval | null>(null)
  const [rejectReason, setRejectReason] = useState("")
  /** What this person last decided here, so its place never reads as "nothing was decided". */
  const [decided, setDecided] = useState<{ id: string; title: string; runId: string | null } | null>(null)
  const [editTarget, setEditTarget] = useState<Approval | null>(null)
  const [delegateTarget, setDelegateTarget] = useState<Approval | null>(null)
  const [showSnoozed, setShowSnoozed] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  const [lastUpdated, setLastUpdated] = useState<number | null>(null)
  const listRef = useRef<HTMLDivElement | null>(null)
  const detailRef = useRef<HTMLDivElement | null>(null)
  const itemRefs = useRef(new Map<string, HTMLButtonElement>())

  const { data: pendingData, error: pendingError, isValidating: pendingValidating, mutate: mutatePending } = pendingQueue
  const { data: historyData, error: historyError, isValidating: historyValidating, mutate: mutateHistory } = historyQueue
  const refreshing = Boolean(pendingValidating || historyValidating)
  const refresh = useCallback(async () => {
    // A decision can resume or cancel a run; invalidate other mounted views
    // instead of leaving their cached execution status actionable.
    await Promise.all([
      mutatePending(),
      mutateHistory(),
      mutateCache((key) => typeof key === "string" && (
        key.startsWith("/api/runs") || key.startsWith("/api/agents") ||
        key.startsWith("/api/sessions") || key.startsWith("agent-identity-")
      )),
    ])
  }, [mutatePending, mutateHistory, mutateCache])

  useEffect(() => {
    if (pendingData) setLastUpdated(Date.now())
  }, [pendingData])
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000)
    return () => window.clearInterval(timer)
  }, [])

  const allPending = useMemo(
    () => normalizeApprovals(pendingData).filter((a) => a.status === "pending"),
    [pendingData],
  )
  // Snoozed requests leave "Pending decisions" until their time comes, then return on their own.
  const pending = useMemo(() => allPending.filter((a) => !isSnoozed(a, now)), [allPending, now])
  const snoozed = useMemo(() => allPending.filter((a) => isSnoozed(a, now)), [allPending, now])
  const paused = useMemo(() => pausedRuns(pendingData), [pendingData])
  const history = useMemo(
    () =>
      historyData
        ? normalizeApprovals(historyData).filter((a) => a.status === "approved" || a.status === "rejected")
        : null,
    [historyData],
  )
  const breached = useMemo(() => pending.filter((a) => isPastSla(a, now)), [pending, now])
  const approved = useMemo(() => history?.filter((a) => a.status === "approved") ?? null, [history])
  const rejected = useMemo(() => history?.filter((a) => a.status === "rejected") ?? null, [history])

  const counts: Record<QueueTab, number | null> = {
    pending: pendingData ? pending.length : null,
    breached: pendingData ? breached.length : null,
    approved: approved ? approved.length : null,
    rejected: rejected ? rejected.length : null,
  }
  const base = useMemo(
    () =>
      tab === "pending"
        ? showSnoozed
          ? [...pending, ...snoozed]
          : pending
        : tab === "breached"
          ? breached
          : tab === "approved"
            ? approved ?? []
            : rejected ?? [],
    [tab, pending, snoozed, showSnoozed, breached, approved, rejected],
  )
  const filtersOn = query.trim().length > 0 || risk !== "all"
  const visible = useMemo(() => {
    const rows = base.filter((a) => matchesQuery(a, query) && (risk === "all" || a.context.riskLevel === risk))
    const at = (a: Approval) =>
      parseTime(tab === "approved" || tab === "rejected" ? a.reviewedAt ?? a.requestedAt : a.requestedAt) ?? 0
    return [...rows].sort((x, y) => (oldestFirst ? at(x) - at(y) : at(y) - at(x)))
  }, [base, query, risk, oldestFirst, tab])

  const deepLinkId = searchParams.get("id") || searchParams.get("approval")
  /** The link's request was opened, or the person chose another one instead. */
  const [linkDone, setLinkDone] = useState<string | null>(null)
  const linkOpen = Boolean(deepLinkId) && linkDone !== deepLinkId
  // Never show another request in place of the one asked for: the next key press or click would decide the
  // wrong one. That goes for a link that isn't found and for a request that leaves while it's being read.
  const gone = selectedId !== null && !busyId && !base.some((a) => a.id === selectedId)
  const selected = visible.find((a) => a.id === selectedId) ?? (linkOpen || gone ? null : visible[0]) ?? null
  const missing = linkOpen ? Boolean(pendingData && historyData) : gone && Boolean(pendingData)
  const firstId = selected?.id ?? null
  useEffect(() => {
    if (selectedId === null && firstId) setSelectedId(firstId)
  }, [selectedId, firstId])
  const selectedIndex = selected ? visible.indexOf(selected) : -1

  usePublishGravitreAISelection(
    selected ? { kind: "approval", id: selected.id, label: selected.title } : null,
  )

  // Deep link: /approvals?id=<approval or run id> opens that request on its tab.
  useEffect(() => {
    if (!deepLinkId || linkDone === deepLinkId) return
    const inPending = allPending.find((a) => a.id === deepLinkId)
    const inHistory = history?.find((a) => a.id === deepLinkId)
    if (!inPending && !inHistory) return
    setLinkDone(deepLinkId)
    if (inPending) {
      setTab("pending")
      if (isSnoozed(inPending, Date.now())) setShowSnoozed(true)
    }
    else if (inHistory) setTab(inHistory.status === "rejected" ? "rejected" : "approved")
    setSelectedId(deepLinkId)
  }, [deepLinkId, linkDone, allPending, history])

  const select = useCallback((id: string, focus = false) => {
    setLinkDone(deepLinkId)
    setSelectedId(id)
    const node = itemRefs.current.get(id)
    if (node) {
      node.scrollIntoView?.({ block: "nearest" })
      if (focus) node.focus({ preventScroll: true })
    }
  }, [deepLinkId])

  // A decision removes the button that was pressed. Put focus on the request now shown, or on the title.
  const titleRef = useRef<HTMLHeadingElement | null>(null)
  const focusAfterDecision = (following: string | null) => {
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const active = document.activeElement
      if (active && active !== document.body && !active.closest('[role="alertdialog"]')) return
      ;((following && itemRefs.current.get(following)) || titleRef.current)?.focus()
    }))
  }
  // A long change is cut to a few lines beside the buttons: say so, next to the way to the rest.
  const dockTextRef = useRef<HTMLParagraphElement | null>(null)
  const [dockCut, setDockCut] = useState(false)
  // Before the first paint, so Approve is never offered for a moment beside text that turns out to be cut.
  useLayoutEffect(() => {
    const measure = () => {
      const text = dockTextRef.current
      setDockCut(Boolean(text && text.scrollHeight > text.clientHeight + 1))
    }
    measure()
    window.addEventListener("resize", measure)
    return () => window.removeEventListener("resize", measure)
  })

  // The phone bar has room for one change. When there is more to read, reading it comes before Approve. Opening the
  // details decides nothing and is only remembered on this page; a request that changes has to be read again.
  const [reviewed, setReviewed] = useState<string | null>(null)
  const toReview = selected ? reviewLabel(selected, dockCut) : null
  const reviewFirst = Boolean(selected && toReview && reviewed !== reviewKey(selected))
  // Approve takes the place of the button just pressed. It waits a moment, so a double tap can't decide.
  const [justReviewed, setJustReviewed] = useState(0)
  useEffect(() => {
    if (!justReviewed) return
    const timer = setTimeout(() => setJustReviewed(0), 800)
    return () => clearTimeout(timer)
  }, [justReviewed])
  const review = () => {
    if (selected) setReviewed(reviewKey(selected))
    if (reviewFirst) setJustReviewed(Date.now())
    showDetails()
  }

  const rejectedNext = useRef<{ id: string | null } | null>(null)

  const pickTab = (next: QueueTab) => {
    setTab(next)
    setLinkDone(deepLinkId)
    setSelectedId(null)
  }

  const canDecide = (a: Approval) =>
    !unconfirmed.has(a.id) &&
    (adminLoading || isWorkspaceAdmin || canApproveWrites || (isExtensionGate(a) && a.requestedById === userId))

  // Core already said this person can't approve it, for example because they asked for it. Rejecting stays open to them.
  const canApprove = (a: Approval) => canDecide(a) && approveOffered(a)

  const nextAfter = (id: string) => {
    const idx = visible.findIndex((a) => a.id === id)
    return visible[idx + 1]?.id ?? visible[idx - 1]?.id ?? null
  }

  const approve = async (a: Approval) => {
    if (!isCurrent() || busyId || a.status !== "pending" || !canApprove(a)) return
    const following = nextAfter(a.id)
    setBusyId(a.id)
    try {
      const result = await approvalsApi.approve(a.id, undefined, scope)
      if (!isCurrent()) return
      // Core answered; a failed refresh doesn't change that, and the queue refreshes again by itself.
      await refresh().catch(() => undefined)
      if (!isCurrent()) return
      const receipt = approvalDecisionReceipt(result)
      setDecidedHere(true)
      setDecided({ id: a.id, title: receipt.title, runId: a.context.runId })
      if (!receipt.keepSelected) setSelectedId(following)
      focusAfterDecision(receipt.keepSelected ? a.id : following)
      const runId = a.context.runId
      toast[receipt.tone](receipt.title, {
        description: receipt.description,
        action: runId
          ? { label: "View run", onClick: () => { if (isCurrent()) router.push(`/runs/${runId}`) } }
          : undefined,
      })
    } catch (err) {
      if (!isCurrent()) return
      if (holdUnconfirmed(a, err)) return
      const message = err instanceof Error ? err.message : "Could not approve"
      if (loseAccess(err)) return
      if (ALREADY_DECIDED.test(message)) {
        await refresh()
        if (!isCurrent()) return
        setSelectedId(following)
        toast.info(ALREADY_DECIDED_NOTICE.title, { description: ALREADY_DECIDED_NOTICE.description })
        return
      }
      toast.error(message)
    } finally {
      setBusyId(null)
    }
  }

  const editThenApprove = async (a: Approval, parameters: Record<string, unknown>) => {
    if (!isCurrent() || busyId || a.status !== "pending") return
    setBusyId(a.id)
    try {
      await approvalsApi.edit(a.id, parameters, scope)
      if (!isCurrent()) return
    } catch (err) {
      if (!isCurrent()) return
      if (loseAccess(err)) { setBusyId(null); return }
      toast.error(err instanceof Error ? err.message : "Could not save the edit")
      setBusyId(null)
      return
    }
    setBusyId(null)
    setEditTarget(null)
    await approve(a)
  }

  const snooze = async (a: Approval, until: string | null) => {
    if (!isCurrent() || busyId || a.status !== "pending") return
    setBusyId(a.id)
    try {
      await approvalsApi.snooze(a.id, until, scope)
      if (!isCurrent()) return
      await refresh()
      if (!isCurrent()) return
      if (until) {
        if (!showSnoozed) setSelectedId(nextAfter(a.id))
        toast.success("Snoozed", {
          description: `It comes back ${formatDate(until, Date.now())}.`,
          action: { label: "Undo", onClick: () => { if (isCurrent()) void approvalsApi.snooze(a.id, null, scope).then(() => { if (isCurrent()) return refresh() }).catch((err) => { if (isCurrent() && !loseAccess(err)) toast.error(err instanceof Error ? err.message : "Could not undo snooze") }) } },
        })
      } else {
        toast.success("Back in the queue")
      }
    } catch (err) {
      if (!isCurrent()) return
      if (loseAccess(err)) return
      toast.error(err instanceof Error ? err.message : "Could not snooze")
    } finally {
      setBusyId(null)
    }
  }

  const delegate = async (a: Approval, userId: string, note: string) => {
    if (!isCurrent() || busyId || a.status !== "pending") return
    setBusyId(a.id)
    try {
      await approvalsApi.delegate(a.id, userId, note, scope)
      if (!isCurrent()) return
      await refresh()
      if (!isCurrent()) return
      setDelegateTarget(null)
      toast.success("Handed off", { description: "They were notified." })
    } catch (err) {
      if (!isCurrent()) return
      if (loseAccess(err)) return
      toast.error(err instanceof Error ? err.message : "Could not hand it off")
    } finally {
      setBusyId(null)
    }
  }

  const openReject = (a: Approval) => {
    if (!isCurrent() || busyId || a.status !== "pending") return
    setRejectReason("")
    setRejectTarget(a)
  }

  const reject = async () => {
    const a = rejectTarget
    const reason = rejectReason.trim()
    if (!a || busyId || !isCurrent()) return
    if (!reason) {
      toast.error("Add a reason so the requester knows what to change")
      return
    }
    const following = nextAfter(a.id)
    setBusyId(a.id)
    try {
      await approvalsApi.reject(a.id, { comment: reason }, scope)
      if (!isCurrent()) return
      // Core answered; a failed refresh doesn't change that, and the queue refreshes again by itself.
      await refresh().catch(() => undefined)
      if (!isCurrent()) return
      setDecidedHere(true)
      rejectedNext.current = { id: following }
      setRejectTarget(null)
      setSelectedId(following)
      toast.success("Rejected", { description: "Nothing ran. Your reason is saved." })
    } catch (err) {
      if (!isCurrent()) return
      if (holdUnconfirmed(a, err)) {
        setRejectTarget(null)
        return
      }
      const message = err instanceof Error ? err.message : "Could not reject"
      if (loseAccess(err)) return setRejectTarget(null)
      if (ALREADY_DECIDED.test(message)) {
        await refresh()
        if (!isCurrent()) return
        setRejectTarget(null)
        setSelectedId(following)
        toast.info(ALREADY_DECIDED_NOTICE.title, { description: ALREADY_DECIDED_NOTICE.description })
        return
      }
      toast.error(message)
    } finally {
      setBusyId(null)
    }
  }

  // Keyboard: J / K move through the list, A approves, R rejects with a reason.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.repeat && /^[ar]$/i.test(event.key) || event.metaKey || event.ctrlKey || event.altKey) return
      if (rejectTarget || editTarget || delegateTarget || isTypingTarget(event.target)) return
      if (document.querySelector('[role="dialog"][data-state="open"],[role="alertdialog"],[role="menu"]')) return
      const key = event.key.toLowerCase()
      if (key === "j" || key === "k") {
        if (visible.length === 0) return
        event.preventDefault()
        const step = key === "j" ? 1 : -1
        const idx = selectedIndex < 0 ? 0 : Math.min(visible.length - 1, Math.max(0, selectedIndex + step))
        select(visible[idx].id, true)
        return
      }
      if (!selected || selected.status !== "pending" || !canDecide(selected)) return
      if (key === "a") {
        event.preventDefault()
        if (reviewFirst && window.innerWidth < 1024) review()
        else if (!justReviewed) void approve(selected)
      } else if (key === "r") {
        event.preventDefault()
        openReject(selected)
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  })

  const summary = summarySentence(pending.length, breached.length)
  const historyTab = tab === "approved" || tab === "rejected"
  const loadError = historyTab ? historyError : pendingError
  const listLoading = (historyTab ? !historyData : !pendingData) && !loadError

  const tabButton = (id: QueueTab, label: string) => {
    const n = counts[id]
    return (
      <button
        type="button"
        className={cn("gv-tab", id === "breached" && (n ?? 0) > 0 && "sla")}
        data-tab={id}
        aria-pressed={tab === id}
        onClick={() => pickTab(id)}
      >
        <span className="n">{n == null ? <span className="ov-skel-n" role="img" aria-label="Loading" /> : n}</span>
        {label}
      </button>
    )
  }
  const waitingTabs = tab === "pending" || tab === "breached"

  if (accessLost)
    return (
      <WsPage className="dq">
        <header className="dq-head">
          <div className="dq-head-copy">
            <div className="gv-eyebrow">Governance</div>
            <h1>Approvals</h1>
          </div>
        </header>
        <p role="alert" className="ov-alert" ref={accessLostRef} tabIndex={-1}>
          <AlertTriangle size={16} aria-hidden />
          {accessLost} Ask a workspace owner to add you again, or switch to another workspace.
        </p>
      </WsPage>
    )

  const dockChange = selected ? changeSummary(selected) : null
  return (
    <WsPage className={cn("dq", selected?.status === "pending" && "dq-has-dock")}>
      <header className="dq-head">
        <div className="dq-head-copy">
          <div className="gv-eyebrow">Governance</div>
          <h1 ref={titleRef} tabIndex={-1}>Approvals</h1>
          <p className="dq-lead" aria-live="polite">
            {pendingData ? (
              <>
                {pending.length > 0 ? <span className="gv-ping dq-ping" aria-hidden /> : null}
                <span>
                  {pending.length || !paused.length ? (
                    <>
                      <strong className={cn(pending.length > 0 && "warn")}>{summary.lead}</strong>
                      {summary.rest}
                    </>
                  ) : null}
                  {paused.length ? ` ${paused.length === 1 ? "1 run has" : `${paused.length} runs have`} stopped partway for a decision.` : null}
                </span>
              </>
            ) : pendingError ? (
              "Couldn’t load approvals."
            ) : (
              "Loading approvals…"
            )}
          </p>
        </div>
        <div className="dq-head-tools">
          {pendingError ? (
            <span className="dq-fresh stale" role="status">
              <i aria-hidden />
              Could not refresh
            </span>
          ) : (
            <span className="dq-fresh">
              <i aria-hidden />
              {updatedLabel(lastUpdated, now)}
            </span>
          )}
          <button
            type="button"
            className="gv-iconbtn"
            aria-label="Refresh"
            onClick={() => void refresh()}
            disabled={refreshing}
          >
            <RefreshCw size={17} aria-hidden className={cn(refreshing && "ov-spin")} />
          </button>
          <Link className="gv-btn outline" href={POLICIES_HREF}>
            Approval policies
          </Link>
        </div>
      </header>

      <nav aria-label="Queue filters" className="gv-card gv-tabs">
        {tabButton("pending", "Pending decisions")}
        {tabButton("breached", "Overdue")}
        {tabButton("approved", "Approved")}
        {tabButton("rejected", "Rejected")}
      </nav>

      <div className="dq-split">
        <section className="dq-list" aria-label="Requests" data-review-surface="approvals-queue" ref={listRef}>
          <label className="gv-field">
            <Search size={16} aria-hidden />
            <input
              type="search"
              aria-label="Search requests"
              placeholder="Search requests"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <div className="dq-list-bar">
            <button
              type="button"
              className="ov-plain"
              onClick={() => setOldestFirst((v) => !v)}
              aria-label={`Sort: ${oldestFirst ? "oldest first" : "newest first"}. Change sort order`}
            >
              {oldestFirst ? "Oldest first" : "Newest first"}
            </button>
            {tab === "pending" && snoozed.length > 0 ? (
              <button
                type="button"
                className="ov-plain"
                aria-pressed={showSnoozed}
                onClick={() => setShowSnoozed((v) => !v)}
              >
                {snoozed.length} snoozed · {showSnoozed ? "Hide" : "Show"}
              </button>
            ) : null}
            {tab === "breached" ? (
              <button type="button" className="ov-plain" onClick={() => pickTab("pending")}>
                Overdue only · Show all
              </button>
            ) : null}
            <select
              className="ov-plain"
              aria-label="Filter by risk"
              value={risk}
              onChange={(e) => setRisk(e.target.value as RiskLevel | "all")}
            >
              <option value="all">Risk: all</option>
              <option value="high">Risk: high</option>
              <option value="medium">Risk: medium</option>
              <option value="low">Risk: low</option>
            </select>
          </div>

          {loadError ? (
            <div className="ov-alert" role="status">
              Couldn’t load the latest requests. This list may be out of date.
            </div>
          ) : null}

          {listLoading ? (
            <div className="gv-card dq-empty" aria-label="Loading requests">
              <span>Loading requests…</span>
            </div>
          ) : visible.length === 0 && filtersOn && base.length > 0 ? (
            <div className="gv-card dq-empty">
              <b>No requests match this filter</b>
              <button
                type="button"
                className="ov-linkbtn"
                onClick={() => {
                  setQuery("")
                  setRisk("all")
                }}
              >
                Clear filters
              </button>
            </div>
          ) : (
            <>
              {tab === "pending" ? paused.map((run) => (
                <Link key={run.runId} className="gv-item dq-item" href={`/runs/${encodeURIComponent(run.runId)}`} data-paused-run="">
                  <span className="dq-item-meta">Stopped partway</span>
                  <span className="dq-item-t">{run.name}</span>
                  <span className="dq-item-change">
                    {run.step ? `Waiting at “${run.step}”. ` : ""}The rest of this run waits for a decision. Open the run to see what it has done and decide.
                  </span>
                </Link>
              )) : null}
              {visible.map((a) => (
                <RequestItem
                  key={a.id}
                  approval={a}
                  now={now}
                  selected={selected?.id === a.id}
                  onSelect={() => {
                    select(a.id)
                    if (window.matchMedia?.("(max-width: 900px)").matches) {
                      detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
                    }
                  }}
                  registerRef={(node) => {
                    if (node) itemRefs.current.set(a.id, node)
                    else itemRefs.current.delete(a.id)
                  }}
                />
              ))}
              {waitingTabs && pending.length > 0 ? (
                <div className="gv-card dq-zero">
                  <WsArt
                    src="/illustrations/ws-approvals-inbox-tray.svg"
                    alt=""
                    status={`${pending.length} ${pending.length === 1 ? "request" : "requests"} waiting`}
                    tone="amber"
                  />
                </div>
              ) : waitingTabs && !(tab === "pending" && paused.length) ? (
                <div className="gv-card dq-zero">
                  <WsArt
                    src="/illustrations/moment-inbox-zero.svg"
                    alt=""
                    status="All clear"
                    tone="green"
                  />
                  <b>Nothing to approve</b>
                  <span>Requests appear here when a run or agent needs a decision.</span>
                </div>
              ) : visible.length === 0 && !waitingTabs ? (
                <div className="gv-card dq-empty">
                  <b>{tab === "approved" ? "Nothing approved yet" : "Nothing rejected"}</b>
                  <span>
                    {tab === "approved"
                      ? "Approved requests appear here."
                      : "Rejected requests and their reasons appear here."}
                  </span>
                </div>
              ) : null}
            </>
          )}
        </section>

        <div className="dq-detail" ref={detailRef}>
          {selected ? (
            <DetailPane
              key={selected.id}
              approval={selected}
              reviewFirst={reviewFirst}
              onReview={review}
              now={now}
              busy={busyId === selected.id}
              canDecide={canDecide(selected)}
              canApprove={canApprove(selected)}
              unconfirmed={unconfirmed.has(selected.id)}
              onApprove={() => void approve(selected)}
              onReject={() => openReject(selected)}
              onEditApprove={() => setEditTarget(selected)}
              onSnooze={(until) => void snooze(selected, until)}
              onDelegate={() => setDelegateTarget(selected)}
              meId={userId}
              onBack={() => listRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })}
              approvedCount={counts.approved}
              onHistory={() => pickTab("approved")}
            />
          ) : missing && decided?.id === selectedId ? (
            <div className="gv-card dq-placeholder">
              <b>Your decision is recorded. {decided.title}.</b>
              <span>Open the run to see whether it finished.</span>
              {decided.runId ? <Link className="gv-btn primary" href={`/runs/${encodeURIComponent(decided.runId)}`}>View the run</Link> : null}
            </div>
          ) : missing ? (
            <div className="gv-card dq-placeholder" role="status">
              <b>That request isn&rsquo;t waiting here</b>
              <span>
                {gone && !linkOpen ? "It was decided or moved while you had it open. " : "It may already be decided, or be in another workspace. "}
                {/* Someone else can decide the next request while this person decides the one before it. */}
                {decidedHere ? "" : "Nothing was decided on this page."}{visible.length ? " Pick a request from the list to continue." : ""}
              </span>
            </div>
          ) : listLoading || linkOpen ? null : (
            <div className="gv-card dq-placeholder">
              <b>{tab === "pending" && paused.length ? "Open a run to decide" : waitingTabs ? "Nothing is waiting" : "No request to show"}</b>
              {waitingTabs ? <Link href="/activity">See what Gravitre has done</Link> : null}
            </div>
          )}
        </div>
      </div>

      {selected?.status === "pending" && canDecide(selected) ? (
        <div className="dq-dock" data-testid="approval-mobile-actions" data-gravitre-mobile-action-dock>
          {/* The dock stays on screen while the request may not: say what these buttons decide. */}
          <div className="dq-dock-what">
            {canApprove(selected) ? null : <p className="who">{whoDecides(selected)}</p>}
            <p ref={dockTextRef} className={canApprove(selected) ? undefined : "short"}>
              <b>{canApprove(selected) ? "What will change" : "If approved"}{dockChange && dockChange.lines.length > 1 ? (dockChange.partial ? " (first of several)" : ` (1 of ${dockChange.lines.length})`) : ""}:</b>{" "}
              {dockChange?.lines[0] ?? dockChange?.note}
              {dockChange?.lines.length === 1 && dockChange.note ? `. ${dockChange.note}` : ""}
            </p>
            <span className="more">
              {canApprove(selected) && reviewFirst ? null : (
                <button type="button" className="ov-linkbtn" onClick={review}>
                  Full details
                </button>
              )}
              {dockCut ? <small>Shortened here</small> : null}
            </span>
          </div>
          {canApprove(selected) && reviewFirst ? (
            <button type="button" className="ov-btn dark" data-review-cta="review" disabled={Boolean(busyId)} onClick={review}>
              {toReview}
            </button>
          ) : canApprove(selected) ? (
            <button
              type="button"
              className="ov-btn dark"
              data-review-cta="approve"
              disabled={Boolean(busyId)}
              aria-disabled={justReviewed ? true : undefined}
              // The second tap of a double tap must not take focus from the details either.
              onMouseDown={(event) => { if (justReviewed) event.preventDefault() }}
              onClick={() => { if (!justReviewed) void approve(selected) }}
            >
              Approve
            </button>
          ) : null}
          <button
            type="button"
            className="ov-btn danger"
            disabled={Boolean(busyId)}
            onClick={() => openReject(selected)}
          >
            Reject
          </button>
        </div>
      ) : null}

      {editTarget ? (
        <EditApproveDialog
          approval={editTarget}
          open
          busy={busyId === editTarget.id}
          onOpenChange={(open) => !open && setEditTarget(null)}
          onSubmit={(parameters) => void editThenApprove(editTarget, parameters)}
        />
      ) : null}
      {delegateTarget ? (
        <DelegateDialog
          approval={delegateTarget}
          open
          busy={busyId === delegateTarget.id}
          onOpenChange={(open) => !open && setDelegateTarget(null)}
          onSubmit={(userId, note) => void delegate(delegateTarget, userId, note)}
        />
      ) : null}

      <AlertDialog open={Boolean(rejectTarget)} onOpenChange={(open) => !open && !busyId && setRejectTarget(null)}>
        <AlertDialogContent
          onCloseAutoFocus={(event) => {
            if (!rejectedNext.current) return
            event.preventDefault()
            const { id } = rejectedNext.current
            rejectedNext.current = null
            ;((id && itemRefs.current.get(id)) || titleRef.current)?.focus()
          }}
        >
          <AlertDialogHeader>
            <AlertDialogTitle>Reject this request?</AlertDialogTitle>
            <AlertDialogDescription>
              Nothing will run. Say why, so the person who asked knows what to change.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <Textarea
            aria-label="Reason for rejecting"
            placeholder="For example: wrong list, use the Q3 segment instead"
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            autoFocus
            rows={4}
          />
          <AlertDialogFooter>
            <AlertDialogCancel disabled={Boolean(busyId)}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              disabled={Boolean(busyId) || !rejectReason.trim()}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={(e) => {
                e.preventDefault()
                void reject()
              }}
            >
              {busyId ? "Rejecting..." : "Reject"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </WsPage>
  )
}

function RequestItem({
  approval: a,
  now,
  selected,
  onSelect,
  registerRef,
}: {
  approval: Approval
  now: number
  selected: boolean
  onSelect: () => void
  registerRef: (node: HTMLButtonElement | null) => void
}) {
  const sla = slaLine(a, now)
  const env = environmentLabel(a.environment)
  const decided = a.status !== "pending"
  const change = changeLine(a)
  const testRun = Boolean(env) && a.environment !== "production"
  const highRisk = a.context.riskLevel === "high"
  const chips = testRun || highRisk || Boolean(a.delegatedTo) || Boolean(a.editedAt)
  const meta = decided
    ? [a.status === "approved" ? "Approved" : "Rejected", formatDate(a.reviewedAt ?? a.requestedAt, now)]
    : isSnoozed(a, now)
      ? [`Snoozed until ${formatDate(a.snoozedUntil, now)}`]
      : [sla ? sla.text : "Waiting", sla ? null : formatDate(a.requestedAt, now)]
  return (
    <button
      type="button"
      ref={registerRef}
      className="gv-item dq-item"
      aria-current={selected ? "true" : undefined}
      data-path-waiting={a.status === "pending" ? "1" : "0"}
      data-path-run-id={a.context.runId ?? undefined}
      onClick={onSelect}
    >
      <span className={cn("dq-item-meta", sla?.breached && "hot")}>
        {sla?.breached ? <AlertTriangle size={14} aria-hidden /> : null}
        {meta.filter(Boolean).join(" · ")}
      </span>
      <span className="dq-item-t">{change ?? a.title}</span>
      {change && change !== a.title ? <span className="dq-item-change">{a.title}</span> : null}
      {chips ? (
        <span className="dq-chips">
          {testRun ? <span className="gv-pill neutral">{env}</span> : null}
          {highRisk ? <span className="gv-pill red">High risk</span> : null}
          {a.delegatedTo ? <span className="gv-pill outline">Handed to {a.delegatedTo}</span> : null}
          {a.editedAt ? <span className="gv-pill outline">Edited</span> : null}
        </span>
      ) : null}
      <span className="dq-item-by">
        <span className="dq-ava" aria-hidden>
          {initialsOf(a.requestedBy)}
        </span>
        {a.requestedBy}
      </span>
    </button>
  )
}

function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return "?"
  return (parts.length === 1 ? parts[0].slice(0, 2) : `${parts[0][0]}${parts[parts.length - 1][0]}`).toUpperCase()
}

/** Opens everything Gravitre knows about the request and moves there, so a keyboard or screen reader lands on it too. */
function showDetails() {
  const more = document.getElementById("approval-more-details")
  if (more instanceof HTMLDetailsElement) more.open = true
  const heading = document.getElementById("approval-details")
  heading?.focus({ preventScroll: true })
  heading?.scrollIntoView({ block: "start" })
}

function DetailPane({
  approval: a,
  now,
  busy,
  canDecide,
  canApprove,
  unconfirmed,
  onApprove,
  onReject,
  reviewFirst,
  onReview,
  onEditApprove,
  onSnooze,
  onDelegate,
  meId,
  onBack,
  approvedCount,
  onHistory,
}: {
  approval: Approval
  now: number
  busy: boolean
  canDecide: boolean
  canApprove: boolean
  unconfirmed: boolean
  onApprove: () => void
  onReject: () => void
  /** The phone bar asks for the full change to be read before Approve. */
  reviewFirst: boolean
  onReview: () => void
  onEditApprove: () => void
  onSnooze: (until: string | null) => void
  onDelegate: () => void
  meId: string | null
  onBack: () => void
  approvedCount: number | null
  onHistory: () => void
}) {
  const snoozedNow = isSnoozed(a, now)
  const unconfirmedRef = useRef<HTMLParagraphElement | null>(null)
  // The control that was pressed is now disabled or gone: move focus to the notice that explains why.
  useEffect(() => {
    if (unconfirmed) unconfirmedRef.current?.focus()
  }, [unconfirmed])
  const handedToMe = Boolean(meId && a.delegatedToId === meId)
  const pending = a.status === "pending"
  const pastSla = isPastSla(a, now)
  const runId = a.context.runId
  const conversationId = a.context.conversationId
  const rows = whatWillHappen(a)
  const policy = policyCopy(a)
  const events = activity(a, now)
  const exact = exactRequest(a)
  const sla = slaLine(a, now)
  const change = changeLine(a)
  const changes = changeSummary(a)
  const headline = change ?? a.title
  const planHeading = pending ? "What Gravitre will do" : a.status === "approved" ? "What was approved" : "What was asked for"
  const more = rows.filter((r) => MORE_TERMS.has(r.term))
  // What will change stays in the open. A single change that is already the headline isn't said twice.
  const shown = rows.filter((r) => !MORE_TERMS.has(r.term) && r.term !== "Run" && r.value !== headline)
  const asked = [a.requestedBy === "Gravitre" ? "Gravitre asked" : `${meId && a.requestedById === meId ? "You" : a.requestedBy} asked`, timeAgo(a.requestedAt, now)].filter(Boolean).join(" ")
  const need = a.requiredApprovals ?? 0

  const copyLink = async () => {
    const url = `${window.location.origin}/approvals?id=${encodeURIComponent(a.id)}`
    try {
      await navigator.clipboard.writeText(url)
      toast.success("Link copied")
    } catch {
      toast.error("Could not copy the link")
    }
  }

  return (
    <article className="gv-card gv-rise dq-card" aria-label={headline} data-review-surface="approvals-inspect">
      <button type="button" className="ov-linkbtn ov-back" onClick={onBack}>
        Back to the list
      </button>
      <div className={cn("dq-card-head", pending ? "waiting" : a.status)}>
        <div className="dq-card-copy">
          <div className="dq-chips">
            {pending ? (
              <span className="gv-pill amber">
                <span className="gv-ping dq-ping sm" aria-hidden />
                {whoDecides(a)}
              </span>
            ) : a.status === "approved" ? (
              <span className="gv-pill brand">
                <Check size={14} strokeWidth={2.6} aria-hidden />
                Approved
              </span>
            ) : (
              <span className="gv-pill red">Rejected</span>
            )}
            {pending && pastSla ? <span className="gv-pill red">Overdue</span> : null}
            {pending && a.environment ? <span className="gv-pill outline">In {environmentLabel(a.environment)}</span> : null}
            {snoozedNow ? (
              <span className="gv-pill neutral">
                <Clock size={13} aria-hidden />
                Snoozed until {formatDate(a.snoozedUntil, now)}
              </span>
            ) : null}
            {a.delegatedTo ? (
              <span className={cn("gv-pill", handedToMe ? "brand" : "outline")}>
                {handedToMe ? "Handed to you" : `Handed to ${a.delegatedTo}`}
                {a.delegatedBy ? ` by ${a.delegatedBy}` : ""}
              </span>
            ) : null}
            {a.editedAt ? (
              <span className="gv-pill outline">
                <PenLine size={13} aria-hidden />
                Edited{a.editedBy ? ` by ${a.editedBy}` : ""}
              </span>
            ) : null}
          </div>
          <h2>{headline}</h2>
          <p>{asked}{headline !== a.title ? `, in ${a.title}` : ""}.</p>
          {need > 1 ? <p>{a.approvalsReceived ?? 0} of {need} approvals so far.</p> : null}
          {!change && a.description && a.description !== a.title ? <p>{a.description}</p> : null}
        </div>
        <WsArt
          className="gv-hide-sm dq-card-art"
          src="/illustrations/ws-approvals-request-waiting.svg"
          alt="A person thinking at their desk while a request waits"
          status={pending ? (pastSla ? "Overdue" : "Waiting") : decidedByLine(a, now)}
          tone={pending ? (pastSla ? "red" : "amber") : a.status === "approved" ? "green" : "red"}
        />
      </div>

      {unconfirmed ? (
        <p ref={unconfirmedRef} tabIndex={-1} role="status" className="ov-alert">
          <AlertTriangle size={16} aria-hidden />
          {UNCONFIRMED_DECISION_NOTICE}
        </p>
      ) : null}
      {busy ? <p role="status" className="dq-working">Saving your decision…</p> : null}
      {pending ? (
        <section className={cn("dq-change", (changes.lines.length > 1 || changes.partial) && "wide")} data-change-summary="" aria-label="What will change">
          <h3>What will change</h3>
          {changes.lines.length ? (
            <ul>
              {changes.lines.map((line, i) => <li key={`${i}-${line}`}>{line}</li>)}
            </ul>
          ) : null}
          {changes.note ? <p>{changes.note}</p> : null}
          <button type="button" className="ov-linkbtn" onClick={onReview}>See full details</button>
        </section>
      ) : null}
      <div className={cn("dq-actions", reviewFirst && "review-first")}>
        {pending ? (
          <>
            {!approveOffered(a) ? null : (
              <button
                type="button"
                className="gv-btn primary dq-approve"
                data-review-cta="approve"
                // Stays focusable while it works: a disabled button would drop the keyboard's place.
                disabled={!canApprove && !busy}
                aria-disabled={busy || undefined}
                onClick={() => { if (!busy) onApprove() }}
              >
                {busy ? "Working…" : "Approve"} <span className="gv-kbd">A</span>
              </button>
            )}
            {a.editableParameters && approveOffered(a) ? (
              <button type="button" className="gv-btn outline dq-approve" disabled={busy || !canDecide} onClick={onEditApprove}>
                <PenLine size={16} aria-hidden />
                Edit, then approve
              </button>
            ) : null}
            <button type="button" className="gv-btn danger" disabled={busy || !canDecide} onClick={onReject}>
              Reject <span className="gv-kbd">R</span>
            </button>
          </>
        ) : null}
        {runId ? (
          <Link className={cn("gv-btn", pending ? "outline" : "primary")} href={`/runs/${encodeURIComponent(runId)}`}>
            View the run
          </Link>
        ) : null}
        {a.context.goalId ? (
          <Link className="gv-btn outline" href={`/goals/${encodeURIComponent(a.context.goalId)}`}>
            Open the Goal
          </Link>
        ) : null}
        <AskGravitreSummonButton
          className="gv-btn outline"
          selected={{ kind: "approval", id: a.id, label: a.title }}
          label="Ask about this"
        />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button type="button" className="gv-iconbtn dq-more" aria-label="More actions">
              <MoreHorizontal size={18} aria-hidden />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-56">
            {conversationId ? (
              <DropdownMenuItem asChild>
                <Link href={`/ai?c=${encodeURIComponent(conversationId)}`}>Open the conversation</Link>
              </DropdownMenuItem>
            ) : null}
            <DropdownMenuItem onSelect={() => void copyLink()}>Copy link to this request</DropdownMenuItem>
            {pending && canDecide ? (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={onDelegate}>
                  <UserRoundPlus size={15} aria-hidden />
                  {a.delegatedTo ? "Hand to someone else" : "Hand to a teammate"}
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuLabel>Snooze</DropdownMenuLabel>
                {snoozedNow ? (
                  <DropdownMenuItem onSelect={() => onSnooze(null)}>Bring back now</DropdownMenuItem>
                ) : null}
                {snoozeOptions(now).map((o) => (
                  <DropdownMenuItem key={o.label} onSelect={() => onSnooze(o.until)}>
                    <Clock size={15} aria-hidden />
                    {o.label}
                  </DropdownMenuItem>
                ))}
              </>
            ) : null}
          </DropdownMenuContent>
        </DropdownMenu>
        {pending ? (
          <p className="dq-lock">
            <Lock size={14} aria-hidden />
            {!(canDecide || unconfirmed)
              ? "Your role can't decide this request. Someone who can approve has to."
              : !approveOffered(a) ? cannotApproveNote(a, meId) : lockNote(a)}
            {a.editableParameters == null && a.editBlockedReason && canApprove ? ` ${a.editBlockedReason}` : ""}
          </p>
        ) : null}
        {pending && a.delegateNote ? (
          <p className="dq-lock">
            <UserRoundPlus size={14} aria-hidden />
            {a.delegatedBy ? `${a.delegatedBy}: ` : ""}&ldquo;{a.delegateNote}&rdquo;
          </p>
        ) : a.reviewComment ? (
          <p className="dq-lock">Reason given: &ldquo;{a.reviewComment}&rdquo;</p>
        ) : null}
      </div>

      <section className="dq-plan">
        <h3 id="approval-details" tabIndex={-1}>{planHeading}</h3>
        {a.steps.length ? (
          <ol className="dq-steps" aria-label={planHeading}>
            {a.steps.map((st, i) => (
              <li key={`${i}-${st.text}`}>
                <span className="n">{i + 1}</span>
                <span className="b">
                  <b>{st.text}</b>
                  {st.app ? <span>{appName(st.app)}</span> : null}
                </span>
                <span className={cn("gv-pill", st.access === "write" || st.mayChange ? "amber" : "neutral")}>
                  {st.access === "write" ? "Changes" : st.mayChange ? "May change" : "Reads"}
                </span>
              </li>
            ))}
          </ol>
        ) : null}
        {shown.length ? (
          <dl className="gv-dl">
            {shown.map((r, i) => (
              <Fragment key={`${i}-${r.term}`}>
                <dt>{r.term}</dt>
                <dd>{r.href ? <Link href={r.href}>{r.value}</Link> : r.value}</dd>
              </Fragment>
            ))}
          </dl>
        ) : null}
        {pending && changes.partial && changes.note ? <p className="dq-muted">{changes.note}</p> : null}
        {!a.steps.length && !shown.length ? (
          <p className="dq-muted">This request doesn&rsquo;t say what it will change. Ask the person who sent it before you approve.</p>
        ) : null}
      </section>

      <details className="dq-raw" id="approval-more-details">
        <summary>More details</summary>
        <div className="dq-cols">
          <section>
            <h3>Why it needs approval</h3>
            <div className="dq-policy">
              <ShieldCheck size={20} aria-hidden />
              <div>
                <strong>{policy?.title ?? policyLine(a)}</strong>
                {policy?.body ? <div>{policy.body}</div> : null}
                {a.context.riskLevel ? <div>{riskLabel(a.context.riskLevel)}.</div> : null}
                <Link href={POLICIES_HREF}>Review policy</Link>
              </div>
            </div>
            {more.length ? (
              <dl className="gv-dl dq-more-rows">
                {more.map((r) => (
                  <Fragment key={r.term}>
                    <dt>{r.term}</dt>
                    <dd>{r.href ? <Link href={r.href}>{r.value}</Link> : r.value}</dd>
                  </Fragment>
                ))}
              </dl>
            ) : null}
            {exact ? (
              <details className="dq-raw">
                <summary>Exact values</summary>
                <p className="dq-muted">The values in this request, including record IDs.</p>
                <pre tabIndex={0} aria-label="Exact values">{exact.split("\n").map((line, i) => <span key={i}>{line}</span>)}</pre>
              </details>
            ) : null}
            <SupportReference ids={{ Request: a.id, Run: runId, Workflow: a.context.workflowId }} />
          </section>
          <section>
            <h3>History</h3>
            <ol className="dq-timeline">
              {events.map((e) => (
                <li key={e.key} className={e.tone}>
                  <span className="dot" aria-hidden />
                  <div className="t">{e.title}</div>
                  {e.detail ? <div className="d">{e.detail}</div> : null}
                </li>
              ))}
            </ol>
          </section>
        </div>
      </details>

      <div className="dq-foot">
        <span>
          <span className="gv-kbd">J</span> <span className="gv-kbd">K</span> Next and previous
        </span>
        {pending && canApprove ? (
          <span>
            <span className="gv-kbd">A</span> Approve
          </span>
        ) : null}
        {pending && canDecide ? (
          <span>
            <span className="gv-kbd">R</span> Reject with a reason
          </span>
        ) : null}
        {approvedCount != null ? (
          <button type="button" className="dq-history" onClick={onHistory}>
            View {approvedCount} approved
          </button>
        ) : null}
      </div>
    </article>
  )
}
