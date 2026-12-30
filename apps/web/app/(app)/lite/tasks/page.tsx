"use client"

import { useState } from "react"
import useSWR from "swr"
import Link from "next/link"
import { Button } from "@/components/ui/button"
import { relativeTime } from "@/lib/agent-job-result"
import { Icon, type IconName } from "@/lib/icons"
import { cn } from "@/lib/utils"
import { liteApi } from "@/lib/api"
import { runStatusLabel } from "@/lib/runs/run-outcome-story"
import type { LiteTask } from "@/types/api"
import { useAuth } from "@/lib/auth-context"
import { toast } from "@/components/agents/overlays/toast"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { LitePageShell } from "@/components/gravitre/lite-page-shell"
import { HubTabs } from "@/components/gravitre/hub-tabs"

const statusConfig = {
  pending: { icon: "clock", className: "" },
  waiting: { icon: "clock", className: "" },
  processing: { icon: "spinner", className: "animate-spin motion-reduce:animate-none" },
  completed: { icon: "check", className: "" },
  review: { icon: "clock", className: "" },
  failed: { icon: "error", className: "" },
  cancelled: { icon: "error", className: "" },
}

const STATUS_TEXT: Record<string, string> = {
  pending: "text-muted-foreground",
  waiting: "text-warning",
  review: "text-warning",
  cancelled: "text-muted-foreground",
  processing: "text-success",
  completed: "text-success",
  failed: "text-destructive",
}

type TaskFilter = "all" | LiteTask["status"]

const FILTER_TABS: { id: TaskFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "waiting", label: "Waiting for approval" },
  { id: "pending", label: "Queued" },
  { id: "processing", label: "Running" },
  { id: "completed", label: "Completed" },
  { id: "review", label: "Needs a look" },
  { id: "failed", label: "Failed" },
  { id: "cancelled", label: "Stopped" },
]

export default function LiteTasksPage() {
  const { user, loading } = useAuth()
  const [cancellingId, setCancellingId] = useState<string | null>(null)
  const [filter, setFilter] = useState<TaskFilter>("all")
  const { data, isLoading, error, mutate } = useSWR(
    user ? ["lite-tasks", user.id, filter] : null,
    () => liteApi.listTasks(filter === "all" ? undefined : { status: filter }),
    { revalidateOnFocus: false, refreshInterval: 10000 },
  )

  const handleCancel = async (id: string) => {
    if (cancellingId) return
    setCancellingId(id)
    try {
      await liteApi.cancelTask(id)
      toast.success("Task cancelled")
      await mutate()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Unable to cancel task")
    } finally {
      setCancellingId(null)
    }
  }

  if (!loading && !isLoading && !user) {
    return (
      <LitePageShell title="My tasks" description="Sign in to continue." art="moment-focus-time">
        <p className="text-sm text-muted-foreground">Sign in required.</p>
      </LitePageShell>
    )
  }

  const tasks = data?.tasks ?? []

  return (
    <LitePageShell
      title="My tasks"
      description="Work you gave your agents."
      art="moment-focus-time"
      loading={loading || isLoading}
      loadingLabel="Loading tasks"
      actions={
        <Button asChild className="gap-2">
          <Link href="/lite/assign">
            <Icon name="plus" size="sm" />
            New task
          </Link>
        </Button>
      }
      headerChildren={
        <HubTabs
          tabs={FILTER_TABS}
          active={filter}
          onSelect={setFilter}
          ariaLabel="Task status filters"
          size="sm"
        />
      }
    >
      {error ? <WorkSectionErrorCard title="Could not load tasks" message={error instanceof Error ? error.message : "Try again to retrieve the latest data."} onRetry={() => void mutate()} /> : null}
      <ul className="flex flex-col divide-y divide-divide overflow-hidden rounded-[16px] empty:hidden border border-divide bg-[color:var(--g-surface-1)] px-4 sm:px-5">
        {tasks.map((task) => {
          const status = statusConfig[task.status as keyof typeof statusConfig] ?? { icon: "clock", className: "" }
          const isActive = (["pending", "waiting", "processing"].includes(task.status) && task.run_status !== "verifying") || task.run_status === "paused"
          const timeLabel =
            task.status === "completed" && task.completed_at
              ? `Finished ${relativeTime(task.completed_at)}`
              : `Started ${relativeTime(task.created_at)}`

          return (
            <li key={task.id} className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:gap-6">
              <div className="flex min-w-0 flex-1 flex-col gap-1">
                <div className="flex min-w-0 items-center gap-2">
                  <Icon
                    name={status.icon as IconName}
                    size="sm"
                    aria-hidden="true"
                    className={cn("shrink-0", STATUS_TEXT[task.status], status.className)}
                  />
                  <h3 className="min-w-0 break-words font-medium text-foreground">{task.workflow_name}</h3>
                  <span className={cn("shrink-0 text-xs font-medium", STATUS_TEXT[task.status])}>
                    {task.run_status ? runStatusLabel(task.run_status) : "Status not available"}
                  </span>
                </div>
                <p className="break-words pl-6 text-sm text-muted-foreground">
                  {task.input_summary ? <>{task.input_summary}<span aria-hidden="true">{" · "}</span></> : null}
                  <time dateTime={task.completed_at ?? task.created_at} title={new Date(task.completed_at ?? task.created_at).toLocaleString()}>
                    {timeLabel}
                  </time>
                </p>
                {task.status === "failed" && task.error ? (
                  <p className="pl-6 text-sm text-destructive">{task.error}</p>
                ) : null}
              </div>

              <div className="flex shrink-0 flex-wrap gap-2 pl-6 sm:pl-0">
                {task.status === "completed" && (
                  <Button asChild size="sm" variant="outline">
                    <Link href="/lite/deliverables">View deliverables</Link>
                  </Button>
                )}
                {task.status === "failed" && (
                  <Button asChild size="sm" variant="outline">
                    <Link href="/lite/assign">Assign again</Link>
                  </Button>
                )}
                {task.status === "waiting" || task.status === "review" ? (
                  <Button asChild size="sm" variant="outline">
                    <Link href={`/runs/${task.id}`}>{task.status === "waiting" ? "See what it will do" : "See what happened"}</Link>
                  </Button>
                ) : null}
                {isActive && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="text-muted-foreground"
                    disabled={Boolean(cancellingId)}
                    onClick={() => handleCancel(task.id)}
                  >
                    {cancellingId === task.id ? "Cancelling…" : "Cancel"}
                  </Button>
                )}
              </div>
            </li>
          )
        })}
        {!error && !tasks.length ? (
          <li className="p-8 text-center text-sm text-muted-foreground">Tasks you assign appear here.</li>
        ) : null}
      </ul>
    </LitePageShell>
  )
}
