import fs from "node:fs"
import { randomUUID } from "node:crypto"
import { expect, test, type APIRequestContext, type Page } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

// GVT-MSP-02: a synthetic MSP owner signs in through the real disposable Auth
// service and creates a client workspace from branded Settings › Clients. The
// create response is captured from the browser; the database readback runs
// afterwards in a separate process (scripts/ci/msp_browser_readback.py).

type Local = { API_URL: string; ANON_KEY: string }
type Identity = { userId: string; email: string; password: string; token: string }

const local = JSON.parse(fs.readFileSync(process.env.MSP_LOCAL_CONFIG ?? "", "utf-8")) as Local
const backend = process.env.MSP_BACKEND_URL ?? ""
const evidencePath = process.env.MSP_BROWSER_EVIDENCE ?? ""

test.beforeAll(() => {
  expect(local.API_URL).toBe("http://127.0.0.1:54321")
  expect(backend).toBe("http://127.0.0.1:8000")
  expect(evidencePath).not.toBe("")
})

async function identity(request: APIRequestContext, label: string): Promise<Identity> {
  const email = `${label}-${randomUUID()}@example.test`
  const password = randomUUID()
  const headers = { apikey: local.ANON_KEY }
  const signup = await request.post(`${local.API_URL}/auth/v1/signup`, { headers, data: { email, password } })
  expect(signup.ok(), `${label} signup`).toBeTruthy()
  const issued = await request.post(`${local.API_URL}/auth/v1/token?grant_type=password`, { headers, data: { email, password } })
  expect(issued.ok(), `${label} token`).toBeTruthy()
  const body = await issued.json()
  return { userId: body.user.id, email, password, token: body.access_token }
}

async function workspace(request: APIRequestContext, who: Identity, name: string): Promise<string> {
  const response = await request.post(`${backend}/api/organizations`, {
    headers: { Authorization: `Bearer ${who.token}` },
    data: { name },
  })
  expect(response.ok(), `create ${name}`).toBeTruthy()
  return (await response.json()).id as string
}

/** Calls the app's own /api proxy with the signed-in browser session. */
async function appApi(page: Page, path: string, orgId: string) {
  return page.evaluate(async ({ path, orgId }) => {
    const apiFetch = window.__gravitreApiFetch
    if (!apiFetch) throw new Error("Authenticated E2E helper required")
    const response = await apiFetch(path, { headers: { "x-org-id": orgId } })
    let body: unknown = null
    try { body = await response.json() } catch { body = null }
    return { status: response.status, body }
  }, { path, orgId })
}

