import { expect, test, type Page, type WebSocketRoute } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Wrong workspace and revoked access after a refresh, ISOLATED LOCAL FIXTURES (no Core).
 *
 * Responses are only those Core ships today (#638 7680869257):
 *   - run in another org or environment → 404 "Run not found" (load and decisions);
 *   - membership revoked → 403 "Not a member of the requested organization", shown in the words every surface uses;
 *   - a role that could not be read → 500 "Role validation failed";
 *   - Voice connect refused → `{"type":"error","error_class":"auth"}`, close 1008.
 * The mid-session Voice revocation frame and close code are not confirmed by Core, so they are not
 * tested (directive 7681400014). Fixture evidence only: not signed-in, not hosted, not device.
 */
const RUN = "run_support_4821"
const DECISIONS = /^(Approve|Approve and continue|Reject|Save decisions)$/
const NOT_FOUND = { status: 404, body: { detail: "Run not found" } }
const REMOVED = "You no longer have access to this workspace. Nothing was done."
const NOT_MEMBER = { status: 403, body: { detail: "Not a member of the requested organization" } }
const ROLE_500 = { status: 500, body: { detail: "Role validation failed" } }

function pendingRun() {
  return {
    run: {
      id: RUN, workflow_id: "wf_support_routing", workflow_name: "Support escalation routing", status: "pending_approval", viewerCanApprove: true,
      environment: "production", triggered_by: "Schedule · hourly", started_at: "2026-12-08T07:00:00Z",
    },
    steps: [
      { id: "stp_1", name: "Fetch open escalations", stepType: "source", status: "completed", orderIndex: 0 },
      { id: "stp_3", name: "Approve P1 reassignment", stepType: "approval", status: "running", orderIndex: 1 },
    ],
  }
}

async function open(page: Page, overrides: Overrides) {
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  await installOverrides(page, { ...persona.smbOwner, ...overrides })
  await page.goto("/e2e/shots/run-detail")
}

const panel = (page: Page) => page.getByRole("region", { name: "Your approval is needed" })
const approve = (page: Page) => panel(page).getByRole("button", { name: "Approve and continue" })
const APPROVE = `POST /api/approvals/${RUN}/approve`

test.describe("After a refresh: the run belongs to another workspace, or access was revoked", () => {
  for (const [label, refusal, words] of [["another org or environment (404)", NOT_FOUND, "Check that the right workspace is selected"], ["membership revoked (403)", NOT_MEMBER, REMOVED]] as const) {
    test(`page load refused, ${label}: no run details and no decision offered`, async ({ page }) => {
      await open(page, { [`/api/runs/${RUN}`]: refusal, [APPROVE]: { body: { success: true } } })
      await expect(page.getByText("Run details are unavailable")).toBeVisible()
      await expect(page.getByText(words)).toBeVisible()
      // Trying again only helps while the person may still have access. Otherwise the message says who can restore it, and holds focus.
      await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(refusal === NOT_MEMBER ? 0 : 1)
      if (refusal === NOT_MEMBER) {
        const lost = page.getByRole("alert").filter({ hasText: "Ask a workspace owner to add you again" })
        await expect(lost).toBeFocused()
      }
      await expect(page.getByText("Support escalation routing")).toHaveCount(0)
      await expect(page.getByRole("button", { name: DECISIONS })).toHaveCount(0)
      await page.waitForTimeout(300)
      expect(await calls(page, APPROVE)).toBe(0)
    })
  }

  for (const [label, refusal, text] of [
    ["run now in another environment (404)", NOT_FOUND, "Run not found"],
    ["membership revoked (403)", NOT_MEMBER, REMOVED],
  ] as const) {
    test(`approve refused, ${label}: Core's refusal is shown, not held as unconfirmed, sent once`, async ({ page }) => {
      await open(page, { [`/api/runs/${RUN}`]: { body: pendingRun() }, [APPROVE]: refusal })
      await approve(page).click()
      await expect(page.getByText(text).first()).toBeVisible()
      await expect(page.getByRole("status").filter({ hasText: "didn't get an answer" })).toHaveCount(0)
      await page.waitForTimeout(400)
      expect(await calls(page, APPROVE), "a refused decision was retried").toBe(1)
    })
  }

  test("approve when the role could not be read (500): held as unconfirmed, never retried or offered again", async ({ page }) => {
    await open(page, { [`/api/runs/${RUN}`]: { body: pendingRun() }, [APPROVE]: ROLE_500 })
    await approve(page).click()
    await expect(page.getByRole("status").filter({ hasText: "didn't get an answer" })).toBeVisible()
    for (const b of await panel(page).getByRole("button", { name: DECISIONS }).all()) await expect(b).toBeDisabled()
    await page.waitForTimeout(400)
    expect(await calls(page, APPROVE)).toBe(1)
  })
})

test.describe("Voice: connect refused for the workspace", () => {
  test.skip(({ browserName }) => browserName !== "chromium", "fake microphone flags are Chromium-only")

  // Was a Front defect (reported on #638 7681531061): on a terminal refusal the microphone and
  // AudioContext stayed open because the following close is ignored as "session ended".
  test("auth error then close 1008: the session ends, the microphone is released, and it does not reconnect", async ({ page }) => {
    const sockets: WebSocketRoute[] = []
    await page.routeWebSocket(/\/api\/voice\/pipecat\/ws/, (route) => { sockets.push(route) })
    await page.goto("/e2e/voice-duplex?transport=pipecat&ws=" + encodeURIComponent("http://127.0.0.1:8799"))
    const harness = page.getByTestId("voice-duplex-harness")
    await expect(harness).toHaveAttribute("data-ready", "true")
    await page.getByTestId("voice-duplex-start").click()
    await expect.poll(() => sockets.length).toBe(1)
    sockets[0].send(JSON.stringify({ type: "error", error_class: "auth", message: "Not a member of the requested organization" }))
    await sockets[0].close({ code: 1008, reason: "policy" })
    await expect(harness).toHaveAttribute("data-active", "false")
    await page.waitForTimeout(3000)
    expect(sockets.length, "Voice reconnected after Core refused the workspace").toBe(1)
  })
})
