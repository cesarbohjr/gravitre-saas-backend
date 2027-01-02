import { expect, test, type Page, type WebSocketRoute } from "@playwright/test"
import { calls, installOverrides, persona, scopes, selectedOrgId, selectWorkspaceInThisTab, setReplies, CLIENT_ORG, MSP_ORG, type Overrides } from "./fixtures"

/**
 * Workspace-switch qualification against Core's scoped contract (Core 7669398795, founder directives
 * 7669448534 / 7669560092), ISOLATED LOCAL FIXTURES on the current build. No Core, no hosted sign-in.
 * Approve is scoped by the x-org-id and x-environment sent WITH the request (Core loads the item
 * filtered by both). So after a switch the Front must never send an Approve for an item that was
 * shown in the previous workspace, and must not leave that item's controls on screen.
 * Organization and environment are checked separately.
 */
// Voice runs against the e2e harness with the Pipecat socket routed in the browser (no voice server).
test.use({
  bypassCSP: true,
  permissions: ["microphone"],
  launchOptions: {
    executablePath: process.env.PW_CHROMIUM_EXECUTABLE || undefined,
    args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
  },
})

const ID = "apr_01hq9d4k2m"
const APPROVE = `POST /api/approvals/${ID}/approve`
const HEADING = "Create HubSpot contact for Priya Raman"

async function open(page: Page, overrides: Overrides) {
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  await installOverrides(page, overrides)
  await page.goto(`/e2e/shots/approvals?id=${ID}`)
  await expect.poll(() => selectedOrgId(page), { message: "the page did not settle in Harbor MSP" }).toBe(MSP_ORG)
  await expect(page.getByRole("heading", { level: 2, name: HEADING })).toBeVisible()
}
const approveButtons = (page: Page) => page.locator('[data-review-cta="approve"]:visible')
const selectEnvironmentInThisTab = (page: Page, env: "production" | "staging") =>
  page.evaluate((e) => {
    localStorage.setItem("gravitre:selectedEnvironment", e)
    window.dispatchEvent(new CustomEvent("gravitre:environment-changed", { detail: e }))
  }, env)

/** The workspace switched to has no such item: Core answers its own list, which is empty. */
const newWorkspaceHasNoItems = (page: Page) => setReplies(page, { "/api/approvals": { body: { approvals: [] } } })

/** After a switch: the previous workspace's item leaves the screen, and pressing Approve or "a" sends nothing. */
async function expectNoStaleApprove(page: Page, org: string) {
  await expect(page.getByRole("heading", { level: 2, name: HEADING }), "the previous workspace's item is still shown").toHaveCount(0)
  for (const b of await approveButtons(page).all()) {
    if (await b.isEnabled()) await b.click({ timeout: 2000 }).catch(() => undefined)
  }
  await page.keyboard.press("a")
  await page.waitForTimeout(500)
  expect(await calls(page, APPROVE), "an Approve was sent for an item shown in the previous workspace").toBe(0)
  // The switch really happened and was kept (the app reverts an organization the user isn't in).
  expect(await selectedOrgId(page), "the switch did not stick").toBe(org)
}

test.describe("Workspace switch qualification: approvals", () => {
  test("control: in the selected workspace, Approve carries that organization and environment", async ({ page }) => {
    await open(page, { ...persona.ownerInTwo, [APPROVE]: { body: { success: true, status: "approved" } } })
    await approveButtons(page).last().click()
    await expect.poll(() => calls(page, APPROVE)).toBe(1)
    const sent = await scopes(page, APPROVE)
    expect(sent[0]?.org).toBe(MSP_ORG)
    expect(sent[0]?.env).toBeTruthy()
  })

  test("organization switch in this tab: no Approve is sent for the previous workspace's item", async ({ page }) => {
    await open(page, { ...persona.ownerInTwo, [APPROVE]: { body: { success: true, status: "approved" } } })
    await newWorkspaceHasNoItems(page)
    await selectWorkspaceInThisTab(page, { id: CLIENT_ORG, name: "Acme Dental" })
    await expectNoStaleApprove(page, CLIENT_ORG)
  })

  test("environment switch in this tab: no Approve is sent for the previous environment's item", async ({ page }) => {
    await open(page, { ...persona.ownerInTwo, [APPROVE]: { body: { success: true, status: "approved" } } })
    await newWorkspaceHasNoItems(page)
    await selectEnvironmentInThisTab(page, "staging")
    await expectNoStaleApprove(page, MSP_ORG)
    expect(await page.evaluate(() => localStorage.getItem("gravitre:selectedEnvironment")), "the environment switch did not stick").toBe("staging")
  })

  test("organization switch in another tab: no Approve is sent here for the previous workspace's item", async ({ page, context }) => {
    await open(page, { ...persona.ownerInTwo, [APPROVE]: { body: { success: true, status: "approved" } } })
    await newWorkspaceHasNoItems(page)
    const other = await context.newPage()
    // A plain same-origin document: a fixture page here would first write its own harness org, a second switch.
    await other.goto("/robots.txt")
    await other.evaluate((org) => localStorage.setItem("gravitre:selectedOrg", JSON.stringify(org)), { id: CLIENT_ORG, name: "Acme Dental" })
    await other.close()
    await expectNoStaleApprove(page, CLIENT_ORG)
  })
})

