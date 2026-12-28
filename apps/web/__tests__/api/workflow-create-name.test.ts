import { NextRequest } from "next/server"
import { beforeEach, describe, expect, it, vi } from "vitest"

const names: Record<string, string[]> = { workflow_defs: [], workflows: [] }
const inserted: Array<Record<string, unknown>> = []

vi.mock("@/lib/backend-proxy", async (original) => ({ ...(await original<object>()), syncWorkflowSchemaFromContract: vi.fn() }))
vi.mock("@/lib/supabase/server", () => routeClient())

function routeClient() {
  return {
    createSupabaseRouteClient: () => ({
      auth: { getUser: async () => ({ data: { user: { id: "u1" } } }) },
      from: (table: string) => ({
        select: () => ({ eq: async () => ({ data: names[table].map((name) => ({ name })) }) }),
        insert: (row: Record<string, unknown>) => {
          inserted.push(row)
          return { select: () => ({ single: async () => ({ data: { id: "w1", ...row }, error: null }) }) }
        },
      }),
    }),
    resolveOrgId: async () => "org-1",
  }
}

async function create(name?: string) {
  const { POST } = await import("@/app/api/workflows/route")
  const response = await POST(new NextRequest("http://localhost/api/workflows", { method: "POST", body: JSON.stringify({ name }) }))
  expect(response.status).toBe(201)
  return inserted.at(-1)?.name
}

describe("creating a workflow whose name is taken", () => {
  beforeEach(() => {
    names.workflow_defs = []
    names.workflows = []
  })
  it("keeps a free name", async () => expect(await create("Ticket updates")).toBe("Ticket updates"))
  it("numbers a name either table already holds, so the workflow can still be edited", async () => {
    names.workflow_defs = ["Ticket updates"]
    names.workflows = ["Ticket updates 2"]
    expect(await create("Ticket updates")).toBe("Ticket updates 3")
  })
  it("gives a second unnamed workflow its own name", async () => {
    names.workflows = ["New workflow"]
    expect(await create()).toBe("New workflow 2")
  })
})
