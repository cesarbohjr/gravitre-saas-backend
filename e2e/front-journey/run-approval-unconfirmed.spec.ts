import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, noHorizontalOverflow, persona, type Overrides } from "./fixtures"

/**
 * The same M1 rule on the run page, ISOLATED LOCAL FIXTURES (no Core): an approval decision that
 * gets no answer from Core may or may not have gone through. Whichever way the run is approved
 * (execute approval, a single in-graph approval, or a batch), the page says so in place, moves
 * focus there, offers no second decision and never retries. A refusal Core answered stays one.
 */
const RUN = "run_support_4821"
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource|Encountered a script tag while rendering React component/
const TIMEOUT = { status: 504, body: { detail: "Upstream timed out" } }

/** Core works out for each viewer whether they may approve a waiting run. */
function runAt(status: string, viewerCanApprove = true) {
  return {
    run: {
      id: RUN,
      workflow_id: "wf_support_routing",
      workflow_name: "Support escalation routing",
      status,
      viewerCanApprove,
      environment: "production",
      triggered_by: "Schedule · hourly",
      created_by: "dana.whitfield@northwind.example",
      started_at: "2026-12-08T07:00:00Z",
    },
    steps: [
      { id: "stp_1", name: "Fetch open escalations", stepType: "source", status: "completed", orderIndex: 0 },
      { id: "stp_3", name: "Approve P1 reassignment", stepType: "approval", status: "running", orderIndex: 1 },
    ],
  }
}

const batch = {
  batchId: "batch_1",
  runId: RUN,
  nodeId: "node_review",
  status: "pending",
  items: [
    { itemKey: "item_a", label: "Reassign ticket #88213", status: "pending" },
    { itemKey: "item_b", label: "Reassign ticket #88214", status: "pending" },
  ],
}

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  await installOverrides(page, { ...persona.smbOwner, ...overrides })
  await page.goto("/e2e/shots/run-detail")
  return errors
}

/** The approval card: the heading sits in the card's first row. */
const panel = (page: Page) => page.getByRole("region", { name: "Your approval is needed" })
const notice = (page: Page) => page.getByRole("status").filter({ hasText: "didn't get an answer" })

async function expectHeld(page: Page, decisionCall: string) {
  await expect.poll(() => calls(page, decisionCall)).toBe(1)
  await expect(notice(page)).toBeVisible()
  await expect(notice(page)).toContainText("may or may not have gone through")
  await expect(notice(page)).toBeFocused()
  for (const b of await panel(page).getByRole("button", { name: /^(Approve|Approve and continue|Reject|Save decisions)$/ }).all()) {
    await expect(b, "a decision offered again after an unconfirmed one").toBeDisabled()
  }
  // Nothing says it failed or succeeded.
  await expect(page.getByText("Upstream timed out")).toHaveCount(0)
  await page.waitForTimeout(400)
  expect(await calls(page, decisionCall)).toBe(1)
  const { scrollWidth, innerWidth } = await noHorizontalOverflow(page)
  expect(scrollWidth).toBeLessThanOrEqual(innerWidth + 1)
}

test.describe("Run page: an unconfirmed approval decision", () => {
  test("execute approval: no answer from Core is held, announced and not offered again", async ({ page }, info) => {
    const call = `POST /api/approvals/${RUN}/approve`
    const errors = await open(page, { [`/api/runs/${RUN}`]: { body: runAt("pending_approval") }, [call]: TIMEOUT })
    await expect(panel(page)).toContainText("This run needs approval before it can start. Nothing changes until someone approves it.")
    await panel(page).getByRole("button", { name: "Approve and continue" }).click()
    await expectHeld(page, call)
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-run-approval-unconfirmed.png` })
    expect(errors).toEqual([])
  })

  test("single in-graph approval: no answer from Core is held the same way", async ({ page }) => {
    const call = `POST /api/workflows/runs/${RUN}/resume`
    const errors = await open(page, {
      [`/api/runs/${RUN}`]: { body: runAt("awaiting_approval") },
      [`/api/workflows/runs/${RUN}/approval-batch`]: { body: { batch: null } },
      [call]: TIMEOUT,
    })
    await expect(panel(page)).toContainText("Approve to let the remaining steps run, or reject to stop the run here.")
    const reject = panel(page).getByRole("button", { name: "Reject" })
    await reject.focus()
    await page.keyboard.press("Enter")
    // A rejection asks for a reason first; nothing is sent until it's confirmed.
    const dialog = page.getByRole("alertdialog", { name: "Reject this request?" })
    await expect(dialog.getByRole("button", { name: "Reject" })).toBeDisabled()
    await dialog.getByLabel("Reason for rejecting").fill("Wrong ticket")
    expect(await calls(page, call)).toBe(0)
    await dialog.getByRole("button", { name: "Reject" }).click()
    await expectHeld(page, call)
    expect(errors).toEqual([])
  })

  test("batch approval: no answer from Core is held and the batch is not offered again", async ({ page }) => {
    const call = `POST /api/workflows/runs/${RUN}/approval-batch/decide`
    const errors = await open(page, {
      [`/api/runs/${RUN}`]: { body: runAt("awaiting_approval") },
      [`/api/workflows/runs/${RUN}/approval-batch`]: { body: { batch } },
      [call]: TIMEOUT,
    })
    await expect(page.getByText("2 items to decide")).toBeVisible()
    for (const label of ["Reassign ticket #88213", "Reassign ticket #88214"]) {
      await panel(page).getByText(label).locator("xpath=ancestor::*[.//button][1]").getByRole("button", { name: "Approve" }).click()
    }
    await panel(page).getByRole("button", { name: "Save decisions" }).click()
    await expectHeld(page, call)
    expect(errors).toEqual([])
  })

  test("control: a refusal Core answered stays a refusal and the decision stays available", async ({ page }) => {
    const call = `POST /api/approvals/${RUN}/approve`
    const errors = await open(page, {
      [`/api/runs/${RUN}`]: { body: runAt("pending_approval") },
      [call]: { status: 403, body: { detail: "You can't approve this run" } },
    })
    await panel(page).getByRole("button", { name: "Approve and continue" }).click()
    await expect(page.getByText("You can't approve this run")).toBeVisible()
    await expect(notice(page)).toHaveCount(0)
    await expect(panel(page).getByRole("button", { name: "Approve and continue" })).toBeEnabled()
    expect(await calls(page, call)).toBe(1)
    expect(errors).toEqual([])
  })

  test("a member sees who can decide and gets no Approve or Reject", async ({ page }) => {
    await installOverrides(page, { ...persona.smbMember, [`GET /api/runs/${RUN}`]: { status: 200, body: runAt("pending_approval", false) } })
    await page.goto("/e2e/shots/run-detail")
    await expect(page.getByText("Your role can't approve or reject this run. Nothing changes until someone who can decides.")).toBeVisible()
    await expect(page.getByRole("button", { name: /^(Approve|Approve and continue|Reject|Save decisions)$/ })).toHaveCount(0)
  })
})
