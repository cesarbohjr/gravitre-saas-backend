"use client"

import { useCallback, useMemo, useState, use } from "react"
import { AppShell } from "@/components/gravitre/app-shell"
import { Button } from "@/components/ui/button"
import { HeroPill, PageHero } from "@/components/gravitre/page-hero"
import { SchedulesArt } from "@/components/dashboard/art/dashboard-art"
import { PAGE_FRAME } from "@/lib/design-system"
import { cn } from "@/lib/utils"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { Plus, RefreshCw } from "lucide-react"
import { describeCron, plainItem, type ScheduleKind } from "@/lib/schedules"
import { useSchedules } from "@/lib/use-schedules"
import { ScheduleEditorDialog } from "@/components/schedules/schedule-editor-dialog"
import { SchedulesView } from "@/app/(app)/schedules/_components/schedules-view"
import { monthWindow } from "@/app/(app)/schedules/_components/shared"

export default function WorkflowSchedulesPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params)

  const [range, setRange] = useState(() => monthWindow(new Date()))
  const [kinds, setKinds] = useState<ScheduleKind[] | undefined>(undefined)
  const [createOpen, setCreateOpen] = useState(false)

  const { items: rawItems, isLoading, error, refresh } = useSchedules({
    workflowId: id,
    from: range.from,
    to: range.to,
    kinds,
  })

  const items = useMemo(() => rawItems.map(plainItem), [rawItems])
  const cron = items.find((item) => item.cron)?.cron

  const handleRangeChange = useCallback((from: Date, to: Date) => {
    setRange({ from: from.toISOString(), to: to.toISOString() })
  }, [])

  const handleKindsChange = useCallback((next: ScheduleKind[]) => {
    setKinds(next.length >= 3 ? undefined : next)
  }, [])

  return (
    <AppShell title="Schedules">
      <div className={PAGE_FRAME} data-composition="operate">
        <div className="space-y-5 px-[var(--np-page-pad-sm)] pt-5 sm:px-[var(--np-page-pad)]">
        <PageHero
          art={<SchedulesArt />}
          eyebrow="Workflow"
          back={{ href: `/workflows/${id}`, label: "Back to workflow" }}
          title="Workflow schedules"
          description={cron ? describeCron(cron) : "When this workflow runs."}
          pills={
            <HeroPill tone={!isLoading && items.length > 0 ? "green" : undefined}>
              {isLoading ? "Loading schedules" : items.length > 0 ? `${items.length} in this period` : "Nothing in this period"}
            </HeroPill>
          }
          buttons={
            <>
              <Button className="gap-2" onClick={() => setCreateOpen(true)}>
                <Plus className="size-4" aria-hidden />
                New schedule
              </Button>
              <Button variant="outline" className="gap-2" onClick={refresh} disabled={isLoading}>
                <RefreshCw className={cn("size-4", isLoading && "animate-spin")} aria-hidden />
                Refresh
              </Button>
            </>
          }
        />

        {error && items.length === 0 ? (
          <>
          <Illustration name="moment-error" width={160} className="mb-3" />
          <WorkSectionErrorCard
            title="Couldn't load schedules"
            message="Check your connection and try again."
            onRetry={refresh}
          />
          </>
        ) : (
          <section aria-label="Calendar" className="min-w-0 rounded-[20px] border border-divide [--background:var(--g-surface-1)] bg-[color:var(--g-surface-1)] p-3 sm:p-5">
            <SchedulesView
              items={items}
              loading={isLoading}
              onRangeChange={handleRangeChange}
              onActiveKindsChange={handleKindsChange}
              workflowOptions={[{ id, name: "This workflow" }]}
              onRefresh={refresh}
            />
          </section>
        )}

        </div>

        <ScheduleEditorDialog
          open={createOpen}
          onOpenChange={setCreateOpen}
          workflows={[{ id, name: "This workflow" }]}
          lockedWorkflowId={id}
          onSaved={() => refresh()}
        />
      </div>
    </AppShell>
  )
}
