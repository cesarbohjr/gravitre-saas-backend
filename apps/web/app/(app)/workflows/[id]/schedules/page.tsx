"use client"

import { useCallback, useMemo, useState, use } from "react"
import Link from "next/link"
import { AppShell } from "@/components/gravitre/app-shell"
import { Button } from "@/components/ui/button"
import { GravitrePageHeader, LiveStatus } from "@/components/gravitre/nodus-product"
import { PAGE_FRAME, RADIUS } from "@/lib/design-system"
import { cn } from "@/lib/utils"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { ArrowLeft, Plus, RefreshCw, CalendarClock } from "lucide-react"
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

  const handleRangeChange = useCallback((from: Date, to: Date) => {
    setRange({ from: from.toISOString(), to: to.toISOString() })
  }, [])

  const handleKindsChange = useCallback((next: ScheduleKind[]) => {
    setKinds(next.length >= 3 ? undefined : next)
  }, [])

  return (
    <AppShell title="Schedules">
      <div className={PAGE_FRAME} data-composition="operate">
        <div className="shrink-0 px-4 pt-3">
          <Link
            href={`/workflows/${id}`}
            className="inline-flex min-h-11 shrink-0 items-center gap-1.5 self-start text-sm font-medium text-muted-foreground transition-colors hover:text-foreground"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to workflow
          </Link>
        </div>

        <GravitrePageHeader
          className="min-w-0"
          title="Workflow schedules"
          description={
            items.find((item) => item.cron)?.cron
              ? describeCron(items.find((item) => item.cron)!.cron!)
              : "When this workflow runs."
          }
          icon={<CalendarClock className="h-5 w-5" />}
          status={
            <LiveStatus tone={isLoading ? "idle" : items.length > 0 ? "live" : "idle"}>
              {isLoading ? "Loading schedules" : items.length > 0 ? `${items.length} in this period` : "No schedules in this period"}
            </LiveStatus>
          }
          actions={
            <>
              <Button
                size="sm"
                className={cn("shrink-0 gap-2", RADIUS.control)}
                onClick={() => setCreateOpen(true)}
              >
                <Plus className="h-3.5 w-3.5" />
                New schedule
              </Button>
              <Button
                variant="outline"
                size="sm"
                className={cn("shrink-0 gap-2", RADIUS.control)}
                onClick={refresh}
                disabled={isLoading}
              >
                <RefreshCw className={cn("h-3.5 w-3.5", isLoading && "animate-spin")} />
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
          <SchedulesView
            items={items}
            loading={isLoading}
            onRangeChange={handleRangeChange}
            onActiveKindsChange={handleKindsChange}
            workflowOptions={[{ id, name: "This workflow" }]}
            onRefresh={refresh}
          />
        )}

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
