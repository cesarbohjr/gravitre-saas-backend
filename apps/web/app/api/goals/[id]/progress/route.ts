import { NextRequest, NextResponse } from "next/server"
import { snakeToCamel } from "@/lib/supabase/transforms"
import { createSupabaseRouteClient, resolveOrgId } from "@/lib/supabase/server"

interface RouteParams {
  params: Promise<{ id: string }>
}

export async function GET(request: NextRequest, { params }: RouteParams) {
  try {
    const { id } = await params
    const supabase = createSupabaseRouteClient(request)
    const orgId = await resolveOrgId(supabase, request)
    if (!orgId) {
      return NextResponse.json({ error: "Organization context required" }, { status: 403 })
    }

    const { data: goal, error: goalError } = await supabase
      .from("goals")
      .select("*")
      .eq("org_id", orgId)
      .eq("id", id)
      .single()
    if (goalError) {
      return NextResponse.json({ error: goalError.message }, { status: goalError.code === "PGRST116" ? 404 : 500 })
    }

    const { data: planRows } = await supabase
      .from("goal_plans")
      .select("*")
      .eq("org_id", orgId)
      .eq("goal_id", id)
      .order("created_at", { ascending: false })
      .limit(1)

    const latestPlan = planRows?.[0]
    const proposedSteps = Array.isArray(latestPlan?.proposed_steps) ? latestPlan.proposed_steps : []
    // No runtime links runs or step completion to goals, so progress is only known once the goal is completed.
    const goalCompleted = String(goal.status) === "completed"
    const completionPercentage = goalCompleted ? 100 : null

    // Wizard plans store { id, title }; objective plans store Play steps as { playKey, name }.
    const milestoneStatus = proposedSteps.map((step: unknown, index: number) => {
      const s = step as { id?: string; title?: string; playKey?: string; name?: string }
      return {
        id: s.id ?? s.playKey ?? `milestone-${index + 1}`,
        title: s.title ?? s.name ?? `Milestone ${index + 1}`,
        status: goalCompleted ? "completed" : "planned",
      }
    })

    return NextResponse.json({
      goal: snakeToCamel<Record<string, unknown>>(goal),
      completionPercentage,
      milestoneStatus,
      successMetricTracking:
        (snakeToCamel<Record<string, unknown>>(goal).successMetrics as Record<string, unknown>) ?? {},
    })
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unknown error" },
      { status: 500 }
    )
  }
}
