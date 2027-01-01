"use client"

import { NoWorkspace } from "@/components/gravitre/no-workspace"
import { useWorkspaceLookup } from "@/lib/use-workspace-lookup"
import { stillLoading } from "@/lib/still-loading"
import { personName } from "@/lib/display-names"
import { useCallback, useEffect, useMemo, useState } from "react"
import Link from "next/link"
import useSWR from "swr"
import { toast } from "@/components/agents/overlays/toast"
import { LayoutList, Plus, RefreshCw, Search, SquareKanban } from "lucide-react"
import { PageHero } from "@/components/gravitre/page-hero"
import { AppShell } from "@/components/gravitre/app-shell"
import { WsPage } from "@/components/workspace/ws-page"
import { WsArt } from "@/components/workspace/ws-art"
import { useWorkforce } from "@/hooks/use-workforce"
import { GoalWorkflowWizard, type GoalPrefill } from "@/components/gravitre/goal-workflow-wizard"
import { takeSuggestedGoal } from "@/lib/goal-suggestion"
import { GoalBoardCard } from "@/components/goals/goal-card"
import { GoalRow } from "@/components/goals/goal-row"
import { GoalPromotionDialog } from "@/components/goals/goal-promotion-dialog"
import { MeasuredGoalDialog } from "@/components/goals/measured-goal-dialog"
import { apiFetch, fetcher as apiFetcher } from "@/lib/fetcher"
import { objectivesApi } from "@/lib/api"
import { useActiveWorkspaceScope, useApprovalWorkspace } from "@/lib/use-approval-workspace"
import { useOrgAdmin } from "@/lib/use-org-admin"
import { isMeasured, lifecycleAllowed, overviewStats, pendingApprovals, type ProgressRead } from "@/lib/goals/goals-overview"
import {
  fetchGoalList,
  GOALS_REFRESH_KEY,
  type GoalRecord,
  type GoalStatus,
} from "@/lib/goals-list"
import { ASSIGNMENTS_REFRESH_KEY, fetchAssignmentList } from "@/lib/assignments-list"
import {
  GOAL_STATUS_TABS,
  GOAL_TEMPLATES,
  type GoalTemplate,
  departmentLabel,
  findRelatedAssignment,
  goalMetrics,
  goalStatusOf,
  priorityRank,
} from "@/lib/goal-insights"
import { cn } from "@/lib/utils"
import "@/components/goals/goals.css"
import type { AgentDepartmentId } from "@/components/agents/fleet-v4/types"
import { pausedRuns } from "@/lib/paused-runs"

/** Goal departments mapped to the roster's departments, for template agent counts. */
const TEMPLATE_ROSTER_DEPT: Partial<Record<GoalTemplate["department"], AgentDepartmentId>> = {
  sales: "sales",
  marketing: "marketing",
  support: "customer_success",
  operations: "operations",
  finance: "finance",
  engineering: "engineering",
}

type Tab = GoalStatus | "unreported"
type Sort = "recent" | "due" | "priority"

const HOW_IT_RUNS = [
  { t: "Say the result you want", d: "One sentence, one number, one date." },
  { t: "Gravitre drafts a plan", d: "You choose what to start." },
  { t: "Changes wait for approval", d: "Nothing in your apps changes before that." },
  { t: "Confirmed results count", d: "A finished run counts only once your app shows the change." },
]

function dueTime(goal: GoalRecord): number {
  const due = goalMetrics(goal).dueDate
  const t = due ? Date.parse(due) : Number.NaN
  return Number.isFinite(t) ? t : Number.POSITIVE_INFINITY
}

const CADENCE_LABEL: Record<string, string> = {
  once: "one time",
  daily: "daily",
  weekly: "weekly",
  monthly: "monthly",
  ongoing: "always on",
}

const TEMPLATE_ART = new Set(GOAL_TEMPLATES.map((t) => t.illustration))

