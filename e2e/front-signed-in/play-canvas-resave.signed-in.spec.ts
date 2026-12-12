import fs from "node:fs"
import { expect, test, type Page, type Request } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

/**
 * Signed-in canvas re-save of an installed Play (directive 7655573489). Core owns the save contract
 * (claim 7655553089: a Play-bound workflow's canvas save accepts exactly that Play's declared runtime inputs);
 * Platform Integration owns the disposable stack and the Play install. Front owns only these browser assertions:
 * an authorized customer opens the installed Play's canvas, saves it unchanged, and after a reload the declared
 * runtime inputs (`$name` bindings in each invoke_tool step's config.params / config.param_sources) are still
 * present and identical.
 *
 * Input: FRONT_CANVAS_SESSION points at a JSON file the stack runner writes after installing the Play
 * through the product path (synthetic identity only):
 *   { "email", "password", "orgId", "orgName", "workflowId", "playKey", "declaredInputs": ["name", ...] }
 * The app must run against FRONT_BACKEND_URL (loopback). Without both, the test is skipped.
 * Not covered here: Core's refusal cases (undeclared binding, other Play, unbound workflow), which are Core's tests.
 */

type Session = {
  email: string
  password: string
  orgId: string
  orgName: string
  workflowId: string
  playKey: string
  declaredInputs: string[]
}
type Bindings = Record<string, Record<string, string>>
type BuilderNode = { id: string; config?: Record<string, unknown> }
type BuilderGraph = { nodes: BuilderNode[]; edges: unknown[] }

const sessionPath = process.env.FRONT_CANVAS_SESSION ?? ""
const backend = process.env.FRONT_BACKEND_URL ?? process.env.MSP_BACKEND_URL ?? ""
const evidencePath = process.env.FRONT_SIGNED_IN_EVIDENCE ?? ""
const loopback = /^http:\/\/127\.0\.0\.1:\d+$/
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

test.skip(!sessionPath || !backend, "Needs Integration's disposable stack with an installed Play (FRONT_CANVAS_SESSION)")

let session: Session
test.beforeAll(() => {
  session = JSON.parse(fs.readFileSync(sessionPath, "utf-8")) as Session
  expect(backend).toMatch(loopback)
  expect(session.workflowId).toMatch(UUID)
  expect(session.orgId).toMatch(UUID)
  expect(session.email).toMatch(/@example\.test$/)
  expect(Array.isArray(session.declaredInputs) && session.declaredInputs.length > 0, "declared runtime inputs").toBeTruthy()
})

/** `$name` bindings per node, from config.params and config.param_sources (Core's binding locations). */
function dollarBindings(nodes: BuilderNode[]): Bindings {
  const out: Bindings = {}
  for (const node of nodes) {
    const config = node.config ?? {}
    for (const field of ["params", "param_sources"] as const) {
      const map = config[field]
      if (!map || typeof map !== "object") continue
      for (const [param, spec] of Object.entries(map as Record<string, unknown>)) {
        if (typeof spec === "string" && spec.startsWith("$") && spec.length > 1) {
          ;(out[node.id] ??= {})[`${field}.${param}`] = spec
        }
      }
    }
  }
  return out
}

const names = (b: Bindings) => new Set(Object.values(b).flatMap((m) => Object.values(m).map((s) => s.slice(1))))

async function readBuilder(page: Page): Promise<{ status: number; body: BuilderGraph | null }> {
  return page.evaluate(async ({ workflowId, orgId }) => {
    const apiFetch = window.__gravitreApiFetch
    if (!apiFetch) throw new Error("Authenticated E2E helper required")
    const response = await apiFetch(`/api/workflows/${workflowId}/builder`, { headers: { "x-org-id": orgId } })
    let body: unknown = null
    try { body = await response.json() } catch { body = null }
    return { status: response.status, body: body as BuilderGraph | null }
  }, { workflowId: session.workflowId, orgId: session.orgId })
}