test("MSP owner creates a client from Settings › Clients", async ({ browser, request }) => {
  const owner = await identity(request, "msp-owner")
  const rival = await identity(request, "msp-rival")
  const mspName = `Synthetic MSP ${randomUUID().slice(0, 8)}`
  const mspOrg = await workspace(request, owner, mspName)
  const rivalOrg = await workspace(request, rival, `Synthetic rival ${randomUUID().slice(0, 8)}`)
  const clientName = `Synthetic client ${randomUUID().slice(0, 8)}`

  const context = await browser.newContext()
  const page = await context.newPage()
  const consoleErrors: string[] = []
  page.on("console", (message) => { if (message.type() === "error") consoleErrors.push(message.text().slice(0, 300)) })
  page.on("pageerror", (error) => consoleErrors.push(error.message.slice(0, 300)))

  await test.step("sign in through the real Auth service", async () => {
    await loginWithPassword(page, owner.email, owner.password)
    await setSelectedOrg(page, mspOrg, mspName)
    // An established MSP has finished its own workspace setup; skip the new-workspace wizard.
    await page.waitForFunction(() => Boolean(window.__gravitreApiFetch))
    const skipped = await page.evaluate(async (orgId) => {
      const response = await window.__gravitreApiFetch!("/api/onboarding/skip", { method: "POST", headers: { "x-org-id": orgId } })
      return response.status
    }, mspOrg)
    expect(skipped, "skip MSP workspace setup").toBe(200)
  })

  await test.step("open Settings › Clients and join the partner program", async () => {
    await page.goto("/settings/clients")
    const join = page.getByRole("button", { name: "Join the partner program" })
    await expect(join).toBeVisible({ timeout: 180_000 })
    const enrolled = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/msp/program/enroll" && r.request().method() === "POST")
    await join.click()
    expect((await enrolled).status()).toBe(200)
    await expect(page.getByRole("button", { name: "Add client" })).toBeVisible()
  })

  let created: { status: number; body: any; idempotencyKey: string | null } | undefined
  await test.step("create a client workspace", async () => {
    await page.getByRole("button", { name: "Add client" }).click()
    const dialog = page.getByRole("dialog", { name: "Add a client" })
    await dialog.getByPlaceholder("Northwind Dental").fill(clientName)
    const createRequests: string[] = []
    page.on("request", (r) => { if (new URL(r.url()).pathname === "/api/msp/program/clients" && r.method() === "POST") createRequests.push(r.url()) })
    const response = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/msp/program/clients" && r.request().method() === "POST")
    await dialog.getByRole("button", { name: "Create workspace" }).click()
    const answer = await response
    created = { status: answer.status(), body: await answer.json(), idempotencyKey: answer.request().headers()["idempotency-key"] ?? null }
    expect(created.status).toBe(201)
    expect(created.body.client.name).toBe(clientName)
    await expect(dialog).toBeHidden()
    // Front auto-retry stays off: exactly one create request left the browser.
    await page.waitForTimeout(2_000)
    expect(createRequests).toHaveLength(1)
  })

  await test.step("the client is listed after reload", async () => {
    await page.reload()
    const selected = await page.evaluate(() => JSON.parse(window.localStorage.getItem("gravitre:selectedOrg") ?? "null"))
    expect(selected?.id, "selected workspace after reload").toBe(mspOrg)
    await expect(page).toHaveURL(/\/settings\/clients/)
    const table = page.getByRole("table", { name: "Clients" })
    await expect(table.getByText(clientName)).toBeVisible({ timeout: 180_000 })
  })

  let rivalView: Record<string, unknown> = {}
  // A new user also gets a personal workspace, so the app may recover to either of the
  // rival's own workspaces; the readback checks that membership independently.
  await test.step("an unrelated tenant is refused", async () => {
    const clientOrg = created!.body.client.client_org_id as string
    // Raw requests through the app's /api proxy with the rival's real Auth token:
    // no client-side workspace recovery can hide the server's answer.
    const raw = async (path: string, orgId: string) => (await request.get(`${path}?org_id=${orgId}`, {
      headers: { Authorization: `Bearer ${rival.token}`, "x-org-id": orgId },
    })).status()
    const asMsp = await raw("/api/msp/program/clients", mspOrg)
    const asClient = await raw("/api/msp/program", clientOrg)
    const asClientMembers = await raw("/api/org/members", clientOrg)
    const clientRecord = (await request.get(`/api/organizations/${clientOrg}`, {
      headers: { Authorization: `Bearer ${rival.token}`, "x-org-id": rivalOrg },
    })).status()

    // In the browser, the app recovers to the rival's own workspace; it must never show the client.
    const other = await browser.newContext()
    const rivalPage = await other.newPage()
    await loginWithPassword(rivalPage, rival.email, rival.password)
    await setSelectedOrg(rivalPage, clientOrg)
    const recovered = await appApi(rivalPage, "/api/msp/program", clientOrg)
    const recoveredOrg = (recovered.body as { org?: { id?: string } } | null)?.org?.id ?? null
    rivalView = {
      raw_msp_clients_as_msp_org: asMsp,
      raw_program_as_client_org: asClient,
      raw_members_as_client_org: asClientMembers,
      raw_client_organization_record: clientRecord,
      browser_recovered_status: recovered.status,
      browser_recovered_org_id: recoveredOrg,
    }
    expect(asMsp).toBe(403)
    expect(asClient).toBe(403)
    expect(asClientMembers).toBe(403)
    expect([403, 404]).toContain(clientRecord)
    expect(recoveredOrg).toBeTruthy()
    expect([clientOrg, mspOrg]).not.toContain(recoveredOrg)
    expect(JSON.stringify(recovered.body)).not.toContain(clientOrg)
    await other.close()
  })

  fs.writeFileSync(evidencePath, JSON.stringify({
    owner_user_id: owner.userId,
    rival_user_id: rival.userId,
    msp_org_id: mspOrg,
    rival_org_id: rivalOrg,
    client_name: clientName,
    create: { status: created!.status, idempotency_key_sent: created!.idempotencyKey !== null, body: created!.body },
    rival: rivalView,
    console_errors: consoleErrors,
  }, null, 2), { mode: 0o600 })
  await context.close()
})
