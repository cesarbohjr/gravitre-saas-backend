"use client"

import { useState } from "react"
import useSWR from "swr"
import { Badge } from "@/components/ui/badge"
import { liteApi } from "@/lib/api"
import { useAuth } from "@/lib/auth-context"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { runStatusLabel } from "@/lib/runs/run-outcome-story"
import { LitePageShell } from "@/components/gravitre/lite-page-shell"
import { HubTabs } from "@/components/gravitre/hub-tabs"
import { GravitreMetric } from "@/components/gravitre/nodus-product"

type RangeId = "7d" | "30d" | "90d"

const RANGE_TABS: { id: RangeId; label: string }[] = [
  { id: "7d", label: "7 days" },
  { id: "30d", label: "30 days" },
  { id: "90d", label: "90 days" },
]

export default function LiteResultsPage() {
  const { user, loading } = useAuth()
  const [range, setRange] = useState<RangeId>("30d")
  const { data, isLoading, error, mutate } = useSWR(
    user ? ["lite-results", user.id, range] : null,
    () => liteApi.getResults(range),
    { revalidateOnFocus: false, refreshInterval: 20000 },
  )

  if (!loading && !isLoading && !user) {
    return (
      <LitePageShell title="Results" description="Sign in to continue." art="spot-reports">
        <p className="text-sm text-muted-foreground">Sign in required.</p>
      </LitePageShell>
    )
  }

  const summary = data?.summary

  return (
    <LitePageShell
      title="Results"
      description="Work your agents finished."
      art="spot-reports"
      loading={loading || isLoading}
      loadingLabel="Loading results"
      headerChildren={
        <HubTabs
          tabs={RANGE_TABS}
          active={range}
          onSelect={setRange}
          ariaLabel="Results time range"
          size="sm"
        />
      }
    >
      {error ? <WorkSectionErrorCard title="Could not load results" message={error instanceof Error ? error.message : "Try again to retrieve the latest data."} onRetry={() => void mutate()} /> : null}
      <p className="mb-4 text-sm text-muted-foreground">Finished work in Gravitre. It doesn’t measure time saved.</p>

      <section className="mb-4 grid grid-cols-1 gap-[var(--np-kpi-gap)] sm:grid-cols-2 lg:grid-cols-4">
        <GravitreMetric
          label="Tasks finished"
          value={summary?.tasks_completed ?? "Not available"}
        />
        <GravitreMetric
          label="Success rate"
          value={summary?.success_rate == null ? "Not available" : `${summary.success_rate}%`}
        />
        <GravitreMetric
          label="Average hours to finish"
          value={summary?.avg_completion_time_hours ?? "Not available"}
        />
        <GravitreMetric
          label="Workflows used"
          value={summary?.by_workflow?.length ?? "Not available"}
        />
      </section>

      <div className="mb-2 flex items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-foreground">
          Results by workflow
        </h2>
      </div>
      <div className="mb-6 divide-y divide-divide overflow-hidden rounded-[16px] empty:hidden border border-divide bg-[color:var(--g-surface-1)] px-4 sm:px-5">
        {(summary?.by_workflow ?? []).map((item) => (
          <div key={item.workflow_name} className="py-3">
            <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
              <p className="min-w-0 break-words font-medium">{item.workflow_name}</p>
              <Badge variant="outline">{item.count}</Badge>
            </div>
          </div>
        ))}
        {!error && !summary?.by_workflow?.length ? (
          <div className="p-6 text-sm text-muted-foreground md:col-span-2">
            {summary?.by_workflow == null ? "Couldn’t read results by workflow." : "No results in this period."}
          </div>
        ) : null}
      </div>

      <div>
        <h2 className="mb-4 text-base font-semibold text-foreground">
          Recent tasks
        </h2>
        <div className="divide-y divide-divide overflow-hidden rounded-[16px] empty:hidden border border-divide bg-[color:var(--g-surface-1)] px-4 sm:px-5">
          {(data?.recent ?? []).map((task) => (
            <div key={task.id} className="py-3">
              <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
                <p className="min-w-0 break-words text-sm font-medium">{task.workflow_name}</p>
                <Badge variant="outline">{runStatusLabel(task.run_status ?? "")}</Badge>
              </div>
              {task.input_summary ? <p className="mt-1 text-xs text-muted-foreground">{task.input_summary}</p> : null}
            </div>
          ))}
          {data?.recent && data.recent.length === 0 ? (
            <p className="py-4 text-sm text-muted-foreground">No tasks in this period.</p>
          ) : null}
        </div>
      </div>
    </LitePageShell>
  )
}
