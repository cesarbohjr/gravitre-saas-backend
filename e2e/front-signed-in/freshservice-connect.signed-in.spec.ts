import fs from "node:fs"
import { randomUUID } from "node:crypto"
import { expect, test, type APIRequestContext, type Page } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

/**
 * Signed-in Web Connect for Freshservice (directive 7653154301 item 1). Front owns these browser assertions;
 * Platform Integration owns the disposable stack and fixture wiring. Everything is loopback:
 *   - real disposable Auth (gotrue) and the backend from this exact commit,
 *   - Core's Nango stand-in (backend/tests/e2e/nango_freshservice_fixture_server.py) behind NANGO_API_BASE_URL,
 *     with --webhook-url pointing at the backend, so the signed `auth` webhook is real.
 * Only Nango's hosted window (https://connect.nango.dev) is replaced in the browser: on Core's session token it
 * asks the test driver to call the stand-in's operator route `/_fixture/authorize` (what a person finishing
 * Nango Connect does), then reports "connect". Connection is proven only by Core's status read.
 *
 * Browser network (directive 7656672683): the stub is routed at the browser-context level, so every request to
 * connect.nango.dev from any page or frame is answered locally (the window's document gets the stub, anything else
 * an empty 204), and each one is recorded. Any other browser request that is not loopback is refused, recorded by
 * origin and path, and fails the run by name; the console-error and credential assertions are unchanged.
 * The workspace is new, so the hub starts empty ("Add your first connector") and is populated after the connection
 * ("Add connector"); one accessible role locator opens Add from either state, and both states are asserted.
 *
 * Three result layers, kept separate in the evidence file: `api` (Core/stand-in readback), `browser` (rendered
 * UI). Native is not exercised here. Synthetic identities and data only; no credential is typed or seen.
 */

type Local = { API_URL: string; ANON_KEY: string }
type Identity = { userId: string; email: string; password: string; token: string }
type Captured = { path: string; status: number; body: string }

const configPath = process.env.FRONT_SIGNED_IN_CONFIG ?? process.env.MSP_LOCAL_CONFIG ?? ""
const backend = process.env.FRONT_BACKEND_URL ?? process.env.MSP_BACKEND_URL ?? ""
const nango = process.env.FRONT_NANGO_FIXTURE_URL ?? ""
const evidencePath = process.env.FRONT_SIGNED_IN_EVIDENCE ?? ""
// The stand-in's synthetic credential value (its --credential-sentinel). It must never reach the browser.
const sentinel = process.env.FRONT_NANGO_CREDENTIAL_SENTINEL ?? "fixture-api-key-not-a-secret"
const SUBDOMAIN = "acme"
const loopback = /^http:\/\/127\.0\.0\.1:\d+$/

test.skip(!configPath || !backend || !nango, "Needs Integration's disposable stack and Core's Nango stand-in")

