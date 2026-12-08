import { beforeEach, describe, expect, it, vi } from "vitest"

/** Goal detail milestones: both plan shapes get real step names, never placeholders. */

const rows = vi.hoisted(() => ({ goal: {} as Record<string, unknown>, plan: {} as Record<string, unknown> }))

function chain(result: unknown) {
  const q: Record<string, unknown> = {}
  for (const k of ["select", "eq", "order", "limit"]) q[k] = () => q
  q.single = async () => ({ data: result, error: null })
  q.then = (resolve: (v: unknown) => unknown) => resolve({ data: [result], error: null })
  return q
}

vi.mock("@/lib/supabase/server", () => ({
  createSupabaseRouteClient: () => ({ from: (table: string) => chain(table === "goals" ? rows.goal : rows.plan) }),
  resolveOrgId: async () => "org-1",
}))

const params = { params: Promise.resolve({ id: "goal-1" }) }

async function milestones() {
  const { GET } = await import("@/app/api/goals/[id]/progress/route")
  const res = await GET(new Request("https://gravitre.app/api/goals/goal-1/progress") as never, params)
  return ((await res.json()) as { milestoneStatus: Array<{ id: string; title: string; status: string }> }).milestoneStatus
}

describe("goal progress milestones", () => {
  beforeEach(() => {
    rows.goal = { id: "goal-1", org_id: "org-1", status: "active" }
  })

  it("names objective Play steps by name and playKey", async () => {
    rows.plan = { proposed_steps: [{ playKey: "stalled_deal_recovery", name: "Recover stalled deals", why: "Moves won revenue" }] }
    expect(await milestones()).toEqual([{ id: "stalled_deal_recovery", title: "Recover stalled deals", status: "planned" }])
  })

  it("keeps wizard steps and falls back only when a step has no name", async () => {
    rows.plan = { proposed_steps: [{ id: "s1", title: "Find MSP companies" }, {}] }
    expect(await milestones()).toEqual([
      { id: "s1", title: "Find MSP companies", status: "planned" },
      { id: "milestone-2", title: "Milestone 2", status: "planned" },
    ])
  })
})
