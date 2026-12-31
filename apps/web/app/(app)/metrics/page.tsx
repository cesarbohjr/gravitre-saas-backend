"use client"

import { useId, useState } from "react"
import useSWR from "swr"
import { motion } from "framer-motion"
import { useRouter } from "next/navigation"
import { PageHero } from "@/components/gravitre/page-hero"
import { AppShell } from "@/components/gravitre/app-shell"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { NucleoIntelligence } from "@/components/icons/nucleo/semantic"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { apiFetch } from "@/lib/fetcher"
import { useAuth } from "@/lib/auth-context"
import { metricsApi } from "@/lib/api"
import type { MetricInsight } from "@/types/api"
import { 
  Calendar, 
  Download, 
  RefreshCw, 
  TrendingUp, 
  TrendingDown, 
  AlertCircle,
  Activity,
  Zap,
  Clock,
  CheckCircle2,
  XCircle,
  ArrowUpRight,
  ArrowDownRight,
  AlertTriangle,
  Eye,
  Check
} from "lucide-react"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { toast } from "@/components/agents/overlays/toast"
import { SURFACE_COPY } from "@/lib/surface-copy"
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  Line,
  LineChart,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ReferenceLine,
} from "recharts"

type ThroughputDay = {
  day: string
  records: number
  target: number
}

const WEEKDAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

function parseReportedNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value
  if (typeof value === "string") {
    const trimmed = value.trim()
    if (trimmed.endsWith("M")) {
      const scaled = Number.parseFloat(trimmed.slice(0, -1))
      return Number.isFinite(scaled) ? scaled * 1_000_000 : null
    }
    const parsed = Number.parseFloat(trimmed.replace(/,/g, ""))
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

function normalizeWeeklyThroughput(payload: unknown): { days: ThroughputDay[] | null; target: number | null } {
  if (!payload || typeof payload !== "object") {
    return { days: null, target: null }
  }
  const model = payload as Record<string, unknown>
  const target = parseReportedNumber(model.target)
  const raw = Array.isArray(model.days) ? model.days : null
  if (!raw) {
    return { days: null, target }
  }
  const byDay = new Map<string, ThroughputDay>()
  for (const item of raw) {
    if (!item || typeof item !== "object") continue
    const row = item as Record<string, unknown>
    const day = String(row.day ?? "")
    if (!day) continue
    byDay.set(day, {
      day,
      records: parseReportedNumber(row.records) ?? 0,
      target: parseReportedNumber(row.target) ?? target ?? 0,
    })
  }
  return {
    days: WEEKDAY_ORDER.map(
      (day) => byDay.get(day) ?? { day, records: 0, target: target ?? 0 }
    ),
    target,
  }
}

type MetricsOverview = {
  totalRuns: number | null
  successRate: number | null
  recordsProcessed: number | null
  avgDuration: number | null
  activeConnectors: number | null
  totalConnectors: number | null
  changes: {
    totalRuns: number | null
    successRate: number | null
    recordsProcessed: number | null
    avgLatency: number | null
  }
  trends: {
    totalRuns: number[]
    successRate: number[]
    recordsProcessed: number[]
    avgLatency: number[]
  }
}

function parseNumber(value: unknown, defaultValue = 0): number {
  if (typeof value === "number" && Number.isFinite(value)) return value
  if (typeof value === "string") {
    const trimmed = value.trim()
    if (trimmed.endsWith("M")) {
      const scaled = Number.parseFloat(trimmed.slice(0, -1))
      return Number.isFinite(scaled) ? scaled * 1_000_000 : defaultValue
    }
    const parsed = Number.parseFloat(trimmed.replace(/,/g, ""))
    return Number.isFinite(parsed) ? parsed : defaultValue
  }
  return defaultValue
}

function formatRecordsCount(count: number): string {
  if (count >= 1_000_000) return `${(count / 1_000_000).toFixed(1)}M`
  if (count >= 1_000) return `${(count / 1_000).toFixed(1)}K`
  return count.toLocaleString()
}

function formatMetricValue(
  isLoading: boolean,
  value: number | null | undefined,
  format: (n: number) => string,
): string {
  if (value == null) return isLoading ? "—" : "Not available"
  return format(value)
}

function normalizeOverview(payload: unknown): MetricsOverview | null {
  if (!payload || typeof payload !== "object") return null
  const model = payload as Record<string, unknown>
  return {
    totalRuns: parseReportedNumber(model.totalRuns),
    successRate: parseReportedNumber(model.successRate),
    recordsProcessed: parseReportedNumber(model.recordsProcessed),
    avgDuration: parseReportedNumber(model.avgDuration),
    activeConnectors: parseReportedNumber(model.activeConnectors),
    totalConnectors: parseReportedNumber(model.totalConnectors),
    changes: {
      totalRuns: parseReportedNumber(
        (model.changes as Record<string, unknown> | undefined)?.totalRuns ?? model.totalRunsChange,
      ),
      successRate: parseReportedNumber(
        (model.changes as Record<string, unknown> | undefined)?.successRate ?? model.successRateChange,
      ),
      recordsProcessed: parseReportedNumber(
        (model.changes as Record<string, unknown> | undefined)?.recordsProcessed ??
          model.recordsProcessedChange,
      ),
      avgLatency: parseReportedNumber(
        (model.changes as Record<string, unknown> | undefined)?.avgLatency ?? model.avgLatencyChange,
      ),
    },
    trends: {
      totalRuns: Array.isArray((model.trends as Record<string, unknown> | undefined)?.totalRuns)
        ? ((model.trends as Record<string, unknown>).totalRuns as unknown[]).map((v) => parseNumber(v, 0))
        : [],
      successRate: Array.isArray((model.trends as Record<string, unknown> | undefined)?.successRate)
        ? ((model.trends as Record<string, unknown>).successRate as unknown[]).map((v) => parseNumber(v, 0))
        : [],
      recordsProcessed: Array.isArray((model.trends as Record<string, unknown> | undefined)?.recordsProcessed)
        ? ((model.trends as Record<string, unknown>).recordsProcessed as unknown[]).map((v) => parseNumber(v, 0))
        : [],
      avgLatency: Array.isArray((model.trends as Record<string, unknown> | undefined)?.avgLatency)
        ? ((model.trends as Record<string, unknown>).avgLatency as unknown[]).map((v) => parseNumber(v, 0))
        : [],
    },
  }
}

function normalizeSeries(payload: unknown) {
  const empty = {
    runVolume: [] as Record<string, unknown>[],
    latencyDistribution: [] as Record<string, unknown>[],
    latencySpikeTime: null as string | null,
  }
  if (!payload || typeof payload !== "object") return empty
  const model = payload as Record<string, unknown>
  const rawRunVolume = Array.isArray(model.runVolume)
    ? model.runVolume
    : Array.isArray(model.series)
      ? model.series
      : null
  return {
    runVolume: rawRunVolume
      ? (rawRunVolume as Record<string, unknown>[]).map((entry) => ({
          ...entry,
          time: String(entry.time ?? entry.timestamp ?? entry.hour ?? "Now"),
          completed: Number(entry.completed ?? 0),
          failed: Number(entry.failed ?? 0),
        }))
      : empty.runVolume,
    latencyDistribution: Array.isArray(model.latencyDistribution)
      ? (model.latencyDistribution as Record<string, unknown>[]).map((entry) => ({
          ...entry,
          time: String(entry.time ?? entry.hour ?? "Now"),
        }))
      : empty.latencyDistribution,
    latencySpikeTime:
      typeof model.latencySpikeTime === "string" && model.latencySpikeTime.trim()
        ? model.latencySpikeTime
        : null,
  }
}

function normalizeInsights(payload: unknown): MetricInsight[] {
  if (!payload || typeof payload !== "object") return []
  const model = payload as Record<string, unknown>
  const raw = Array.isArray(model.insights) ? model.insights : null
  if (!raw) return []
  return raw
    .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object")
    .map((item, index): MetricInsight => {
      const type: MetricInsight["type"] =
        item.type === "anomaly" || item.type === "trend" || item.type === "optimization"
          ? item.type
          : "trend"
      const severity: MetricInsight["severity"] =
        item.severity === "info" ||
        item.severity === "warning" ||
        item.severity === "critical" ||
        item.severity === "success"
          ? item.severity
          : "info"
      return {
        id: String(item.id ?? `insight-${index + 1}`),
        type,
        severity,
        title: String(item.title ?? "Insight"),
        description: String(item.description ?? ""),
        timestamp: String(item.timestamp ?? "recently"),
        relatedWorkflowId: item.relatedWorkflowId ? String(item.relatedWorkflowId) : undefined,
        relatedRunId: item.relatedRunId ? String(item.relatedRunId) : undefined,
        relatedConnectorId: item.relatedConnectorId ? String(item.relatedConnectorId) : undefined,
        suggestedAction: item.suggestedAction ? String(item.suggestedAction) : undefined,
      }
    })
}

// Metric card with trend visualization
/** Daily points arrive as "2026-12-28"; the chart says "Dec 28". Hours stay as they are. */
function axisDay(raw: unknown) {
  const value = String(raw ?? "")
  return /^\d{4}-\d{2}-\d{2}$/.test(value)
    ? new Date(`${value}T00:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" })
    : value
}

function MetricCard({ 
  title, 
  value, 
  change, 
  changeLabel,
  icon: Icon,
  trend,
  accentColor = "emerald",
  lowerIsBetter = false,
}: { 
  title: string
  value: string
  change?: number
  changeLabel?: string
  icon: typeof Activity
  trend?: number[]
  accentColor?: "emerald" | "amber"
  /** A rise in this number is worse, so its change is coloured the other way round. */
  lowerIsBetter?: boolean
}) {
  const isPositive = change === undefined ? null : change >= 0
  const gradientId = `metric-${useId().replace(/:/g, "")}`
  const accents = {
    emerald: { color: "var(--g-emerald)" },
    amber: { color: "var(--g-warmth)" },
  }
  const accent = accents[accentColor]

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="relative overflow-hidden rounded-[14px] border border-divide bg-[color:var(--g-surface-1)]"
    >
      <div className="relative p-4">
        <div className="mb-3 flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
          <p className="flex min-w-0 items-center gap-2 text-xs font-medium text-muted-foreground"><Icon className="size-4 shrink-0" style={{ color: accent.color }} aria-hidden />{title}</p>
          {change !== undefined && (
            <div className={cn(
              "flex items-center gap-1 text-xs font-medium",
              isPositive !== lowerIsBetter ? "text-success" : "text-destructive"
            )}>
              {isPositive ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownRight className="h-3 w-3" />}
              {isPositive ? "+" : ""}{change}%
            </div>
          )}
        </div>
        
        <p className="mb-1 font-sans text-2xl font-medium tabular-nums text-foreground">{value}</p>
        {changeLabel ? <p className="text-xs text-muted-foreground">{changeLabel}</p> : null}
        
        {/* Mini sparkline */}
        {trend?.length ? (
          <div className="mt-3 h-8">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={trend.map((v, i) => ({ v }))}>
                <defs>
                  <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={accent.color} stopOpacity={0.3} />
                    <stop offset="100%" stopColor={accent.color} stopOpacity={0} />
                  </linearGradient>
                </defs>
                <Area
                  type="monotone"
                  dataKey="v"
                  stroke={accent.color}
                  strokeWidth={1.5}
                  fill={`url(#${gradientId})`}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        ) : null}
      </div>
    </motion.div>
  )
}

// AI Insight card
function InsightCard({ insight, onClick }: { insight: MetricInsight; onClick?: () => void }) {
  const router = useRouter()
  const config = {
    anomaly: { icon: AlertTriangle, color: "text-warning", bg: "bg-warning/10", border: "border-warning/20" },
    trend: { icon: TrendingUp, color: "text-info", bg: "bg-info/10", border: "border-info/20" },
    optimization: { icon: Activity, color: "text-[color:var(--g-emerald-deep)]", bg: "bg-[color:var(--g-emerald-pale)]", border: "border-[color:var(--g-emerald)]/25" },
  }
  const cfg = config[insight.type as keyof typeof config]
  const Icon = cfg.icon
  const handleClick = () => {
    if (insight.relatedWorkflowId) {
      router.push(`/workflows/${insight.relatedWorkflowId}`)
    } else if (insight.relatedRunId) {
      router.push(`/runs?run=${insight.relatedRunId}`)
    } else if (insight.relatedConnectorId) {
      router.push(`/connectors/${insight.relatedConnectorId}`)
    }
    onClick?.()
  }

  return (
    <motion.div
      initial={{ opacity: 0, x: -10 }}
      animate={{ opacity: 1, x: 0 }}
      onClick={handleClick}
      className={cn(
        "rounded-lg border p-3 transition-colors hover:bg-card/80 cursor-pointer",
        cfg.border, cfg.bg
      )}
    >
      <div className="flex items-start gap-3">
        <div className={cn("flex h-8 w-8 shrink-0 items-center justify-center rounded-lg", cfg.bg)}>
          <Icon className={cn("h-4 w-4", cfg.color)} />
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium text-foreground mb-0.5">{insight.title.replace(/^(\d+)(.*?)\(s\)/, (_, n: string, noun: string) => `${n}${noun}${n === "1" ? "" : "s"}`)}</p>
          <p className="break-words text-xs text-muted-foreground">{insight.description}</p>
          <p className="text-[10px] text-muted-foreground mt-1">{insight.timestamp}</p>
        </div>
        <Button variant="ghost" size="icon" className="h-7 w-7 shrink-0" tabIndex={-1} aria-hidden="true">
          <Eye className="h-3.5 w-3.5" />
        </Button>
      </div>
    </motion.div>
  )
}

function ChartTooltip({ active, payload, label }: { active?: boolean; payload?: unknown[]; label?: string }) {
  if (!active || !payload?.length) return null
  
  return (
    <div role="tooltip" className="rounded-lg border border-[color:var(--g-bone)]/10 bg-[color:var(--g-carbon)] px-3 py-2 text-[color:var(--g-bone)] shadow-lg">
      <p className="mb-1 text-xs text-[color:var(--g-bone)]/70">{label}</p>
      {(payload as { name: string; value: number; color: string }[]).map((entry, i) => (
        <p key={i} className="flex items-center gap-2 text-xs font-medium">
          <span className="size-2 shrink-0 rounded-full" style={{ backgroundColor: entry.color }} aria-hidden />{entry.name}: {entry.value.toLocaleString()}
        </p>
      ))}
    </div>
  )
}

// Backend /api/metrics only accepts 7d|30d|90d — shorter ranges 400'd and looked "broken".
const timeRangeOptions = [
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
  { value: "90d", label: "Last 90 days" },
]

export default function MetricsPage() {
  const { user } = useAuth()
  const [timeRange, setTimeRange] = useState("7d")
  const [isExporting, setIsExporting] = useState(false)
  const [autoRefresh, setAutoRefresh] = useState(true)

  const handleExport = async () => {
    setIsExporting(true)
    try {
      const response = await apiFetch(`/api/metrics/export?range=${timeRange}&format=csv`)
      if (!response.ok) throw new Error("Export failed")
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement("a")
      a.href = url
      a.download = `gravitre-metrics-${timeRange}-${new Date().toISOString().split("T")[0]}.csv`
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
      URL.revokeObjectURL(url)
      toast.success("Exported")
    } catch (err) {
      console.error("[v0] Export failed:", err)
      toast.error("Couldn’t export. Try again.")
    } finally {
      setIsExporting(false)
    }
  }

  const handleRefresh = () => {
    void mutateOverview()
    void mutateSeries()
    void mutateInsights()
    void mutateThroughput()
    toast.success("Metrics refreshed")
  }
  
  const { data: overviewData, error: overviewError, isLoading, isValidating, mutate: mutateOverview } = useSWR<unknown>(
    user ? ["metrics-overview", timeRange] : null,
    () => metricsApi.overview(timeRange),
    {
      revalidateOnFocus: false,
      refreshInterval: autoRefresh ? 15000 : 0,
    }
  )
  const { data: seriesData, mutate: mutateSeries } = useSWR(
    user ? ["metrics-runs", timeRange] : null,
    () => metricsApi.runs(timeRange),
    {
      revalidateOnFocus: false,
      refreshInterval: autoRefresh ? 15000 : 0,
    }
  )
  const { data: insightsData, mutate: mutateInsights } = useSWR(
    user ? ["metrics-insights", timeRange] : null,
    () => metricsApi.insights(timeRange),
    {
      revalidateOnFocus: false,
      refreshInterval: autoRefresh ? 60000 : 0,
    }
  )
  const { data: throughputDataRaw, mutate: mutateThroughput } = useSWR(
    user ? "metrics-weekly-throughput" : null,
    () => metricsApi.weeklyThroughput(),
    {
      revalidateOnFocus: false,
      refreshInterval: autoRefresh ? 60000 : 0,
    }
  )

  const overview = normalizeOverview(overviewData)
  const series = normalizeSeries(seriesData)
  const insights = normalizeInsights(insightsData)
  const runData = series.runVolume.map((point) => ({ ...point, time: axisDay(point.time) }))
  const latencyData = series.latencyDistribution.map((point) => ({ ...point, time: axisDay(point.time) }))
  const latencySpikeTime = series.latencySpikeTime
  const { days: throughputData, target: throughputTarget } = normalizeWeeklyThroughput(throughputDataRaw)

  return (
    <AppShell title={SURFACE_COPY.pages.metrics.title}>
      <div className="flex h-full flex-col bg-[color:var(--g-canvas)]" data-composition="understand">

        {/* Focusable so keyboard users can scroll it (axe scrollable-region-focusable). */}
        <div className="flex-1 overflow-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" tabIndex={0} role="region" aria-label="Metrics">
          <div className="space-y-4 p-4 pb-24 md:space-y-6 md:p-6 md:pb-28">
            <PageHero
              eyebrow="Metrics"
              title="Run performance"
              description="How many runs finished, and how fast."
              art="spot-reports"
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="outline" size="sm" className="h-11 gap-2">
                        <Calendar className="h-3.5 w-3.5" />
                        <span className="hidden sm:inline">Last</span> {timeRangeOptions.find(o => o.value === timeRange)?.label.replace("Last ", "") || "7 days"}
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      {timeRangeOptions.map((option) => (
                        <DropdownMenuItem 
                          key={option.value}
                          onSelect={() => {
                            setTimeRange(option.value)
                            toast.success(`Showing ${option.label.toLowerCase()}`)
                          }}
                          className="gap-2"
                        >
                          {option.label}
                          {timeRange === option.value && <Check className="h-3.5 w-3.5 ml-auto" />}
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuContent>
                  </DropdownMenu>
                  <Button 
                    variant="outline" 
                    size="sm" 
                    className="h-11 w-11 p-0" 
                    onClick={handleRefresh}
                    aria-label="Refresh metrics"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${isLoading || isValidating ? "animate-spin" : ""}`} />
                  </Button>
                  <Button
                    variant={autoRefresh ? "default" : "outline"}
                    size="sm"
                    className="h-11 gap-2"
                    onClick={() => setAutoRefresh(!autoRefresh)}
                    aria-pressed={autoRefresh}
                  >
                    <Activity className={`h-3.5 w-3.5 ${autoRefresh ? "animate-pulse" : ""}`} />
                    <span className="sr-only sm:not-sr-only">{autoRefresh ? "Live" : "Paused"}</span>
                  </Button>
                  <Button 
                    variant="outline" 
                    size="sm" 
                    className="h-11 gap-2"
                    onClick={handleExport}
                    disabled={isExporting}
                  >
                    <Download className={`h-3.5 w-3.5 ${isExporting ? "animate-pulse" : ""}`} />
                    <span className="sr-only sm:not-sr-only">{isExporting ? "Exporting..." : "Export"}</span>
                  </Button>
                </div>
              }
            >
              <a
                href="/intelligence"
                className="inline-flex min-h-11 items-center text-sm text-primary underline-offset-4 hover:underline"
              >
                Back to Intelligence
              </a>
            </PageHero>
            {overviewError ? (
              <WorkSectionErrorCard
                title="Could not load metrics"
                message={overviewError instanceof Error ? overviewError.message : "Try again in a moment."}
                onRetry={() => void mutateOverview()}
              />
            ) : null}
            {/* Top Stats Grid */}
            <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3 md:gap-4">
              <MetricCard
                title="Total runs"
                value={formatMetricValue(isLoading, overview?.totalRuns, (n) => n.toLocaleString())}
                change={overview?.changes?.totalRuns ?? undefined}
                trend={overview?.trends?.totalRuns}
                icon={Activity}
              />
              <MetricCard
                title="Success rate"
                value={formatMetricValue(isLoading, overview?.successRate, (n) => `${n.toFixed(1)}%`)}
                change={overview?.successRate == null ? undefined : (overview.changes?.successRate ?? undefined)}
                trend={overview?.trends?.successRate}
                icon={CheckCircle2}
              />
              <MetricCard
                title="Records handled"
                value={formatMetricValue(isLoading, overview?.recordsProcessed, formatRecordsCount)}
                change={overview?.changes?.recordsProcessed ?? undefined}
                trend={overview?.trends?.recordsProcessed}
                icon={Zap}
              />
              <MetricCard
                title="Average time"
                value={formatMetricValue(isLoading, overview?.avgDuration, (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${Math.round(n)} ms`))}
                change={overview?.avgDuration == null ? undefined : (overview.changes?.avgLatency ?? undefined)}
                trend={overview?.trends?.avgLatency}
                icon={Clock}
                lowerIsBetter
                accentColor={overview?.changes?.avgLatency && overview.changes.avgLatency > 0 ? "amber" : "emerald"}
              />
              <MetricCard
                title="Connected apps"
                value={
                  overview?.activeConnectors == null && overview?.totalConnectors == null
                    ? isLoading ? "—" : "Not available"
                    : `${overview?.activeConnectors ?? "—" }/${overview?.totalConnectors ?? "—"}`
                }
                icon={Activity}
              />
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 md:gap-6">
              {/* Run Volume Chart */}
              <div className="lg:col-span-2 overflow-hidden rounded-[var(--np-radius-lg)] border border-divide bg-[color:var(--g-surface-1)] shadow-[var(--np-shadow)]">
                <div className="flex items-center justify-between border-b border-divide px-4 py-3">
                  <h3 className="text-sm font-medium text-foreground">Runs</h3>
                  <div className="flex items-center gap-4 text-xs">
                    <div className="flex items-center gap-1.5">
                      <span className="h-2 w-2 rounded-full bg-success" />
                      <span className="text-muted-foreground">Completed</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="h-2 w-2 rounded-full bg-destructive" />
                      <span className="text-muted-foreground">Failed</span>
                    </div>
                  </div>
                </div>
                <div className="p-4">
                  <ResponsiveContainer width="100%" height={240}>
                    <AreaChart data={runData}>
                      <defs>
                        <linearGradient id="colorCompleted" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="var(--g-emerald)" stopOpacity={0.4} />
                          <stop offset="95%" stopColor="var(--g-emerald)" stopOpacity={0} />
                        </linearGradient>
                        <linearGradient id="colorFailed" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="var(--g-danger)" stopOpacity={0.4} />
                          <stop offset="95%" stopColor="var(--g-danger)" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--g-border-subtle)" vertical={false} />
                      <XAxis dataKey="time" tick={{ fill: "var(--g-text-muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
                      <YAxis tick={{ fill: "var(--g-text-muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
                      <Tooltip content={<ChartTooltip />} />
                      <Area
                        type="monotone"
                        dataKey="completed"
                        name="Completed"
                        stroke="var(--g-emerald)"
                        strokeWidth={2}
                        fillOpacity={1}
                        fill="url(#colorCompleted)"
                      />
                      <Area
                        type="monotone"
                        dataKey="failed"
                        name="Failed"
                        stroke="var(--g-danger)"
                        strokeWidth={2}
                        fillOpacity={1}
                        fill="url(#colorFailed)"
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </div>

              {/* Meson Insights Panel */}
              <div className="overflow-hidden rounded-[var(--np-radius-lg)] border border-divide bg-[color:var(--g-surface-1)] shadow-[var(--np-shadow)]">
                <div className="flex items-center gap-2 border-b border-divide px-4 py-3">
                  <NucleoIntelligence className="h-4 w-4 text-[color:var(--g-emerald-deep)]" />
                  <h3 className="text-sm font-medium text-foreground">What stands out</h3>
                </div>
                <div className="p-3 space-y-2 max-h-[280px] overflow-auto">
                  {insightsData && insights.length === 0 ? <p className="text-sm text-muted-foreground">Nothing stands out in this period.</p> : null}
                  {insights.map((insight) => (
                    <InsightCard key={insight.id} insight={insight} />
                  ))}
                </div>
              </div>
            </div>

            {/* Bottom Charts */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 md:gap-6">
              {/* Latency Chart with anomaly markers */}
              <div className="overflow-hidden rounded-[var(--np-radius-lg)] border border-divide bg-[color:var(--g-surface-1)] shadow-[var(--np-shadow)]">
                <div className="flex items-center justify-between border-b border-divide px-4 py-3">
                  <h3 className="text-sm font-medium text-foreground">How long runs take, in milliseconds</h3>
                  {latencySpikeTime ? (
                    <div className="flex items-center gap-1 px-2 py-1 rounded-md bg-warning/10">
                      <AlertTriangle className="h-3 w-3 text-warning" />
                      <span className="text-[10px] font-medium text-warning">
                        Slowest at {latencySpikeTime}
                      </span>
                    </div>
                  ) : latencyData.length === 0 && !isLoading ? (
                    <span className="text-[10px] text-muted-foreground">No timings by hour or day for this period</span>
                  ) : null}
                </div>
                <div className="p-4">
                  <ResponsiveContainer width="100%" height={200}>
                    <LineChart data={latencyData}>
                      <defs>
                        <linearGradient id="latencyGlow" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor="var(--g-emerald)" stopOpacity={0.3} />
                          <stop offset="100%" stopColor="var(--g-emerald)" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--g-border-subtle)" vertical={false} />
                      <XAxis dataKey="time" tick={{ fill: "var(--g-text-muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
                      <YAxis tick={{ fill: "var(--g-text-muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
                      <Tooltip content={<ChartTooltip />} />
                      {latencySpikeTime ? (
                        <ReferenceLine x={latencySpikeTime} stroke="var(--g-warmth)" strokeDasharray="3 3" />
                      ) : null}
                      <Line type="monotone" dataKey="p50" name="Typical" stroke="var(--g-emerald)" strokeWidth={2} dot={false} />
                      <Line type="monotone" dataKey="p95" name="Slowest 5%" stroke="var(--g-warmth)" strokeWidth={2} dot={false} />
                      <Line type="monotone" dataKey="p99" name="Slowest 1%" stroke="var(--g-danger)" strokeWidth={2} dot={false} />
                    </LineChart>
                  </ResponsiveContainer>
                  <div className="flex items-center justify-center gap-6 mt-3">
                    <div className="flex items-center gap-1.5">
                      <span className="h-2 w-2 rounded-full bg-[color:var(--g-emerald)]" />
                      <span className="text-xs text-muted-foreground">Typical</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="h-2 w-2 rounded-full bg-[color:var(--g-warmth)]" />
                      <span className="text-xs text-muted-foreground">Slowest 5%</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="h-2 w-2 rounded-full bg-[color:var(--g-danger)]" />
                      <span className="text-xs text-muted-foreground">Slowest 1%</span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Throughput with target line */}
              <div className="overflow-hidden rounded-[var(--np-radius-lg)] border border-divide bg-[color:var(--g-surface-1)] shadow-[var(--np-shadow)]">
                <div className="border-b border-divide px-4 py-3">
                  <h3 className="text-sm font-medium text-foreground">Records handled by day</h3>
                </div>
                <div className="p-4">
                  {!throughputData ? (
                    <p className="py-10 text-sm text-muted-foreground">Nothing to show for this period.</p>
                  ) : (
                  <ResponsiveContainer width="100%" height={200}>
                    <BarChart data={throughputData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--g-border-subtle)" vertical={false} />
                      <XAxis dataKey="day" tick={{ fill: "var(--g-text-muted)", fontSize: 10 }} axisLine={false} tickLine={false} />
                      <YAxis tick={{ fill: "var(--g-text-muted)", fontSize: 10 }} axisLine={false} tickLine={false} tickFormatter={(v) => `${(v / 1000).toFixed(0)}k`} />
                      <Tooltip content={<ChartTooltip />} />
                      {throughputTarget != null && throughputTarget > 0 && (
                        <ReferenceLine
                          y={throughputTarget}
                          stroke="var(--g-emerald)"
                          strokeDasharray="5 5"
                          label={{
                            value: "Target",
                            fill: "var(--g-emerald)",
                            fontSize: 10,
                            position: "right",
                          }}
                        />
                      )}
                      <Bar 
                        dataKey="records" 
                        name="Records"
                        fill="var(--g-emerald)"
                        radius={[4, 4, 0, 0]}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  )
}