async function fetchGoalTemplates(): Promise<GoalTemplate[]> {
  const response = await apiFetch("/api/goals/templates")
  if (!response.ok) return []
  const body = (await response.json()) as { templates?: Partial<GoalTemplate>[] }
  return (body.templates ?? [])
    .filter((t): t is GoalTemplate => Boolean(t.id && t.objective && t.department))
    .map((t) => ({ ...t, illustration: TEMPLATE_ART.has(t.illustration) ? t.illustration : "goal-template-marketing" }))
}

export default function GoalsPage() {
  const [search, setSearch] = useState("")
  const [department, setDepartment] = useState("")
  const [order, setOrder] = useState<Sort>("recent")
  const [view, setView] = useState<"list" | "board">("list")
  const [picked, setPicked] = useState<Tab | null>(null)
  const [wizardOpen, setWizardOpen] = useState(false)
  const [measuredOpen, setMeasuredOpen] = useState(false)
  const workforce = useWorkforce()
  // Templates and their cadence come from GET /api/goals/templates; the built-in list is the fallback.
  const { data: templateData } = useSWR("goal-templates", fetchGoalTemplates, { revalidateOnFocus: false })
  const templates = templateData?.length ? templateData : GOAL_TEMPLATES
  /** Real agent count for a template's department and its cadence, e.g. "3 Marketing agents · weekly". */
  const templateChip = (t: GoalTemplate) => {
    const roster = TEMPLATE_ROSTER_DEPT[t.department]
    const n = roster ? workforce.byDepartment(roster) : null
    const cadence = t.frequency ? CADENCE_LABEL[t.frequency] ?? t.frequency : null
    const agents =
      n == null
        ? null
        : n === 0
          ? `No ${departmentLabel(t.department)} agents yet`
          : `${n} ${departmentLabel(t.department)} ${n === 1 ? "agent" : "agents"}`
    return [agents, cadence].filter(Boolean).join(" · ") || null
  }
  const [editing, setEditing] = useState<GoalRecord | null>(null)
  const [template, setTemplate] = useState<GoalPrefill | null>(null)
  useEffect(() => {
    const suggested = takeSuggestedGoal()
    if (!suggested) return
    setEditing(null)
    setTemplate(suggested)
    setWizardOpen(true)
  }, [])
  // Every read on this page is keyed by user, workspace and environment and pinned to that scope,
  // so a switch never shows one workspace's goals, numbers or decisions in another.
  const { identity, signedInAs, loading: signingIn } = useApprovalWorkspace()
  const { orgId, retry: retryWorkspace } = useWorkspaceLookup(signedInAs)
  // Also when the last one was lost while this page was open: the lookup still holds it, the workspace itself is gone.
  const noWorkspace = Boolean(signedInAs) && !signingIn && !identity && orgId !== undefined
  const { scope } = useActiveWorkspaceScope(identity)
  const { isAdmin } = useOrgAdmin()
  const [promoting, setPromoting] = useState<GoalRecord | null>(null)
  const { data, error, isLoading, isValidating, mutate } = useSWR(
    identity && scope ? ([GOALS_REFRESH_KEY, identity.userId, identity.workspace] as const) : null,
    () => fetchGoalList(scope),
    { refreshInterval: 30_000, keepPreviousData: false },
  )
  const allGoals = useMemo(() => data ?? [], [data])
  const { data: assignments } = useSWR(
    allGoals.length > 0 ? ASSIGNMENTS_REFRESH_KEY : null,
    fetchAssignmentList,
    { revalidateOnFocus: false },
  )

  // Verified progress for measured goals, read once for the page and keyed by workspace so a
  // switch never shows one workspace's numbers in another.
  const measuredIds = useMemo(() => allGoals.filter(isMeasured).map((g) => g.id).sort().slice(0, 40), [allGoals])
  const { data: progressData } = useSWR(
    identity && scope && measuredIds.length ? (["goals-progress", identity.userId, identity.workspace, measuredIds.join(",")] as const) : null,
    async () => {
      const settled = await Promise.allSettled(measuredIds.map((id) => objectivesApi.progress(id, scope)))
      return Object.fromEntries(
        settled.map((r, i): [string, ProgressRead] => [measuredIds[i], r.status === "fulfilled" ? { state: "loaded", progress: r.value } : { state: "failed" }]),
      )
    },
    { refreshInterval: 60_000, keepPreviousData: false },
  )
  const reads: Record<string, ProgressRead> = progressData ?? {}
  const readOf = (goal: GoalRecord): ProgressRead | undefined => (isMeasured(goal) ? (reads[goal.id] ?? { state: "loading" }) : undefined)
  const stats = overviewStats(allGoals, reads)
  // The approvals queue's own key and scoped read (see useApprovalWorkspaceQueue): one cache entry.
  const { data: approvalsData } = useSWR(
    identity && scope ? (["/api/approvals", identity.userId, identity.workspace] as const) : null,
    ([url]: readonly [string, string, string]) => apiFetcher<unknown>(url, { workspaceScope: scope }),
    { revalidateOnFocus: false, refreshInterval: 60_000, keepPreviousData: false },
  )
  const waiting = [
    ...(pendingApprovals(approvalsData) ?? []).map((a) => ({ id: a.id, href: `/approvals?id=${encodeURIComponent(a.id)}`, title: a.title, from: a.requestedBy })),
    ...pausedRuns(approvalsData).map((r) => ({ id: r.runId, href: `/runs/${encodeURIComponent(r.runId)}`, title: `${r.name}, stopped partway`, from: null })),
  ]

  const countOf = useCallback(
    (status: Tab) => allGoals.filter((g) => goalStatusOf(g) === status).length,
    [allGoals],
  )
  const tabs = [
    ...GOAL_STATUS_TABS,
    ...(countOf("unreported") > 0
      ? [{ id: "unreported" as const, label: "Not reported", heading: "Status not reported", hint: "These goals did not report a status" }]
      : []),
  ]
  const defaultTab: Tab =
    countOf("active") > 0
      ? "active"
      : (tabs.find((t) => countOf(t.id) > 0)?.id ?? "active")
  const tab: Tab = picked ?? defaultTab
  const tabInfo = tabs.find((t) => t.id === tab) ?? tabs[0]

  const departments = [
    ...new Set(
      allGoals
        .map((g) => departmentLabel(g.department))
        .filter((v): v is string => Boolean(v)),
    ),
  ].sort()

  const matchesFilters = (goal: GoalRecord) =>
    (!department || departmentLabel(goal.department) === department) &&
    `${goal.objective} ${goal.department ?? ""} ${goal.category ?? ""}`
      .toLowerCase()
      .includes(search.trim().toLowerCase())
  const sortGoals = (list: GoalRecord[]) =>
    [...list].sort((a, b) => {
      if (order === "priority") {
        const diff = priorityRank(a.priority) - priorityRank(b.priority)
        if (diff !== 0) return diff
      }
      if (order === "due") {
        const da = dueTime(a)
        const db = dueTime(b)
        if (da !== db) return da < db ? -1 : 1
      }
      return (Date.parse(b.createdAt ?? "") || 0) - (Date.parse(a.createdAt ?? "") || 0)
    })
  const filtered = sortGoals(allGoals.filter(matchesFilters))
  const visible = filtered.filter((g) => goalStatusOf(g) === tab)
  const filtersOn = Boolean(search.trim() || department)

  const refreshGoals = useCallback(() => {
    void mutate()
  }, [mutate])

  function openNew(next: GoalPrefill | null = null) {
    setEditing(null)
    setTemplate(next)
    setWizardOpen(true)
  }
  function openContinue(goal: GoalRecord) {
    setTemplate(null)
    setEditing(goal)
    setWizardOpen(true)
  }
  async function setGoalStatus(goal: GoalRecord, status: GoalStatus) {
    if (!lifecycleAllowed(goal)) throw new Error("Gravitre can't change the status of a measured goal yet.")
    if (!scope) throw new Error("Your workspace isn't ready yet. Try again in a moment.")
    const response = await apiFetch(`/api/goals/${encodeURIComponent(goal.id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
      workspaceScope: scope,
    })
    if (!response.ok) throw new Error("Could not update this goal. Try again.")
    toast.success(
      status === "paused"
        ? "Goal paused"
        : status === "active"
          ? "Goal resumed"
          : status === "completed"
            ? "Goal marked completed"
            : status === "cancelled"
              ? "Goal cancelled"
              : "Goal reopened as a draft",
    )
    await mutate()
  }

  return (
    <AppShell>
      <WsPage>
        <PageHero
          className="go-hero"
          art="moment-milestone"
          eyebrow="Goals"
          title="Goals"
          description="Say the result you want. Gravitre plans the work and tracks confirmed progress."
          actions={
            <>
              <button type="button" className="gv-btn dark" onClick={() => setMeasuredOpen(true)}>
                <Plus className="size-[18px]" aria-hidden />
                Set a measured goal
              </button>
              <button type="button" className="gv-btn outline" onClick={() => openNew()}>
                Draft a goal
              </button>
              <a className="gv-btn outline go-hide-sm" href="#templates">
                Templates
              </a>
              <button
                type="button"
                className="gv-iconbtn go-hide-sm"
                aria-label="Refresh goals"
                disabled={isValidating}
                onClick={refreshGoals}
              >
                <RefreshCw className={cn("size-[18px]", isValidating && "animate-spin motion-reduce:animate-none")} />
              </button>
            </>
          }
        >
          {data && allGoals.length > 0 ? (
            <dl className="go-stats" aria-label="Goals at a glance">
              <div>
                <dt>Measured goals</dt>
                <dd>
                  {stats.measured}
                </dd>
              </div>
              <div>
                <dt>Goals with verified progress</dt>
                <dd>
                  {stats.movedByVerified ?? "–"}
                  {stats.unknown > 0 ? <small>{stats.unknown} not verified yet</small> : null}
                </dd>
              </div>
              <div>
                <dt>Actions being confirmed</dt>
                <dd>
                  {stats.awaiting ?? "–"}
                </dd>
              </div>
              <div>
                <dt>Need a number</dt>
                <dd>
                  {stats.needANumber}
                  <small>Add one to track progress</small>
                </dd>
              </div>
            </dl>
          ) : null}
        </PageHero>

        <nav aria-label="Goal status" className="gv-card gv-gtabs">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              className={cn("gv-gtab", tab === t.id && "on")}
              aria-pressed={tab === t.id}
              onClick={() => {
                setPicked(t.id)
                setView("list")
              }}
            >
              <span className="count">{data ? countOf(t.id) : "–"}</span>
              <span className="lbl">
                <span className="gv-sdot" data-status={t.id} aria-hidden />
                {t.label}
              </span>
            </button>
          ))}
        </nav>

        <div className="gv-goals-toolbar">
          <label className="gv-field" style={{ flex: "1 1 360px" }}>
            <Search className="size-[18px]" aria-hidden />
            <input
              aria-label="Search goals"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search goals"
            />
          </label>
          <label className="gv-field" style={{ flex: "0 1 220px" }}>
            <span>Department</span>
            <select
              aria-label="Goal department"
              value={department}
              onChange={(e) => setDepartment(e.target.value)}
            >
              <option value="">All</option>
              {departments.map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </label>
          <label className="gv-field" style={{ flex: "0 1 200px" }}>
            <span>Sort</span>
            <select
              aria-label="Sort goals"
              value={order}
              onChange={(e) => setOrder(e.target.value as Sort)}
            >
              <option value="recent">Newest first</option>
              <option value="due">Due soonest</option>
              <option value="priority">Priority</option>
            </select>
          </label>
          <div className="gv-viewtoggle" role="group" aria-label="View">
            <button
              type="button"
              className={cn("gv-iconbtn bare", view === "list" && "on")}
              aria-label="List view"
              aria-pressed={view === "list"}
              onClick={() => setView("list")}
            >
              <LayoutList className="size-[18px]" />
            </button>
            <button
              type="button"
              className={cn("gv-iconbtn bare", view === "board" && "on")}
              aria-label="Board view"
              aria-pressed={view === "board"}
              onClick={() => setView("board")}
            >
              <SquareKanban className="size-[18px]" />
            </button>
          </div>
        </div>

        {error ? (
          <div className="gv-card gv-goals-alert" role="alert">
            <span style={{ flex: "1 1 auto" }}>
              Could not load goals.{" "}
              {data ? "These are the last ones loaded." : "Try again."}
            </span>
            <button type="button" className="gv-btn outline sm" onClick={refreshGoals}>
              Try again
            </button>
          </div>
        ) : null}

        <div className="gv-goals-cols">
          <div className="gv-goals-main">
            {noWorkspace ? (
              <NoWorkspace onRetry={retryWorkspace} />
            ) : stillLoading({ data, error, isLoading }) ? (
              <div className="gv-card gv-goal" aria-busy="true" role="img" aria-label="Loading goals">
                <div className="gv-skel" style={{ width: "30%" }} />
                <div className="gv-skel" style={{ width: "70%", height: 18, marginTop: 16 }} />
                <div className="gv-skel" style={{ width: "100%", height: 90, marginTop: 22, borderRadius: 12 }} />
              </div>
            ) : !data ? null : allGoals.length === 0 ? (
              <div className="gv-card gv-goals-empty">
                {/* eslint-disable-next-line @next/next/no-img-element -- static SVG scene */}
                <img src="/illustrations/moment-milestone.svg" alt="" data-illustration="moment-milestone" />
                <div style={{ flex: "1 1 260px" }}>
                  <h2 className="gv-h2">No goals yet</h2>
                  <p style={{ margin: "8px 0 0", color: "var(--gv-muted)", fontSize: 14, lineHeight: 1.5 }}>
                    Say the result you want. Gravitre drafts a plan and tracks progress toward it.
                  </p>
                  <button type="button" className="gv-btn primary" style={{ marginTop: 16 }} onClick={() => openNew()}>
                    <Plus className="size-[18px]" aria-hidden />
                    Create your first goal
                  </button>
                </div>
              </div>
            ) : view === "board" ? (
              <div className="gv-board" aria-label="Goals board">
                {tabs.map((t) => {
                  const column = filtered.filter((g) => goalStatusOf(g) === t.id)
                  return (
                    <section key={t.id} className="gv-board-col" aria-label={t.label}>
                      <h3>
                        <span className="gv-sdot" data-status={t.id} aria-hidden />
                        {t.label}
                        <span className="n">{column.length}</span>
                      </h3>
                      {column.length ? (
                        column.map((g) => <GoalBoardCard key={g.id} goal={g} read={readOf(g)} />)
                      ) : (
                        <div className="gv-board-empty">None</div>
                      )}
                    </section>
                  )
                })}
              </div>
            ) : (
              <>
                <div className="gv-goals-sechead">
                  <h2>
                    {tabInfo.heading}
                    <span className="n">{visible.length}</span>
                  </h2>
                </div>
                {visible.length === 0 ? (
                  <div className="gv-empty">
                    {filtersOn ? (
                      <>
                        No {tabInfo.label.toLowerCase()} goals match these filters.{" "}
                        <button
                          type="button"
                          className="gv-btn plain sm"
                          onClick={() => {
                            setSearch("")
                            setDepartment("")
                          }}
                        >
                          Clear filters
                        </button>
                      </>
                    ) : (
                      `No ${tabInfo.label.toLowerCase()} goals right now.`
                    )}
                  </div>
                ) : (
                  <ol className="gv-card go-list" aria-label={`${tabInfo.heading}`}>
                    {visible.map((goal) => (
                      <GoalRow
                        key={goal.id}
                        goal={goal}
                        read={readOf(goal)}
                        related={
                          assignments && goalStatusOf(goal) !== "completed" && goalStatusOf(goal) !== "cancelled"
                            ? findRelatedAssignment(goal, assignments)
                            : null
                        }
                        canAdmin={isAdmin}
                        onContinue={openContinue}
                        onSetStatus={setGoalStatus}
                        onPromote={setPromoting}
                      />
                    ))}
                  </ol>
                )}
                <div className="gv-goals-placeholders">
                  {tab !== "active" && countOf("active") === 0 ? (
                    <div className="gv-card gv-goals-ph">
                      <span className="gv-sdot" data-status="active" aria-hidden />
                      <div>
                        <strong style={{ fontWeight: 600 }}>Active</strong>
                        <div>Goals you start appear here</div>
                      </div>
                    </div>
                  ) : null}
                  {tab !== "completed" && countOf("completed") === 0 ? (
                    <div className="gv-card gv-goals-ph">
                      <span className="gv-sdot" data-status="completed" aria-hidden />
                      <div>
                        <strong style={{ fontWeight: 600 }}>Completed</strong>
                        <div>Finished goals appear here</div>
                      </div>
                    </div>
                  ) : null}
                </div>
              </>
            )}

            <section id="templates" style={{ marginTop: 20, scrollMarginTop: 24 }}>
              <div className="gv-goals-sechead" style={{ marginBottom: 14 }}>
                <h2>Start from a goal template</h2>
                <Link className="gv-link" href="/marketplace/assets">
                  See all in Explore →
                </Link>
              </div>
              <div className="gv-tpl-grid">
                {templates.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    className="gv-card gv-tpl"
                    onClick={() => openNew(t)}
                  >
                    <WsArt src={`/illustrations/${t.illustration}.svg`} status={templateChip(t)} tone="green" />
                    <div className="cap">
                      <div className="k">{departmentLabel(t.department)}</div>
                      <div className="t">{t.objective}</div>
                    </div>
                  </button>
                ))}
              </div>
            </section>
          </div>

          <aside className="gv-goals-aside" aria-label="Decisions and how goals work">
            {waiting.length > 0 ? (
              <section className="gv-card go-rail-card go-wait" aria-labelledby="goals-waiting">
                <p className="k">Waiting for a decision</p>
                <h2 id="goals-waiting">{waiting.length === 1 ? "1 decision" : `${waiting.length} decisions`}</h2>
                <ul>
                  {waiting.slice(0, 3).map((a) => (
                    <li key={a.id}>
                      <Link href={a.href}>{a.title || "A decision is waiting"}</Link>
                      {a.from ? <span>From {personName(a.from)}</span> : null}
                    </li>
                  ))}
                </ul>
                <Link className="gv-btn" href="/approvals">
                  Review decisions
                </Link>
              </section>
            ) : null}
            <section className="gv-card go-rail-card" aria-labelledby="goals-how">
              <h2 id="goals-how">How a goal works</h2>
              <ol className="gv-howto">
                {HOW_IT_RUNS.map((s, i) => (
                  <li key={s.t}>
                    <span className={cn("num", i === 0 && "first")}>{i + 1}</span>
                    <div>
                      <div className="t">{s.t}</div>
                      <div className="d">{s.d}</div>
                    </div>
                  </li>
                ))}
              </ol>
            </section>
          </aside>
        </div>
      </WsPage>

      {promoting ? (
        <GoalPromotionDialog
          goal={promoting}
          scope={scope}
          open
          onOpenChange={(next) => {
            if (!next) setPromoting(null)
          }}
          onChanged={refreshGoals}
        />
      ) : null}

      <MeasuredGoalDialog scope={scope} open={measuredOpen} onOpenChange={setMeasuredOpen} onChanged={refreshGoals} />

      <GoalWorkflowWizard
        open={wizardOpen}
        onOpenChange={(next) => {
          setWizardOpen(next)
          if (!next) {
            setEditing(null)
            setTemplate(null)
          }
        }}
        onGoalSaved={refreshGoals}
        initialGoal={editing}
        template={template}
      />
    </AppShell>
  )
}
