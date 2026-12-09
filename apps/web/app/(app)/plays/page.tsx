"use client"

import { useEffect, useMemo, useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import useSWR from "swr"
import { toast } from "@/components/agents/overlays/toast"
import { ArrowRight, ChevronRight, Download, LayoutGrid, Rows3, Search, SquareKanban } from "lucide-react"
import { AppShell } from "@/components/gravitre/app-shell"
import { WsPage } from "@/components/workspace/ws-page"
import { AuPages, paginate } from "@/components/workspace/au-pages"
import { AskGravitreSummonButton } from "@/components/intelligence/ask-gravitre-summon-button"
import { usePublishGravitreAISelection } from "@/components/gravitre/ai-workspace-provider"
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
import { apiFetch, fetcher } from "@/lib/fetcher"
import type { PlayImpactSummary, PlayListItem, PlayOperatingMode } from "@/lib/api"
import { useActiveWorkspaceScope, useApprovalWorkspace, type ApprovalWorkspaceIdentity } from "@/lib/use-approval-workspace"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { playDetailEndpoint, readScopedPlayInstallation } from "@/lib/play-run-handoff"
import { playHistory } from "@/lib/plays/play-history"
import { whenLabel } from "@/lib/goals/outcome-ledger"
import type { PlayOutcomesResponse } from "@/components/plays/play-results"
import { hasProviderMark, resolveProvider } from "@/lib/provider-registry"
import { ProviderLogo } from "@/components/gravitre/provider-logo"
import { cn } from "@/lib/utils"
import {
  READINESS_LABEL,
  TIER_LABEL,
  TIER_ORDER,
  connectorChips,
  departmentKey,
  departmentLabel,
  filterPlays,
  installationBody,
  ladder,
  nextGrant,
  readinessOf,
  setupHref,
  summarize,
  tierOf,
  type PlayFilters,
  type PlayReadinessState,
  type PlayTier,
} from "@/components/plays/plays-board-model"
import { PlaysArt } from "@/components/dashboard/art/dashboard-art"
import "@/components/plays/my-plays.css"
import { TopRecommendations } from "@/components/plays/top-recommendations"
import "@/components/plays/top-recommendations.css"
import "@/components/workspace/ops-v4.css"
import "@/components/workspace/automate-v1.css"
import "@/components/dashboard/dashboard.css"

type PlaysResponse = { plays: PlayListItem[]; count: number }
type View = "cards" | "board" | "table"
/** Which part of Plays is open; kept in the URL (?tab=recommended) so it can be linked and survives reloads. */
type PlaysTab = "mine" | "recommended"

const PAGE_SIZE = 10

const VIEWS: Array<{ id: View; label: string; icon: typeof LayoutGrid }> = [
  { id: "table", label: "Table", icon: Rows3 },
  { id: "cards", label: "Cards", icon: LayoutGrid },
  { id: "board", label: "Board", icon: SquareKanban },
]

/** The three authority levels. */
const TIERS: Array<{ tier: Exclude<PlayTier, "off">; n: string; title: string; body: string }> = [
  {
    tier: "observe",
    n: "1",
    title: "Watch and report",
    body: "The play reads your data and tells you what it would do. Nothing changes in your apps.",
  },
  {
    tier: "recommend",
    n: "2",
    title: "Suggest, you decide",
    body: "Each move arrives as a recommendation. You approve, edit or skip it.",
  },
  {
    tier: "act",
    n: "3",
    title: "Act with approval",
    body: "The play prepares changes in your apps and each one waits for a person to approve it.",
  },
]

/** Department swatches in the plays table. */
const DEPT_SWATCH: Record<string, string> = {
  sales: "#5B5BD6",
  growth: "#5B5BD6",
  marketing: "#A5563C",
  support: "#4D6472",
  customer_success: "#4D6472",
  service_desk: "#4D6472",
  finance: "#4E7350",
  operations: "#8A7A4E",
}

function appInitials(slug: string): string {
  const name = vendorName(slug).replace(/[^A-Za-z0-9 ]/g, "").trim()
  const words = name.split(/\s+/).filter(Boolean)
  return (words.length > 1 ? words[0][0] + words[1][0] : name.slice(0, 2)) || "?"
}

function csvCell(value: string | number): string {
  const text = String(value)
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

const EMPTY_FILTERS: PlayFilters = { query: "", department: "all", readiness: "all", tier: "all" }

function vendorName(slug: string): string {
  return resolveProvider(slug)?.name ?? slug.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())
}

function workflowsLabel(count: number): string {
  return count === 1 ? "1 workflow" : `${count} workflows`
}

/** One app chip: the vendor's official mark from the provider registry, or two letters when it has none. */
function AppChip({ vendor, ready }: { vendor: string; ready: boolean }) {
  const branded = hasProviderMark(vendor)
  return (
    <span
      className={cn("pl-app", branded && "brand", !ready && "miss")}
      title={ready ? vendorName(vendor) : `${vendorName(vendor)} (not connected)`}
    >
      {branded ? <ProviderLogo provider={vendor} size="sm" theme="light" decorative /> : appInitials(vendor)}
    </span>
  )
}

/** The apps a play uses, as logo chips (table rows and cards share it). */
function AppChips({ item, max = 3 }: { item: PlayListItem; max?: number }) {
  const chips = connectorChips(item)
  if (chips.length === 0) return <span className="pl-desc">None</span>
  const extra = chips.length - max
  return (
    <span className="pl-apps" aria-label={`Apps: ${chips.map((chip) => vendorName(chip.vendor)).join(", ")}`}>
      {chips.slice(0, max).map((chip, index) => (
        <AppChip key={`${chip.vendor}-${index}`} vendor={chip.vendor} ready={chip.ready} />
      ))}
      {extra > 0 ? <span className="pl-app more">+{extra}</span> : null}
    </span>
  )
}

/** "connector group hunter | snov: not configured" -> the vendors it names, for a readable note with logos. */
function blockerVendors(blocker: string): string[] | null {
  const match = /^connector group (.+?):\s*(.+)$/i.exec(blocker.trim())
  if (!match) return null
  const vendors = match[1].split("|").map((vendor) => vendor.trim()).filter(Boolean)
  return vendors.length ? vendors : null
}

function joinOr(names: string[]): string {
  return names.length <= 1 ? names.join("") : `${names.slice(0, -1).join(", ")} or ${names[names.length - 1]}`
}

function ReadinessBadge({ state }: { state: PlayReadinessState }) {
  return (
    <span className={cn("au-ready", state === "connector" && "warn", state === "setup" && "muted")}>
      <i aria-hidden />
      {READINESS_LABEL[state]}
    </span>
  )
}

function TierChip({ tier }: { tier: PlayTier }) {
  return (
    <span className={cn("au-tier", `tone-${tier}`)}>
      <i aria-hidden />
      {TIER_LABEL[tier]}
    </span>
  )
}

export default function PlaysPage() {
  const { identity, loading } = useApprovalWorkspace()
  return (
    <AppShell title="Plays">
      <WsPage wide={false}>
        {identity ? (
          // A new workspace is a new board: nothing read or selected in the last one carries over.
          <PlaysBoard key={identity.key} identity={identity} />
        ) : (
          <p className="ov-note">{loading ? "Loading your workspace…" : "Select a workspace and sign in to view plays."}</p>
        )}
      </WsPage>
    </AppShell>
  )
}

function PlaysBoard({ identity }: { identity: ApprovalWorkspaceIdentity }) {
  const { scope } = useActiveWorkspaceScope(identity)
  // Every read carries the active workspace and is keyed by it, like the Play page.
  const read = <T,>([url]: readonly [string, string]) => fetcher<T>(url, { workspaceScope: scope })
  const { data, error, isLoading, isValidating, mutate } = useSWR<PlaysResponse>(
    scope ? (["/api/plays", identity.key] as const) : null,
    read<PlaysResponse>,
    { refreshInterval: 30_000, keepPreviousData: false },
  )
  const { data: impact, mutate: mutateImpact } = useSWR<PlayImpactSummary>(
    scope ? (["/api/plays/impact", identity.key] as const) : null,
    read<PlayImpactSummary>,
    { revalidateOnFocus: true, refreshInterval: 60_000, keepPreviousData: false },
  )
  const plays = useMemo(() => data?.plays ?? [], [data])
  const summary = useMemo(() => summarize(plays), [plays])

  const [filters, setFilters] = useState<PlayFilters>(EMPTY_FILTERS)
  const [view, setView] = useState<View>("table")
  const [page, setPage] = useState(1)
  const [selectedKey, setSelectedKey] = useState<string | null>(null)
  const router = useRouter()
  const [grantTarget, setGrantTarget] = useState<{ item: PlayListItem; mode: PlayOperatingMode; label: string } | null>(null)
  const [granting, setGranting] = useState(false)

  const [tab, setTab] = useState<PlaysTab>("mine")
  // A phone gets cards, not a desktop table that scrolls sideways.
  useEffect(() => {
    if (window.matchMedia?.("(max-width: 759px)").matches) setView("cards")
    if (new URLSearchParams(window.location.search).get("tab") === "recommended") setTab("recommended")
  }, [])
  const chooseTab = (next: PlaysTab) => {
    setTab(next)
    const url = new URL(window.location.href)
    if (next === "mine") url.searchParams.delete("tab")
    else url.searchParams.set("tab", next)
    window.history.replaceState(window.history.state, "", url)
  }
  /** The hero's stats filter My plays, so they open it. */
  const filterMine = (next: PlayFilters) => {
    setFilters(next)
    setPage(1)
    chooseTab("mine")
  }

  // Wide screens keep the list and the selected play side by side. Below 1024px there is no room for
  // a second column, so a play opens its own page instead of a panel stacked under the list.
  const openPlay = (key: string) => {
    if (window.matchMedia?.("(max-width: 1023px)").matches) {
      router.push(`/plays/${encodeURIComponent(key)}`)
      return
    }
    setSelectedKey(key)
  }

  const setFilter = <K extends keyof PlayFilters>(key: K, value: PlayFilters[K]) => {
    setFilters((current) => ({ ...current, [key]: value }))
    setPage(1)
  }

  const departments = useMemo(() => {
    const keys = Array.from(new Set(plays.map(departmentKey)))
    return keys.sort((a, b) => departmentLabel(a).localeCompare(departmentLabel(b)))
  }, [plays])

  const visible = useMemo(() => filterPlays(plays, filters), [plays, filters])
  const paged = paginate(visible, page, PAGE_SIZE)
  const selected = visible.find((item) => item.play.key === selectedKey) ?? paged.rows[0] ?? null

  // Only a play the user picked becomes AI context; the default first card does not.
  const picked = selectedKey ? visible.find((item) => item.play.key === selectedKey) ?? null : null
  usePublishGravitreAISelection(picked ? { kind: "play", id: picked.play.key, label: picked.play.name } : null)

  useEffect(() => {
    if (paged.page !== page) setPage(paged.page)
  }, [paged.page, page])

  const verifiedByPlay = useMemo(() => {
    const map = new Map<string, number>()
    for (const row of impact?.plays ?? []) map.set(row.playKey, row.verifiedSuccessCount)
    return map
  }, [impact])

  const tierCounts: Array<{ id: "all" | PlayTier; label: string; count: number }> = [
    { id: "all", label: "All plays", count: summary.total },
    { id: "observe", label: "Observe", count: summary.tiers.observe },
    { id: "recommend", label: "Recommend", count: summary.tiers.recommend },
    { id: "act", label: "Act", count: summary.tiers.act },
    ...(summary.tiers.off ? [{ id: "off" as const, label: "Not on", count: summary.tiers.off }] : []),
  ]

  /** CSV of the plays that match the current filters (every page, not only this one). */
  const exportCsv = () => {
    const header = ["Play", "Department", "Authority", "Readiness", "Apps", "Workflows", "Verified results"]
    const rows = visible.map((item) => [
      item.play.name,
      departmentLabel(departmentKey(item)),
      TIER_LABEL[tierOf(item)],
      READINESS_LABEL[readinessOf(item)],
      connectorChips(item)
        .map((chip) => vendorName(chip.vendor) + (chip.ready ? "" : " (not connected)"))
        .join("; "),
      item.workflowBindingCount,
      verifiedByPlay.get(item.play.key) ?? 0,
    ])
    const csv = [header, ...rows].map((row) => row.map(csvCell).join(",")).join("\n")
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }))
    const anchor = document.createElement("a")
    anchor.href = url
    anchor.download = "plays.csv"
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    URL.revokeObjectURL(url)
    toast.success(`Exported ${visible.length} ${visible.length === 1 ? "play" : "plays"}`, { description: "CSV with the plays that match your filters." })
  }

  const showReady = filters.readiness === "ready" && filters.tier === "all"

  const grant = async () => {
    if (!grantTarget || !scope?.isCurrent?.()) return
    const { item, mode, label } = grantTarget
    setGranting(true)
    try {
      const response = await apiFetch(`/api/plays/${encodeURIComponent(item.play.key)}/installation`, {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(installationBody(item, mode, item.installation)),
        workspaceScope: scope,
      })
      if (!scope.isCurrent?.()) return
      const payload: unknown = await response.json().catch(() => null)
      if (!response.ok) {
        const detail = (payload as { detail?: unknown } | null)?.detail
        throw new Error(typeof detail === "string" ? detail : "Could not change this play's authority.")
      }
      // Only a saved set-up for this play, in this workspace, at the mode asked for confirms the grant.
      const saved = readScopedPlayInstallation(payload, item.play.key, scope).installation
      if (saved?.operatingMode !== mode) throw new Error("The change couldn't be confirmed. Refresh the play before trying again.")
      toast.success(`${item.play.name}: ${label.replace(/^Grant |^Turn on /, "")} is on`)
      setGrantTarget(null)
      await Promise.all([mutate(), mutateImpact()])
    } catch (err) {
      if (!scope.isCurrent?.()) return
      toast.error(err instanceof Error ? err.message : "Could not change this play's authority.")
    } finally {
      if (scope.isCurrent?.()) setGranting(false)
    }
  }

  const loading = isLoading && !data

  return (
    <div className="ov-page dash pl-page" data-composition="operate">
      <section aria-labelledby="plays-hero" className="ov-hero">
        <div className="ov-hero-art">
          <PlaysArt />
          {plays.length ? (
            <div className="au-art-chip">
              <span className="t">
                <i aria-hidden className={summary.observeReady ? undefined : "idle"} />
                {summary.observeReady} of {summary.total} ready to observe
              </span>
              <button
                type="button"
                aria-pressed={showReady}
                onClick={() => filterMine(showReady ? EMPTY_FILTERS : { ...EMPTY_FILTERS, readiness: "ready" })}
              >
                {showReady ? "Show all" : "Show ready"}
              </button>
            </div>
          ) : null}
        </div>
        <div className="ov-hero-copy">
          <div className="ov-hero-eb">
            <span className="ov-eyebrow">Automate / Plays</span>
            {error && data ? (
              <span className="ov-fresh stale" role="status">
                <i aria-hidden />
                Could not refresh
                <button type="button" onClick={() => void mutate()}>
                  Retry
                </button>
              </span>
            ) : plays.length ? (
              <span className="ov-fresh">
                <i aria-hidden />
                {isValidating ? "Refreshing..." : `${summary.total} plays in your workspace`}
              </span>
            ) : null}
          </div>
          <h1 id="plays-hero">Plays</h1>
          <p className="ov-lead">
            Proven moves your agents can run, from watching quietly to acting on your behalf. Start every play in
            Observe, then grant more authority when the results earn it.
          </p>
          <div className="ov-stats">
            <StatButton
              value={loading ? null : summary.readyToTurnOn}
              label="Ready to turn on"
              tone="green"
              onClick={() => filterMine({ ...EMPTY_FILTERS, readiness: "ready", tier: "off" })}
            />
            <StatButton
              value={loading ? null : summary.tiers.recommend}
              label="Recommending"
              onClick={() => filterMine({ ...EMPTY_FILTERS, tier: "recommend" })}
            />
            <StatButton
              value={loading ? null : summary.tiers.act}
              label="Acting"
              onClick={() => filterMine({ ...EMPTY_FILTERS, tier: "act" })}
            />
            <StatButton
              value={loading ? null : summary.needsConnector}
              label="Needs a connector"
              tone={summary.needsConnector ? "amber" : undefined}
              onClick={() => filterMine({ ...EMPTY_FILTERS, readiness: "connector" })}
            />
          </div>
          <div className="ov-actions">
            <Link className="ov-btn dark" href="/marketplace">
              Browse the play library
            </Link>
            <AskGravitreSummonButton
              className="au-ask"
              label="Ask Gravitre which play fits"
              prompt="Which of my plays fits my goals best right now, and what would it need to start in Observe?"
            />
          </div>
        </div>
      </section>

      {error && !data ? (
        <section className="ov-panel" role="alert">
          <div className="ov-empty">
            {/* eslint-disable-next-line @next/next/no-img-element -- static library scene */}
            <img src="/illustrations/moment-error.svg" alt="" width={160} />
            <b>Could not load plays</b>
            <p>{error instanceof Error ? error.message : "Unknown error"}</p>
            <button type="button" className="ov-btn sm" onClick={() => void mutate()}>
              Try again
            </button>
          </div>
        </section>
      ) : null}

      <div role="tablist" aria-label="Plays" className="pl-ptabs">
        <button type="button" role="tab" id="plays-tab-mine" aria-controls="plays-panel-mine" aria-selected={tab === "mine"} className="pl-ptab" onClick={() => chooseTab("mine")}>
          My plays
        </button>
        <button type="button" role="tab" id="plays-tab-recommended" aria-controls="plays-panel-recommended" aria-selected={tab === "recommended"} className="pl-ptab" onClick={() => chooseTab("recommended")}>
          Top recommendations
        </button>
      </div>

      {tab === "recommended" ? (
        <div role="tabpanel" id="plays-panel-recommended" aria-labelledby="plays-tab-recommended">
          <TopRecommendations plays={data?.plays} identity={identity} scope={scope} />
        </div>
      ) : (
      <div role="tabpanel" id="plays-panel-mine" aria-labelledby="plays-tab-mine">
      {plays.length ? (
        <details className="pl-howauth">
          <summary>
            <span className="t">How authority works</span>
            <span className="d">Every play starts in Observe. Grant more authority when the results earn it.</span>
          </summary>
          <ol>
            {TIERS.map((tier) => (
              <li key={tier.tier} data-tier={tier.tier}>
                <span className="pl-lnum" aria-hidden>
                  {tier.n}
                </span>
                <span>
                  <b>
                    {TIER_LABEL[tier.tier]} · {tier.title}
                  </b>
                  <span>{tier.body}</span>
                </span>
              </li>
            ))}
          </ol>
        </details>
      ) : null}

      {!error || data ? (
        <section className="ov-panel" aria-labelledby="plays-list">
          <div className="pl-head">
            <div>
              <h2 id="plays-list">Your plays</h2>
              <span className="sub" role="status">
                {loading ? "Loading plays..." : `${visible.length} ${visible.length === 1 ? "play matches" : "plays match"} your filters`}
              </span>
            </div>
            <div className="acts">
              <button type="button" className="ov-btn sm" onClick={exportCsv} disabled={loading || visible.length === 0}>
                <Download size={14} aria-hidden />
                Export
              </button>
            </div>
          </div>
          <div className="pl-utabs" role="tablist" aria-label="Filter by authority">
            {tierCounts.map((item) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                className="pl-utab"
                aria-selected={filters.tier === item.id}
                onClick={() => setFilter("tier", item.id)}
              >
                {item.label}
                <span className="c">{loading ? "" : item.count}</span>
              </button>
            ))}
          </div>

          <div className="pl-bar">
            <label className="ov-search">
              <Search size={16} aria-hidden />
              <span className="ov-sr">Search plays</span>
              <input
                type="search"
                placeholder="Search plays, outcomes or apps"
                value={filters.query}
                onChange={(e) => setFilter("query", e.target.value)}
              />
            </label>
            <label className="pl-flt">
              Department
              <select value={filters.department} onChange={(e) => setFilter("department", e.target.value)}>
                <option value="all">All</option>
                {departments.map((key) => (
                  <option key={key || "cross"} value={key}>
                    {departmentLabel(key)}
                  </option>
                ))}
              </select>
            </label>
            <label className="pl-flt">
              Readiness
              <select
                value={filters.readiness}
                onChange={(e) => setFilter("readiness", e.target.value as PlayFilters["readiness"])}
              >
                <option value="all">All</option>
                <option value="ready">Ready to observe</option>
                <option value="connector">Needs a connector</option>
                <option value="setup">Needs setup</option>
              </select>
            </label>
            <div className="pl-seg" role="group" aria-label="Layout">
              {VIEWS.map(({ id, label, icon: Icon }) => (
                <button key={id} type="button" aria-pressed={view === id} onClick={() => setView(id)}>
                  <Icon size={14} aria-hidden />
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div className="au-split">
            <div className="au-main">
              {loading ? (
                <div className="au-cards" aria-busy="true">
                  {Array.from({ length: 6 }).map((_, i) => (
                    <div key={i} className="au-card tone-off" style={{ minHeight: 150 }} />
                  ))}
                </div>
              ) : plays.length === 0 ? (
                <div className="ov-empty">
                  {/* eslint-disable-next-line @next/next/no-img-element -- static library scene */}
                  <img src="/illustrations/moment-welcome.svg" alt="" width={160} />
                  <b>No plays in this workspace</b>
                  <p>Plays appear here when the catalog returns them for your organization. Nothing is invented when the list is empty.</p>
                </div>
              ) : visible.length === 0 ? (
                <div className="ov-empty">
                  <b>No plays match these filters</b>
                  <button type="button" className="ov-linkbtn" onClick={() => setFilters(EMPTY_FILTERS)}>
                    Clear filters
                  </button>
                </div>
              ) : view === "cards" ? (
                <div className="au-cards">
                  {paged.rows.map((item) => (
                    <PlayCard
                      key={item.play.key}
                      item={item}
                      selected={selected?.play.key === item.play.key}
                      onSelect={() => openPlay(item.play.key)}
                    />
                  ))}
                </div>
              ) : view === "board" ? (
                <div className="au-board">
                  {TIER_ORDER.map((tier) => {
                    const column = visible.filter((item) => tierOf(item) === tier)
                    return (
                      <section key={tier} className={cn("au-col", `tone-${tier}`)} aria-label={TIER_LABEL[tier]}>
                        <header>
                          <TierChip tier={tier} />
                          <small>{column.length}</small>
                        </header>
                        {column.length === 0 ? (
                          <p className="au-col-empty">No plays here.</p>
                        ) : (
                          column.map((item) => (
                            <PlayCard
                              key={item.play.key}
                              item={item}
                              compact
                              selected={selected?.play.key === item.play.key}
                              onSelect={() => openPlay(item.play.key)}
                            />
                          ))
                        )}
                      </section>
                    )
                  })}
                </div>
              ) : (
                <div className="au-table-wrap">
                  <table className="pl-tbl" aria-label="Plays">
                    <colgroup>
                      <col />
                      <col className="pl-c-dept" style={{ width: 150 }} />
                      <col style={{ width: 128 }} />
                      <col style={{ width: 150 }} />
                      <col style={{ width: 104 }} />
                      <col style={{ width: 88 }} />
                      <col style={{ width: 36 }} />
                    </colgroup>
                    <thead>
                      <tr>
                        <th scope="col">Play</th>
                        <th scope="col" className="pl-c-dept">Department</th>
                        <th scope="col">Authority</th>
                        <th scope="col">Readiness</th>
                        <th scope="col">Apps</th>
                        <th scope="col" className="num">Verified</th>
                        <th scope="col">
                          <span className="ov-sr">Open</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {paged.rows.map((item) => {
                        const dept = departmentKey(item)
                        const readiness = readinessOf(item)
                        const tier = tierOf(item)
                        return (
                          <tr
                            key={item.play.key}
                            aria-selected={selected?.play.key === item.play.key}
                            onClick={() => openPlay(item.play.key)}
                          >
                            <td>
                              {/* Activates the row: its click (mouse or keyboard) bubbles to the row's handler, so it opens once. */}
                              <button type="button" className="pl-namebtn">
                                <span className="pl-name">{item.play.name}</span>
                                <span className="pl-desc">{item.play.objective}</span>
                              </button>
                            </td>
                            <td className="pl-c-dept">
                              <span className="pl-dept">
                                <span className="pl-dsq" style={{ background: DEPT_SWATCH[dept] }} aria-hidden />
                                {departmentLabel(dept)}
                              </span>
                            </td>
                            <td>
                              <span className={cn("pl-auth", `tone-${tier}`)}>
                                <i aria-hidden />
                                {TIER_LABEL[tier]}
                              </span>
                            </td>
                            <td>
                              <span className={cn("pl-ready", readiness !== "ready" && "warn")}>
                                <i aria-hidden />
                                {READINESS_LABEL[readiness]}
                              </span>
                            </td>
                            <td>
                              <AppChips item={item} />
                            </td>
                            <td className="num au-mono">{verifiedByPlay.get(item.play.key) ?? 0}</td>
                            <td className="pl-chev" aria-hidden>
                              <ChevronRight size={16} />
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}

              {visible.length > 0 && view !== "board" ? (
                <div className="au-foot">
                  <span>
                    Showing{" "}
                    <b>
                      {paged.from} to {paged.to}
                    </b>{" "}
                    of {visible.length}
                  </span>
                  <AuPages page={paged.page} pageCount={paged.pageCount} onPage={setPage} label="Play pages" />
                </div>
              ) : null}
            </div>

            {selected ? (
              <PlaySide
                item={selected}
                identity={identity}
                scope={scope}
                verified={verifiedByPlay.get(selected.play.key) ?? 0}
                onGrant={(mode, label) => setGrantTarget({ item: selected, mode, label })}
              />
            ) : null}
          </div>
        </section>
      ) : null}
      </div>
      )}

      <AlertDialog open={Boolean(grantTarget)} onOpenChange={(open) => (!open && !granting ? setGrantTarget(null) : undefined)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {grantTarget?.label} for {grantTarget?.item.play.name}?
            </AlertDialogTitle>
            <AlertDialogDescription>
              {grantTarget?.mode === "ACT WITH APPROVAL"
                ? "The play can prepare changes in your connected apps. Every change waits in Approvals until a person approves it. You can step it back to Recommend at any time from the play."
                : grantTarget?.mode === "RECOMMEND"
                  ? "The play will send its suggested moves to you as recommendations. Nothing changes in your apps until you act on one."
                  : "The play will start reading your connected data and report what it would do. Nothing changes in your apps."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={granting}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              disabled={granting}
              onClick={(event) => {
                event.preventDefault()
                void grant()
              }}
            >
              {granting ? "Saving..." : grantTarget?.label}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

function StatButton({
  value,
  label,
  tone,
  onClick,
}: {
  value: number | null
  label: string
  tone?: "green" | "amber" | "red"
  onClick: () => void
}) {
  return (
    <button type="button" className={cn("ov-stat", tone)} onClick={onClick}>
      <span className="v">{value === null ? <span className="ov-skel-n" aria-hidden /> : value}</span>
      <span className="k">{label}</span>
    </button>
  )
}

function PlayCard({
  item,
  selected,
  compact = false,
  onSelect,
}: {
  item: PlayListItem
  selected: boolean
  compact?: boolean
  onSelect: () => void
}) {
  const tier = tierOf(item)
  return (
    <button type="button" className={cn("au-card", `tone-${tier}`)} aria-pressed={selected} onClick={onSelect}>
      <span className="row">
        <TierChip tier={tier} />
        <small>{workflowsLabel(item.workflowBindingCount)}</small>
      </span>
      <b>{item.play.name}</b>
      {compact ? null : <p>{item.play.objective}</p>}
      {connectorChips(item).length ? <AppChips item={item} max={compact ? 3 : 5} /> : null}
      <span className="row foot">
        <span className="au-tag">{departmentLabel(departmentKey(item))}</span>
        <ReadinessBadge state={readinessOf(item)} />
      </span>
    </button>
  )
}

function PlaySide({
  item,
  identity,
  scope,
  verified,
  onGrant,
}: {
  item: PlayListItem
  identity: ApprovalWorkspaceIdentity
  scope: RequestWorkspaceScope | undefined
  verified: number
  onGrant: (mode: PlayOperatingMode, label: string) => void
}) {
  const tier = tierOf(item)
  const dept = departmentKey(item)
  const next = nextGrant(item)
  const readiness = readinessOf(item)
  const chips = connectorChips(item)
  return (
    <aside className={cn("au-side pl-side", `tone-${tier}`)} aria-label={`${item.play.name} details`}>
      <div className="ov-chips">
        <TierChip tier={tier} />
        <span className="au-tag">{departmentLabel(dept)}</span>
      </div>
      <h3>
        <Link href={`/plays/${item.play.key}`}>{item.play.name}</Link>
      </h3>
      <p className="desc">{item.play.objective}</p>

      <div className="pl-side-act">
        {next ? (
          <button type="button" className="ov-btn sm green" onClick={() => onGrant(next.mode, next.label)}>
            {next.label}
          </button>
        ) : readiness !== "ready" ? (
          <Link className="ov-btn sm green" href={setupHref(item.readiness)}>
            Finish setup
          </Link>
        ) : null}
        <Link className="ov-btn sm" href={`/plays/${item.play.key}`}>
          Preview a run <ArrowRight size={14} aria-hidden />
        </Link>
      </div>
      {readiness !== "ready" && item.readiness.blockers?.[0] ? (
        <BlockerNote blocker={item.readiness.blockers[0]} />
      ) : null}

      <span className="au-eyebrow">Authority</span>
      <ol className="au-ladder" aria-label="Authority levels">
        {ladder(item).map((rung) => (
          <li key={rung.tier} className={cn("au-rung", rung.state, `tone-${rung.tier}`)}>
            <b>{rung.label}</b>
            <span>{rungLabel(rung.state, rung.tier, tier)}</span>
          </li>
        ))}
      </ol>

      <div className="au-facts">
        <div className="au-fact">
          <b>{verified}</b>
          <span>Verified results</span>
        </div>
        <div className="au-fact">
          <b>{item.workflowBindingCount}</b>
          <span>Workflows linked</span>
        </div>
      </div>

      {chips.length ? (
        <>
          <span className="au-eyebrow">Connectors</span>
          <div className="au-connectors">
            {chips.map((chip, index) => (
              <span key={`${chip.vendor}-${index}`} className={chip.ready ? undefined : "off"}>
                {hasProviderMark(chip.vendor) ? (
                  <ProviderLogo provider={chip.vendor} size="sm" theme="light" decorative className="au-conn-logo" />
                ) : (
                  <i aria-hidden />
                )}
                {chip.ready ? vendorName(chip.vendor) : (
                  <Link href={`/connectors?connect=${encodeURIComponent(chip.vendor)}`} aria-label={`Connect ${vendorName(chip.vendor)} in Gravitre`}>
                    {vendorName(chip.vendor)}
                  </Link>
                )}
                <span className="ov-sr">{chip.ready ? " connected" : " not connected; select to connect"}</span>
              </span>
            ))}
          </div>
        </>
      ) : null}

      <PlayHistory playKey={item.play.key} identity={identity} scope={scope} />
    </aside>
  )
}

const TIER_RANK: Record<PlayTier, number> = { off: 0, observe: 1, recommend: 2, act: 3 }

/** A rung below the current level is behind the play; one above is only available, never "earned". */
function rungLabel(state: "current" | "earned" | "locked", rung: PlayTier, current: PlayTier): string {
  if (state === "current") return "Current"
  if (TIER_RANK[rung] < TIER_RANK[current]) return "Passed"
  return state === "earned" ? "Can be granted" : "Locked"
}

/**
 * The selected play's own latest results: Play history, never a goal's progress. Same scoped read
 * and cache entry as the Play page's results.
 */
function PlayHistory({
  playKey,
  identity,
  scope,
}: {
  playKey: string
  identity: ApprovalWorkspaceIdentity
  scope: RequestWorkspaceScope | undefined
}) {
  const { data, error, isLoading } = useSWR<PlayOutcomesResponse>(
    scope ? ([playDetailEndpoint(playKey, "outcomes"), identity.key] as const) : null,
    ([url]: readonly [string, string]) => fetcher<PlayOutcomesResponse>(url, { workspaceScope: scope }),
    { keepPreviousData: false },
  )
  const entries = useMemo(() => playHistory(data?.outcomes), [data])
  const headingId = `play-history-${playKey}`
  return (
    <section className="pl-latest" aria-labelledby={headingId}>
      <div className="pl-latest-head">
        <span className="au-eyebrow" id={headingId}>
          Play history
        </span>
        {entries.length ? <Link href={`/plays/${playKey}`}>See all</Link> : null}
      </div>
      <p className="pl-latest-note">This play&apos;s own results. A goal counts only what Gravitre attributes to it.</p>
      {isLoading && !data ? (
        <p className="pl-latest-note">Reading this play&apos;s history…</p>
      ) : error ? (
        <p className="pl-latest-note" role="alert">
          Couldn&apos;t read this play&apos;s history right now.
        </p>
      ) : entries.length === 0 ? (
        <p className="pl-latest-note">No results recorded yet. A finished run isn&apos;t a result until the source system confirms it.</p>
      ) : (
        <ul>
          {entries.map((entry) => (
            <li key={entry.id} data-state={entry.state}>
              <span className="pl-latest-badge">{entry.badge}</span>
              <span className="pl-latest-title">
                {entry.metric}
                {entry.value ? <b> {entry.value}</b> : null}
              </span>
              <span className="pl-latest-meta">
                {entry.note}
                {entry.at ? ` · ${whenLabel(entry.at)}` : ""}
              </span>
              <Link className="pl-latest-link" href={`/plays/${playKey}/results/${encodeURIComponent(entry.id)}`}>
                Evidence<span className="ov-sr"> for {entry.metric}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function BlockerNote({ blocker }: { blocker: string }) {
  const vendors = blockerVendors(blocker)
  if (!vendors) return <p className="ov-note">{blocker}</p>
  const names = vendors.map(vendorName)
  return (
    <p className="ov-note au-blocker">
      <span className="au-blocker-logos" aria-hidden>
        {vendors.map((vendor) => (
          <AppChip key={vendor} vendor={vendor} ready={false} />
        ))}
      </span>
      <span>
        {vendors.length > 1 ? `Connect one of ${joinOr(names)} to turn this play on.` : `Connect ${names[0]} to turn this play on.`}
      </span>
    </p>
  )
}
