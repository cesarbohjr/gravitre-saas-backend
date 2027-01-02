"use client"

import useSWR from "swr"
import Link from "next/link"
import { useParams } from "next/navigation"
import { usePublishGravitreAISelection } from "@/components/gravitre/ai-workspace-provider"
import { AppShell } from "@/components/gravitre/app-shell"
import { GravitrePageHeader } from "@/components/gravitre/nodus-product"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { Illustration } from "@/components/gravitre/illustration"
import { AskGravitreSummonButton } from "@/components/intelligence/ask-gravitre-summon-button"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { Badge } from "@/components/ui/badge"
import { ArrowLeft, Target } from "lucide-react"
import { GoalProgressSummary, MilestoneTrack } from "@/components/goals/goal-progress"
import { GoalMeasured } from "@/components/goals/goal-measured"
import { GoalLinkedProgress } from "@/components/goals/goal-linked-progress"
import { ObjectiveGoalPage } from "@/components/goals/objective-goal-page"
import { fetcher } from "@/lib/fetcher"
import { plainLabel } from "@/lib/display-names"
import { departmentLabel } from "@/lib/goal-insights"
import { describeGoalLoadError, goalAccessRefused } from "@/lib/goals/goal-load-error"
import { useActiveWorkspaceScope, useApprovalWorkspace } from "@/lib/use-approval-workspace"

/** Core `GOAL_CATEGORY`: a goal with a canonical, source-verified measure. */
const CANONICAL_CATEGORY = "objective"

interface GoalProgressPayload {
  goal: { id: string; objective: string; status?: string; category?: string | null; department?: string | null }
  completionPercentage?: number | null
  milestoneStatus?: Array<{ id: string; title: string; status?: string }> | null
}

export default function GoalDetailPage() {
  const { id: goalId } = useParams<{ id: string }>()
  // Keyed by user, workspace and environment: switching never shows one workspace's goal in another.
  const { identity } = useApprovalWorkspace()
  const { scope } = useActiveWorkspaceScope(identity)
  const { data: loaded, error, isLoading, mutate } = useSWR<GoalProgressPayload>(
    goalId && identity && scope ? ([`/api/goals/${goalId}/progress`, identity.userId, identity.workspace] as const) : null,
    ([url]: readonly [string, string, string]) => fetcher<GoalProgressPayload>(url, { workspaceScope: scope }),
    { keepPreviousData: false },
  )
  // A refusal also takes back what was already on the page.
  const data = goalAccessRefused(error) ? undefined : loaded
  usePublishGravitreAISelection(data?.goal ? { kind: "goal", id: data.goal.id, label: data.goal.objective } : null)
  const reported = data?.completionPercentage
  const progress = typeof reported === "number" && Number.isFinite(reported) ? Math.min(100, Math.max(0, reported)) : null
  const milestones = data?.milestoneStatus
  // Plain wording for a failed first load; Core's refusal itself is unchanged (see describeGoalLoadError).
  const problem = error && !data ? describeGoalLoadError(error) : null

  // A canonical goal is measured by Core: show the verified ledger on the same Goal route.
  if (goalId && data?.goal?.category === CANONICAL_CATEGORY) return <ObjectiveGoalPage goalId={goalId} />

  return (
    <AppShell title={data?.goal?.objective ?? "Goal"}>
      <div className="mx-auto max-w-4xl space-y-6 pb-[calc(80px+env(safe-area-inset-bottom))]" data-composition="operate">
        <GravitrePageHeader
          eyebrow="Goals"
          title={data?.goal?.objective ?? (isLoading ? "Loading…" : problem ? problem.title : "Goal")}
          description={departmentLabel(data?.goal?.department) ?? undefined}
          icon={<Target className="h-5 w-5" />}
          actions={<div className="flex flex-wrap items-center gap-2"><AskGravitreSummonButton label="Review this goal" prompt="Review progress and reported milestones for this goal, and suggest the next useful action." /><Button variant="ghost" size="sm" asChild className="min-h-11 gap-2"><Link href="/goals"><ArrowLeft className="h-4 w-4" />Back to goals</Link></Button></div>}
        >
          {data?.goal ? <div className="flex flex-wrap gap-2 pt-1">
            {data.goal.status ? <Badge variant="outline" >{plainLabel(data.goal.status)}</Badge> : null}
            {data.goal.category ? <Badge variant="outline" >{plainLabel(data.goal.category)}</Badge> : null}
          </div> : null}
        </GravitrePageHeader>
        <div className="space-y-6 px-[var(--np-page-pad-sm)] sm:px-[var(--np-page-pad)]">
          {error && !data ? <Illustration name="moment-error" width={160} /> : null}
          {error && data ? <WorkSectionErrorCard title="Could not refresh goal" message="This is the last version Gravitre read. Try again for the latest." onRetry={() => void mutate()} /> : null}
          {problem && !data ? (
            <div data-testid="goal-load-error" data-error-status={problem.status ?? undefined}>
              <WorkSectionErrorCard title={problem.title} message={problem.message} onRetry={problem.retry ? () => void mutate() : undefined} />
            </div>
          ) : null}
          {isLoading && !data ? <Skeleton className="h-48 w-full" /> : data ? <>
            <GoalMeasured goalId={data.goal.id} workspace={identity?.workspace ?? ""}>
              <GoalProgressSummary progress={progress} milestones={milestones ?? null} />
            </GoalMeasured>
            <section aria-labelledby="goal-milestones-heading">
              <h2 id="goal-milestones-heading" className="font-sans text-xl font-medium">Plan milestones</h2>
              {milestones == null ? <p className="mt-4 text-sm text-muted-foreground">No milestones yet.</p> : milestones.length === 0 ? <div className="mt-4"><Illustration name="moment-focus-time" width={140} className="mb-3" /><p className="text-sm text-muted-foreground">No milestones yet.</p></div> : <MilestoneTrack milestones={milestones} />}
            </section>
            <GoalLinkedProgress goalId={data.goal.id} />
          </> : !error && !isLoading ? <p className="text-sm text-muted-foreground">This goal has no details yet.</p> : null}
        </div>
      </div>
    </AppShell>
  )
}
