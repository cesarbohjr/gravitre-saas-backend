import { beforeEach, describe, expect, it, vi } from "vitest"
import { NextRequest } from "next/server"

/**
 * The Team page listed members with the caller's own database access, where the
 * only read rule is "your own membership". An owner saw just themselves, so there
 * was nobody to edit or remove. Core lists the members instead.
 */
const ORG = "11111111-1111-4111-8111-111111111111"
const readTable = vi.fn()
const callFastApiAsCaller = vi.fn()

vi.mock("@/lib/supabase/server", () => ({
  createSupabaseRouteClient: () => ({ from: readTable }),
  resolveOrgId: async () => ORG,
}))
vi.mock("@/lib/supabase/demo-bootstrap", () => ({ ensureDemoDataForOrg: async () => undefined }))
vi.mock("@/lib/backend-proxy", () => ({
  proxyToFastApi: vi.fn(),
  callFastApiAsCaller: (...args: unknown[]) => callFastApiAsCaller(...args),
}))

async function list() {
  const { GET } = await import("@/app/api/settings/team/route")
  const res = await GET(new NextRequest("https://gravitre.app/api/settings/team", { headers: { authorization: "Bearer jwt" } }))
  return { status: res.status, body: await res.json() }
}

describe("GET /api/settings/team", () => {
  beforeEach(() => {
    readTable.mockReset()
    callFastApiAsCaller.mockReset()
  })

  it("lists everyone Core returns for this workspace, keyed for editing and removal", async () => {
    callFastApiAsCaller.mockResolvedValue({
      ok: true,
      status: 200,
      payload: {
        members: [
          { id: "u1", user_id: "a1", email: "owner@example.test", full_name: "Owner", role: "owner" },
          { id: "u2", user_id: "a2", email: "approver@example.test", full_name: "Approver", role: "admin" },
        ],
      },
    })
    const { status, body } = await list()
    expect(status).toBe(200)
    expect(callFastApiAsCaller.mock.calls[0].slice(1)).toEqual([`/api/organizations/${ORG}/members`, "GET", null, ORG])
    expect(body.team.map((m: Record<string, unknown>) => [m.id, m.userId, m.orgId, m.email, m.role])).toEqual([
      ["u1", "a1", ORG, "owner@example.test", "owner"],
      ["u2", "a2", ORG, "approver@example.test", "admin"],
    ])
    expect(readTable).not.toHaveBeenCalled()
  })

  it.each([
    ["a refusal", { ok: false, status: 403, payload: { detail: "Not a member of this organization" } }, 403],
    ["an unreadable answer", { ok: true, status: 200, payload: null }, 502],
  ])("reports %s instead of an empty or partial team", async (_name, answer, expected) => {
    callFastApiAsCaller.mockResolvedValue(answer)
    const { status, body } = await list()
    expect(status).toBe(expected)
    expect(body.team).toBeUndefined()
  })
})
