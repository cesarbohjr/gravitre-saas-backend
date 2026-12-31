import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * F1b option a (owner decision, #638 7675525840), ISOLATED LOCAL FIXTURES (no Core): at an in-run
 * approval gate the approver sees each exact write (action, record, fields and values, fingerprint)
 * before Approve can be used. Shape from Core's `approval_context.proposed_writes`.
 */
const RUN = "run_support_4821"
const RESUME = `POST /api/workflows/runs/${RUN}/resume`
const WRITE = {
  node_id: "write_deal",
  invoke_action: "hubspot.update_deal",
  arguments: { DEAL_ID: "9001", DEAL_PROPERTIES: { dealstage: "closedwon" }, connector_id: "conn_1" },
  fingerprint: "a3f9c2e17b4d0e6f5a8b9c0d1e2f3a4b",
}

function gateRun(approvalContext: Record<string, unknown> | undefined) {
  return {
    run: {
      id: RUN,
      workflow_id: "wf_deal_progress",
      workflow_name: "Pipeline progression",
      status: "awaiting_approval",
      viewerCanApprove: true,
      environment: "production",
      triggered_by: "Objective",
      started_at: "2026-12-13T07:00:00Z",
      parameters: approvalContext ? { approval_context: approvalContext } : {},
    },
    steps: [
      { id: "stp_1", name: "Read deal", stepType: "source", status: "completed", orderIndex: 0 },
      { id: "stp_2", name: "Approve the update", stepType: "approval", status: "running", orderIndex: 1 },
    ],
  }
}

async function open(page: Page, overrides: Overrides) {
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  // Record any moment Approve is usable while the exact writes are not on screen.
  await page.addInitScript(() => {
    const w = window as unknown as { __approveWithoutWrites: number }
    w.__approveWithoutWrites = 0
    new MutationObserver(() => {
      const approve = document.querySelector<HTMLButtonElement>('[data-review-cta="approve"]')
      const expectsWrites = document.documentElement.dataset.expectWrites === "1"
      if (approve && !approve.disabled && expectsWrites && !document.querySelector("[data-proposed-write]")) w.__approveWithoutWrites++
    }).observe(document, { subtree: true, childList: true, attributes: true })
  })
  await installOverrides(page, { ...persona.smbOwner, ...overrides })
  await page.goto("/e2e/shots/run-detail")
}

const panel = (page: Page) => page.getByRole("region", { name: "Your approval is needed" })
const approve = (page: Page) => panel(page).getByRole("button", { name: "Approve and continue" })

test.describe("In-run approval shows the exact writes it seals", () => {
  test("action, record, fields and fingerprint are shown, and Approve is never usable before them", async ({ page }) => {
    await page.addInitScript(() => { document.documentElement.dataset.expectWrites = "1" })
    await open(page, {
      [`/api/runs/${RUN}`]: { body: gateRun({ node_id: "gate", proposed_writes: [WRITE] }) },
      [`/api/workflows/runs/${RUN}/approval-batch`]: { body: { batch: null } },
      [RESUME]: { body: { success: true, status: "running" } },
    })
    const writes = panel(page).getByRole("region", { name: "Changes this approval allows" })
    await expect(writes).toContainText("hubspot.update_deal")
    await expect(writes).toContainText("DEAL_ID")
    await expect(writes).toContainText("9001")
    await expect(writes).toContainText("dealstage")
    await expect(writes).toContainText("closedwon")
    await expect(writes).toContainText("a3f9c2e17b4d")
    await expect(approve(page)).toBeEnabled()
    expect(await page.evaluate(() => (window as unknown as { __approveWithoutWrites: number }).__approveWithoutWrites)).toBe(0)
    await approve(page).click()
    await expect.poll(() => calls(page, RESUME)).toBe(1)
  })

  test("writes Core sent but Front can't read in full: Approve stays unavailable, Reject stays available", async ({ page }) => {
    await open(page, {
      [`/api/runs/${RUN}`]: { body: gateRun({ node_id: "gate", proposed_writes: [{ ...WRITE, fingerprint: undefined }] }) },
      [`/api/workflows/runs/${RUN}/approval-batch`]: { body: { batch: null } },
    })
    await expect(panel(page).getByRole("alert")).toContainText("approving is paused")
    await expect(approve(page)).toBeDisabled()
    await expect(panel(page).getByRole("button", { name: "Reject" })).toBeEnabled()
    await page.waitForTimeout(300)
    expect(await calls(page, RESUME)).toBe(0)
  })

  // Nexus review of 37bf98607 (#638 7677517316), finding 1: in batch mode an unreadable seal must
  // pause only Approve; each item can still be rejected and an all-rejected batch submitted.
  test("batch with unreadable writes: items can still be rejected and the all-rejected batch is submitted", async ({ page }) => {
    const decide = `POST /api/workflows/runs/${RUN}/approval-batch/decide`
    const batch = {
      batchId: "batch_1", runId: RUN, nodeId: "node_review", status: "pending",
      items: [
        { itemKey: "item_a", label: "Update deal 9001", status: "pending" },
        { itemKey: "item_b", label: "Update deal 9002", status: "pending" },
      ],
    }
    await open(page, {
      [`/api/runs/${RUN}`]: { body: gateRun({ node_id: "gate", proposed_writes: [{ ...WRITE, node_id: undefined }] }) },
      [`/api/workflows/runs/${RUN}/approval-batch`]: { body: { batch } },
      [decide]: { body: { success: true, status: "failed" } },
    })
    await expect(page.getByText("2 items to decide")).toBeVisible()
    const reason = panel(page).getByRole("alert")
    await expect(reason).toContainText("approving is paused")
    const reasonId = await reason.getAttribute("id")
    expect(reasonId).toBeTruthy()
    const item = (label: string) => panel(page).getByText(label).locator("xpath=ancestor::*[.//button][1]")
    for (const label of ["Update deal 9001", "Update deal 9002"]) {
      const approveItem = item(label).getByRole("button", { name: "Approve" })
      await expect(approveItem).toBeDisabled()
      await expect(approveItem).toHaveAttribute("aria-describedby", reasonId!)
      await item(label).getByRole("button", { name: "Reject" }).click()
    }
    await panel(page).getByRole("button", { name: "Save decisions" }).click()
    await expect.poll(() => calls(page, decide)).toBe(1)
  })

  test("values are shown exactly: a quoted string is not a number, and hidden characters are visible", async ({ page }) => {
    await open(page, {
      [`/api/runs/${RUN}`]: {
        body: gateRun({
          node_id: "gate",
          proposed_writes: [{ ...WRITE, arguments: { DEAL_ID: "9001", amount: 1200, owner: "null", note: "paid\u202Eexe.pdf" } }],
        }),
      },
      [`/api/workflows/runs/${RUN}/approval-batch`]: { body: { batch: null } },
    })
    const writes = panel(page).getByRole("region", { name: "Changes this approval allows" })
    await expect(writes).toContainText('"9001"')
    await expect(writes).toContainText("1200")
    await expect(writes).not.toContainText('"1200"')
    await expect(writes).toContainText('"null"')
    await expect(writes).toContainText('"paid⟦U+202E⟧exe.pdf"')
    await expect(writes).toContainText("normally invisible")
    await expect(writes).toContainText("(shortened)")
  })

  test("control: a gate with no proposed writes is unchanged", async ({ page }) => {
    await open(page, {
      [`/api/runs/${RUN}`]: { body: gateRun({ node_id: "gate" }) },
      [`/api/workflows/runs/${RUN}/approval-batch`]: { body: { batch: null } },
    })
    await expect(approve(page)).toBeEnabled()
    await expect(panel(page).getByRole("region", { name: "Changes this approval allows" })).toHaveCount(0)
  })
})