test("an authorized customer re-saves an installed Play's canvas unchanged; declared runtime inputs survive reload", async ({ page }) => {
  const consoleErrors: string[] = []
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text().slice(0, 300)) })
  page.on("pageerror", (e) => consoleErrors.push(e.message.slice(0, 300)))
  const evidence: Record<string, unknown> = { api: {}, browser: {}, playKey: session.playKey, workflowId: session.workflowId }
  // Meson node reliability is Control tier (backend require_tier("control")). Recorded, never silenced.
  const reliability: number[] = []
  page.on("response", (r) => { if (new URL(r.url()).pathname.startsWith("/api/meson/node-reliability/")) reliability.push(r.status()) })
  let tier = "unknown"

  let before: Bindings = {}
  let beforeGraph: BuilderGraph | null = null

  await test.step("prepare: sign in through the real Auth service and select the workspace", async () => {
    await loginWithPassword(page, session.email, session.password)
    await setSelectedOrg(page, session.orgId, session.orgName)
    await page.waitForFunction(() => Boolean(window.__gravitreApiFetch))
    const prepared = await page.evaluate(async (orgId) => {
      const apiFetch = window.__gravitreApiFetch!
      const headers = { "x-org-id": orgId }
      const skipped = (await apiFetch("/api/onboarding/skip", { method: "POST", headers })).status
      const read = await apiFetch("/api/entitlements", { headers })
      const body = (await read.json().catch(() => null)) as { entitlements?: { tier?: string } } | null
      return { skipped, entitlements: read.status, tier: body?.entitlements?.tier ?? "unknown" }
    }, session.orgId)
    // The product's own skip, as in the Connect spec: a new workspace otherwise lands on onboarding.
    expect(prepared.skipped, "skip new-workspace setup").toBe(200)
    expect(prepared.entitlements, "entitlements read").toBe(200)
    tier = prepared.tier
    ;(evidence.api as Record<string, unknown>).tier = tier
  })

  await test.step("api: the installed Play's canvas carries its declared runtime inputs", async () => {
    const read = await readBuilder(page)
    expect(read.status, "builder read").toBe(200)
    beforeGraph = read.body
    before = dollarBindings(read.body?.nodes ?? [])
    const present = names(before)
    for (const input of session.declaredInputs) expect(present.has(input), `declared input $${input} bound before save`).toBeTruthy()
    ;(evidence.api as Record<string, unknown>).before = { status: read.status, bindings: before, nodes: read.body?.nodes.length, edges: read.body?.edges.length }
  })

  await test.step("browser: open the canvas and save it unchanged", async () => {
    await page.goto(`/workflows/${session.workflowId}/builder`)
    const save = page.getByRole("button", { name: /^Save$/ })
    await expect(save, "Save is enabled (no connector blocking issue)").toBeEnabled({ timeout: 60_000 })
    const putRequest = page.waitForRequest((r: Request) => r.method() === "PUT" && new URL(r.url()).pathname === `/api/workflows/${session.workflowId}/builder`)
    const putResponse = page.waitForResponse((r) => r.request().method() === "PUT" && new URL(r.url()).pathname === `/api/workflows/${session.workflowId}/builder`)
    await save.click()
    const sent = (await putRequest).postDataJSON() as BuilderGraph
    const answered = await putResponse
    const answerBody = await answered.json().catch(() => null)
    // The browser sent the bindings exactly as read: Front did not rewrite or drop a declared input.
    expect(dollarBindings(sent.nodes), "bindings in the save payload").toEqual(before)
    expect(sent.nodes.map((n) => n.id).sort()).toEqual((beforeGraph?.nodes ?? []).map((n) => n.id).sort())
    expect(answered.status(), `save status (${JSON.stringify(answerBody)?.slice(0, 300)})`).toBe(200)
    await expect(page.getByText("Workflow saved").first()).toBeVisible()
    await expect(page.getByText("Save failed")).toHaveCount(0)
    ;(evidence.browser as Record<string, unknown>).save = { status: answered.status(), sentBindings: dollarBindings(sent.nodes), toast: "Workflow saved" }
  })

  await test.step("after reload: the same declared runtime inputs read back, canvas still opens", async () => {
    await page.reload()
    await expect(page.getByRole("button", { name: /^Save$/ })).toBeVisible({ timeout: 60_000 })
    const read = await readBuilder(page)
    expect(read.status, "builder read after reload").toBe(200)
    const after = dollarBindings(read.body?.nodes ?? [])
    expect(after, "bindings after reload").toEqual(before)
    expect((read.body?.nodes ?? []).length).toBe((beforeGraph?.nodes ?? []).length)
    ;(evidence.api as Record<string, unknown>).after = { status: read.status, bindings: after, nodes: read.body?.nodes.length, edges: read.body?.edges.length }
  })

  const eligible = tier === "control" || tier === "command"
  ;(evidence.browser as Record<string, unknown>).nodeReliability = { tier, eligible, statuses: reliability }
  if (evidencePath) fs.writeFileSync(evidencePath, JSON.stringify(evidence, null, 2))
  // Below Control the builder must not ask for the panel; an eligible plan must get it. A 403 either way stays a failure.
  if (eligible) expect(reliability.length > 0 && reliability.every((s) => s === 200), `node reliability on ${tier}: ${reliability}`).toBe(true)
  else expect(reliability, `node reliability requested on ${tier}`).toEqual([])
  expect(consoleErrors, "console errors on the canvas").toEqual([])
  if (evidencePath) fs.writeFileSync(evidencePath, JSON.stringify(evidence, null, 2))
})