let local: Local
test.beforeAll(() => {
  local = JSON.parse(fs.readFileSync(configPath, "utf-8")) as Local
  expect(local.API_URL).toMatch(loopback)
  expect(backend).toMatch(loopback)
  expect(nango).toMatch(loopback)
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

/** The app's own /api proxy with the signed-in browser session. */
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

/** Nango's hosted window, replaced: on Core's token, the driver finishes Connect at the stand-in. */
const hostedWindow = `<!doctype html><title>Connect</title><script>
  parent.postMessage({ type: "ready" }, "*");
  addEventListener("message", async (e) => {
    if (!e.data || e.data.type !== "session_token") return;
    const result = await window.frontFinishConnect(e.data.sessionToken);
    if (result.ok) parent.postMessage({ type: "connect", payload: { providerConfigKey: "freshservice", connectionId: result.connectionId } }, "*");
    else parent.postMessage({ type: "error", payload: { errorType: "fixture_authorize_failed" } }, "*");
  });
</script>`

const dialog = (page: Page) => page.getByRole("dialog").filter({ hasText: "Nango’s secure window" })
/** The hub's Add button: "Add your first connector" on an empty hub, "Add connector" once one exists. */
const addConnector = (page: Page) => page.getByRole("button", { name: /^Add (your first )?connector$/ })
const emptyHubAdd = (page: Page) => page.getByRole("button", { name: "Add your first connector", exact: true })
const populatedHubAdd = (page: Page) => page.getByRole("button", { name: "Add connector", exact: true })

const HOSTED_ORIGIN = "https://connect.nango.dev"
const isHosted = (url: URL) => url.origin === HOSTED_ORIGIN
const isLocal = (url: URL) =>
  url.protocol === "data:" || url.protocol === "blob:" || url.protocol === "about:" ||
  ((url.protocol === "http:" || url.protocol === "ws:") && (url.hostname === "localhost" || url.hostname === "127.0.0.1"))
/** Origin and path only: no query (it can carry tokens) and no fragment. */
const where = (raw: string) => { try { const u = new URL(raw); return `${u.origin}${u.pathname}` } catch { return raw.slice(0, 80) } }

test("Freshservice connects through the hosted window and Core's status, then reads back after return", async ({ browser, request }) => {
  const owner = await identity(request, "fs-owner")
  const rival = await identity(request, "fs-rival")
  const orgName = `Synthetic MSP client ${randomUUID().slice(0, 8)}`
  const orgId = await workspace(request, owner, orgName)
  const rivalOrg = await workspace(request, rival, `Synthetic rival ${randomUUID().slice(0, 8)}`)

  const context = await browser.newContext()
  const page = await context.newPage()
  const consoleErrors: string[] = []
  const captured: Captured[] = []
  const authorizeCalls: { token: string; status: number; delivered: unknown }[] = []
  const hostedUrls: string[] = []
  const hostedOther: string[] = []
  const unexpectedNetwork: string[] = []
  const failedRequests: string[] = []
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text().slice(0, 300)) })
  page.on("pageerror", (e) => consoleErrors.push(e.message.slice(0, 300)))
  context.on("requestfailed", (r) => failedRequests.push(`${r.resourceType()} ${where(r.url())} ${r.failure()?.errorText ?? ""}`.trim()))
  page.on("response", async (response) => {
    const url = new URL(response.url())
    if (!url.pathname.startsWith("/api/")) return
    const body = await response.text().catch(() => "")
    captured.push({ path: url.pathname, status: response.status(), body })
  })

  await context.exposeFunction("frontFinishConnect", async (token: string) => {
    const response = await request.post(`${nango}/_fixture/authorize`, { data: { token, subdomain: SUBDOMAIN } })
    const body = (response.ok() ? await response.json().catch(() => ({})) : {}) as { connection_id?: string; delivered?: unknown }
    // `delivered` is the backend's HTTP status for the signed webhook the stand-in sent.
    authorizeCalls.push({ token: token ? "present" : "missing", status: response.status(), delivered: body.delivered ?? null })
    return { ok: response.ok(), connectionId: String(body.connection_id ?? "") }
  })
  // Context-level, so popups and every frame are covered. Disjoint predicates; the refusal is the fallback.
  await context.route((url) => !isLocal(url) && !isHosted(url), (route) => {
    unexpectedNetwork.push(`${route.request().resourceType()} ${where(route.request().url())}`)
    return route.abort("blockedbyclient")
  })
  await context.route((url) => isHosted(url), (route) => {
    const r = route.request()
    if (r.resourceType() === "document") {
      hostedUrls.push(r.url())
      return route.fulfill({ status: 200, contentType: "text/html", body: hostedWindow })
    }
    hostedOther.push(`${r.resourceType()} ${where(r.url())}`)
    return route.fulfill({ status: 204, body: "" })
  })

  const evidence: Record<string, unknown> = { api: {}, browser: {}, native: "not exercised (browser lane)" }
  let session: { connectorId: string; attemptId: string } | null = null

  await test.step("prepare: sign in through the real Auth service, select the workspace", async () => {
    await loginWithPassword(page, owner.email, owner.password)
    await setSelectedOrg(page, orgId, orgName)
    await page.waitForFunction(() => Boolean(window.__gravitreApiFetch))
    const skipped = await page.evaluate(async (id) => (await window.__gravitreApiFetch!("/api/onboarding/skip", { method: "POST", headers: { "x-org-id": id } })).status, orgId)
    expect(skipped, "skip new-workspace setup").toBe(200)
  })

  await test.step("browser: account validated, key entered only in the hosted window", async () => {
    await page.goto("/connectors")
    await expect(addConnector(page).first(), "the hub offers Add").toBeVisible()
    await expect(emptyHubAdd(page), "a new workspace shows the empty hub").toBeVisible()
    await expect(populatedHubAdd(page)).toHaveCount(0)
    ;(evidence.browser as Record<string, unknown>).hubBefore = "empty (Add your first connector)"
    await addConnector(page).first().click()
    await page.getByLabel("Search systems").fill("Freshservice")
    await page.getByRole("button", { name: /^Freshservice/ }).first().click()
    await page.getByRole("button", { name: "Continue to Freshservice" }).click()
    await expect(dialog(page).getByText(/Gravitre never sees or stores the key/)).toBeVisible()
    await expect(dialog(page).locator('input[type="password"]')).toHaveCount(0)

    const sessionResponse = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/connectors/managed-auth/freshservice/session")
    await dialog(page).getByLabel("Freshservice subdomain").fill(SUBDOMAIN)
    await dialog(page).getByRole("button", { name: "Continue" }).click()
    const prepared = await sessionResponse
    expect(prepared.status(), "Core prepared a session").toBe(200)
    const body = await prepared.json()
    expect(body.integrationId).toBe("freshservice")
    expect(body.connectionConfig).toEqual({ subdomain: SUBDOMAIN })
    session = { connectorId: body.connectorId, attemptId: body.attemptId }

    await dialog(page).getByRole("button", { name: "Enter API key securely" }).click()
    await expect(page.getByText("Freshservice connected").first()).toBeVisible()
    expect(hostedUrls).toHaveLength(1)
    expect(new URL(hostedUrls[0]).origin).toBe("https://connect.nango.dev")
    expect(hostedUrls[0]).not.toContain(String(body.sessionToken))
    expect(authorizeCalls).toEqual([{ token: "present", status: 200, delivered: 200 }])
    ;(evidence.browser as Record<string, unknown>).connect = "hosted window opened once; verified copy shown"
  })

  await test.step("api: Core confirms this attempt; the stand-in holds one tagged connection", async () => {
    const status = await appApi(page, `/api/connectors/managed-auth/${session!.connectorId}/status`, orgId)
    expect(status.status).toBe(200)
    expect(status.body).toMatchObject({ connected: true, confirmedAttemptId: session!.attemptId })
    const provider = await (await request.get(`${nango}/_fixture/state`)).json()
    expect(provider.connections).toHaveLength(1)
    expect(provider.connections[0].connection_config.subdomain).toBe(SUBDOMAIN)
    expect(provider.writes).toEqual([])
    ;(evidence.api as Record<string, unknown>).status = { connected: true, attemptMatches: true }
    ;(evidence.api as Record<string, unknown>).provider = { connections: 1, writes: 0 }
  })

  await test.step("browser: return to the page later and read the connection back", async () => {
    await page.goto("/home")
    await page.goto("/connectors")
    await expect(page.getByText("Freshservice").first()).toBeVisible()
    await expect(page.getByText("Connected").first()).toBeVisible()
    await expect(populatedHubAdd(page), "a workspace with a connector shows the populated hub").toBeVisible()
    await expect(emptyHubAdd(page)).toHaveCount(0)
    await expect(addConnector(page).first(), "the same locator finds Add on the populated hub").toBeVisible()
    ;(evidence.browser as Record<string, unknown>).hubAfter = "populated (Add connector)"
    ;(evidence.browser as Record<string, unknown>).readback = "Freshservice shown connected after navigation away and back"
  })

  await test.step("api: another workspace cannot read this connector", async () => {
    const other = await request.get(`${backend}/api/connectors/managed-auth/${session!.connectorId}/status`, {
      headers: { Authorization: `Bearer ${rival.token}`, "x-org-id": rivalOrg },
    })
    expect([403, 404]).toContain(other.status())
    ;(evidence.api as Record<string, unknown>).crossWorkspaceStatus = other.status()
  })

  await test.step("browser: the provider credential never reached the browser", async () => {
    const leaks = captured.filter((c) => c.body.includes(sentinel)).map((c) => c.path)
    expect(leaks).toEqual([])
    ;(evidence.browser as Record<string, unknown>).network = {
      hostedDocuments: hostedUrls.length, hostedOther, unexpected: unexpectedNetwork, failed: failedRequests,
    }
    // Written before the assertions, so a failing run still names what was requested.
    fs.writeFileSync(evidencePath, JSON.stringify({ ...evidence, connectorId: session!.connectorId }, null, 2))
    expect(unexpectedNetwork, "browser requests outside loopback and the hosted-window stub").toEqual([])
    expect(consoleErrors).toEqual([])
    ;(evidence.browser as Record<string, unknown>).credentialInResponses = 0
    ;(evidence.browser as Record<string, unknown>).apiResponsesInspected = captured.length
  })

  fs.writeFileSync(evidencePath, JSON.stringify({ ...evidence, connectorId: session!.connectorId }, null, 2))
  await context.close()
})