const HARNESS_ORG = "00000000-0000-4000-8000-0000000000a1"

async function startVoiceSettled(page: Page) {
  const sockets: Array<{ route: WebSocketRoute; url: string; closed: boolean }> = []
  await page.routeWebSocket(/\/api\/voice\/pipecat\/ws/, (route) => {
    const entry = { route, url: route.url(), closed: false }
    route.onClose(() => { entry.closed = true })
    sockets.push(entry)
  })
  await page.goto("/e2e/voice-duplex?transport=pipecat&ws=" + encodeURIComponent("http://127.0.0.1:8799"))
  const harness = page.getByTestId("voice-duplex-harness")
  await expect(harness).toHaveAttribute("data-ready", "true")
  // The harness writes its org to storage without the scope event; announce it so the app settles there.
  await page.evaluate(() => window.dispatchEvent(new Event("gravitre:workspace-scope-changed")))
  await page.waitForTimeout(500)
  await expect(harness).toHaveAttribute("data-ready", "true")
  await page.getByTestId("voice-duplex-start").click()
  await expect.poll(() => sockets.length).toBe(1)
  sockets[0].route.send(JSON.stringify({ type: "session.ready" }))
  await expect(harness).toHaveAttribute("data-active", "true")
  return { harness, sockets }
}

test.describe("Workspace switch qualification: Voice", () => {
  test.skip(({ browserName }) => browserName !== "chromium", "fake microphone flags are Chromium-only")

  test("the socket names the organization and the environment it opened for", async ({ page }) => {
    const { sockets } = await startVoiceSettled(page)
    const params = new URL(sockets[0].url).searchParams
    expect(params.get("org_id")).toBe(HARNESS_ORG)
    // A browser socket can't send the environment as a header, so Voice carries the chosen one in the address.
    expect(params.getAll("environment")).toEqual(["production"])
  })

  // Earlier this was recorded as a failure. That run never let the app settle on the harness org (the
  // harness writes storage without the scope event), so the "switch" was a first selection, which the
  // workspace boundary rightly ignores. Settled first, a real switch remounts everything below
  // WorkspaceBoundary, including the assistant, and the voice hook's unmount closes the socket.
  for (const kind of ["organization", "environment"] as const) {
    test(`an ${kind} switch closes the old Voice session and opens no new one`, async ({ page }) => {
      const { harness, sockets } = await startVoiceSettled(page)
      if (kind === "organization") await selectWorkspaceInThisTab(page, { id: CLIENT_ORG, name: "Acme Dental" })
      else await page.evaluate(() => {
        localStorage.setItem("gravitre:selectedEnvironment", "staging")
        window.dispatchEvent(new CustomEvent("gravitre:environment-changed", { detail: "staging" }))
      })
      await expect.poll(() => sockets[0].closed, { timeout: 5000, message: "the previous workspace's voice socket is still open" }).toBe(true)
      await expect(harness).toHaveAttribute("data-active", "false")
      await page.waitForTimeout(1500)
      expect(sockets.length, "a voice socket was reopened without the user starting Talk").toBe(1)
    })
  }

  test("control: with no switch, the Voice session stays open", async ({ page }) => {
    const { harness, sockets } = await startVoiceSettled(page)
    await page.waitForTimeout(3000)
    expect(sockets[0].closed).toBe(false)
    await expect(harness).toHaveAttribute("data-active", "true")
  })
})
