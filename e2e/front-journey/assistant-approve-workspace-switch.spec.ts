import { expect, test, type Page } from "@playwright/test"
import { installOverrides, persona, selectedOrgId, selectWorkspaceInThisTab, CLIENT_ORG, MSP_ORG } from "./fixtures"

/**
 * Workspace-switch qualification for the ASSISTANT's Approve (Gravitre AI, `/ai`), ISOLATED LOCAL FIXTURES.
 * Founder directive 7669560092: verify stale approval controls are cleared after a switch and that no
 * approval from the previous workspace is submitted. Core's contract 7669398795 covers run approvals
 * (x-org-id + x-environment at send time); the assistant's Approve is a different endpoint
 * (`POST /api/assistant/conversation/{id}/execute`) and the web client attaches the workspace selected
 * when it is pressed. No Core, no hosted sign-in, no behavior change: this records what the build does.
 */
const PAGE = "/e2e/shots/ai"
const EXECUTE = /^POST \/api\/assistant\/conversation\/[^/]+\/execute$/
const APPROVE_LABEL = "Approve and run"

function stream(): string {
  const intelligence = {
    dialogueMode: "confirm",
    pendingTask: {
      type: "connector_action",
      status: "awaiting_confirm",
      params: {
        label: "Create HubSpot contact for Priya Raman",
        invoke_action: "HUBSPOT_CREATE_CONTACT",
        integration: "hubspot",
        requires_approval: true,
        approval_reason: "Writes a new contact to HubSpot",
      },
    },
  }
  return [
    { type: "start" },
    { type: "text-start", id: "0" },
    { type: "text-delta", id: "0", delta: "I can create that contact once you approve it." },
    { type: "text-end", id: "0" },
    { type: "data-intelligence", data: intelligence },
    { type: "finish" },
  ]
    .map((c) => `data: ${JSON.stringify(c)}\n\n`)
    .concat("data: [DONE]\n\n")
    .join("")
}

async function openWithPendingApproval(page: Page) {
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/api/chat", (route) =>
    route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream", "x-vercel-ai-ui-message-stream": "v1", "cache-control": "no-cache" },
      body: stream(),
    }),
  )
  await installOverrides(page, { ...persona.ownerInTwo })
  await page.goto(PAGE)
  await expect.poll(() => selectedOrgId(page), { message: "the page did not settle in Harbor MSP" }).toBe(MSP_ORG)
  const composer = page.getByRole("textbox", { name: "Message Gravitre" })
  await expect(composer).toBeVisible()
  await composer.fill("Add Priya Raman to HubSpot")
  await page.keyboard.press("Enter")
  await expect(approveButton(page)).toBeVisible({ timeout: 30_000 })
}

const approveButton = (page: Page) => page.getByRole("button", { name: APPROVE_LABEL }).filter({ visible: true }).first()

async function executeScopes(page: Page) {
  return page.evaluate(
    (src) => {
      const re = new RegExp(src)
      const w = window as unknown as { __FJ_SCOPES: Array<{ call: string; org: string | null; env: string | null }> }
      return w.__FJ_SCOPES.filter((s) => re.test(s.call)).map(({ org, env }) => ({ org, env }))
    },
    EXECUTE.source,
  )
}

test.describe("Workspace switch qualification: assistant Approve", () => {
  test.skip(({ isMobile }) => isMobile, "one viewport is enough for a scope check; the control is the same component")

  test("control: in the selected workspace, the assistant's Approve carries that organization", async ({ page }) => {
    await openWithPendingApproval(page)
    await approveButton(page).click()
    await expect.poll(async () => (await executeScopes(page)).length).toBe(1)
    expect((await executeScopes(page))[0]?.org).toBe(MSP_ORG)
  })

  test("control: with no switch, the pending Approve stays on screen", async ({ page }) => {
    await openWithPendingApproval(page)
    await page.waitForTimeout(6000)
    await expect(approveButton(page)).toBeVisible()
  })

  /** After a switch: the previous workspace's Approve and its thread leave the screen, stay gone, and nothing is sent. */
  async function expectClearedAndNotSent(page: Page, org: string) {
    await expect(approveButton(page), "the previous workspace's Approve is still on screen").toHaveCount(0, { timeout: 5000 })
    await expect(page.getByText("I can create that contact once you approve it.")).toHaveCount(0)
    // Stays gone: no restore of the previous workspace's conversation brings the control back.
    await page.waitForTimeout(2500)
    await expect(approveButton(page)).toHaveCount(0)
    await page.keyboard.press("Enter")
    await page.waitForTimeout(500)
    expect(await executeScopes(page), "an assistant Approve was sent after the switch").toEqual([])
    // The switch really happened and was kept (the app reverts an organization the user isn't in).
    expect(await selectedOrgId(page), "the switch did not stick").toBe(org)
  }

  test("organization switch in this tab: the previous workspace's assistant Approve is cleared and never sent", async ({ page }) => {
    await openWithPendingApproval(page)
    await selectWorkspaceInThisTab(page, { id: CLIENT_ORG, name: "Acme Dental" })
    await expectClearedAndNotSent(page, CLIENT_ORG)
  })

  test("environment switch in this tab: the previous environment's assistant Approve is cleared and never sent", async ({ page }) => {
    await openWithPendingApproval(page)
    await page.evaluate(() => {
      localStorage.setItem("gravitre:selectedEnvironment", "staging")
      window.dispatchEvent(new CustomEvent("gravitre:environment-changed", { detail: "staging" }))
    })
    await expectClearedAndNotSent(page, MSP_ORG)
    expect(await page.evaluate(() => localStorage.getItem("gravitre:selectedEnvironment")), "the environment switch did not stick").toBe("staging")
  })

  test("organization switch in another tab: the assistant Approve here is cleared and never sent", async ({ page, context }) => {
    await openWithPendingApproval(page)
    const other = await context.newPage()
    // A plain same-origin document: a fixture page here would first write its own harness org, a second switch.
    await other.goto("/robots.txt")
    await other.evaluate((org) => localStorage.setItem("gravitre:selectedOrg", JSON.stringify(org)), { id: CLIENT_ORG, name: "Acme Dental" })
    await other.close()
    await expectClearedAndNotSent(page, CLIENT_ORG)
  })
})
