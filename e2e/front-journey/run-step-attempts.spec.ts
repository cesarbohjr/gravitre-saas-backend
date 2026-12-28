import { expect, test, type Page } from "@playwright/test"
import { installOverrides, persona, type Overrides } from "./fixtures"
import {
  FAILED_REPLACEMENT_RUN_DETAIL, SKIPPED_REPLACEMENT_RUN_DETAIL,
  NEW_OBSERVABILITY, NEW_RUN_DETAIL, OLD_OBSERVABILITY, OLD_RUN_DETAIL, RUN, RUNNING_RUN_DETAIL, SUPERSEDED_ONLY_RUN_DETAIL,
} from "./run-step-attempts.fixtures"

/**
 * Interrupted step attempts on Run detail and its observability replay (directive 7659316621), SYNTHETIC
 * FIXTURES for Core's branch-only additive fields. Old payloads render exactly as before; a step reads as a
 * historical attempt only when `attemptDisposition` is "interrupted"; `supersededBy` never reads as success.
 */
async function open(page: Page, run: unknown, observability: unknown) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  const overrides: Overrides = {
    ...persona.smbOwner,
    [`GET /api/runs/${RUN}`]: { status: 200, body: run },
    [`GET /api/runs/${RUN}/observability`]: { status: 200, body: observability },
    [`GET /api/business-outcomes/${RUN}`]: { status: 200, body: {} },
  }
  await installOverrides(page, overrides)
  await page.goto("/e2e/shots/run-detail")
  const steps = page.getByRole("region", { name: "What happened · execution" })
  await expect(steps).toBeVisible()
  return { errors, steps }
}

async function replayStatuses(page: Page) {
  await page.locator("summary", { hasText: "Step details" }).click()
  const replay = page.locator("h3", { hasText: "Order of events" }).locator("xpath=..").locator("li")
  await expect(replay.first()).toBeVisible()
  return replay
}

const SUCCESS_WORDING = /succeeded|successful|worked|was applied|settled|done by the later/i

test.describe("Run detail: interrupted step attempts (synthetic, branch-only contract)", () => {
  test("old payload (no attempt fields) renders as before: the row still reads Running, three steps counted", async ({ page }) => {
    const { errors, steps } = await open(page, OLD_RUN_DETAIL, OLD_OBSERVABILITY)
    await expect(steps.locator(".ro-step")).toHaveCount(3)
    await expect(steps.locator(".ro-step").nth(1).locator(".ov-pill")).toHaveText("Running")
    await expect(steps).toContainText("2 of 3")
    await expect(page.locator("body")).not.toContainText("Interrupted attempt")
    await expect(page.locator("[data-attempt]")).toHaveCount(0)
    const replay = await replayStatuses(page)
    await expect(replay.nth(1)).toContainText("Running")
    await expect(page.locator("body")).not.toContainText(/interrupted attempt/i)
    expect(errors).toEqual([])
  })

  test("new payload: the interrupted attempt reads as history, not running, and isn't counted as a step", async ({ page }) => {
    const { errors, steps } = await open(page, NEW_RUN_DETAIL, NEW_OBSERVABILITY)
    const row = steps.locator('.ro-step[data-attempt="interrupted"]')
    await expect(row).toHaveCount(1)
    await expect(row.locator(".ov-pill")).toHaveText("Interrupted attempt")
    await expect(steps.locator(".ov-pill", { hasText: /^Running$/ })).toHaveCount(0)
    await expect(steps).toContainText("2 of 2")
    // The sentence at the top counts the same steps: a run that recovered and finished isn't called unfinished.
    await expect(page.locator("main")).toContainText("All 2 steps finished.")
    const note = row.getByTestId("interrupted-attempt-note")
    await expect(note).toContainText("This attempt stopped before it finished and isn't running.")
    await expect(note).toContainText("check that attempt's own status for what happened")
    await expect(note).not.toContainText(SUCCESS_WORDING)
    const link = note.getByRole("link", { name: "Go to the later attempt" })
    await expect(link).toHaveAttribute("href", "#run-step-stp_assign_a2")
    // The later attempt shows its own status; the link is not a claim about it.
    await expect(steps.locator("#run-step-stp_assign_a2 .ov-pill")).toHaveText("Done")
    const replay = await replayStatuses(page)
    await expect(replay.nth(1).locator('[data-attempt="interrupted"]')).toContainText("Interrupted attempt")
    // The stored "running" status is not shown as this attempt's status.
    await expect(replay.nth(1).locator("span", { hasText: /^running$/i })).toHaveCount(0)
    await expect(replay.nth(2)).toContainText("Completed")
    expect(errors).toEqual([])
  })

  for (const [label, run, pill] of [
    ["failed", FAILED_REPLACEMENT_RUN_DETAIL, "Failed"],
    ["skipped", SKIPPED_REPLACEMENT_RUN_DETAIL, "Skipped"],
  ] as const) {
    test(`a later ${label} attempt is linked without saying it settled or succeeded`, async ({ page }) => {
      const { errors, steps } = await open(page, run, OLD_OBSERVABILITY)
      const row = steps.locator('.ro-step[data-attempt="interrupted"]')
      await expect(row.locator(".ov-pill")).toHaveText("Interrupted attempt")
      const note = row.getByTestId("interrupted-attempt-note")
      await expect(note).toContainText("check that attempt's own status for what happened")
      await expect(note).not.toContainText(SUCCESS_WORDING)
      await expect(note.getByRole("link", { name: "Go to the later attempt" })).toHaveAttribute("href", "#run-step-stp_assign_a2")
      // The later attempt reads as what it is.
      await expect(steps.locator("#run-step-stp_assign_a2 .ov-pill")).toHaveText(pill)
      await expect(steps).not.toContainText(SUCCESS_WORDING)
      expect(errors).toEqual([])
    })
  }

  test("a genuinely running step of a running run still reads Running", async ({ page }) => {
    const { errors, steps } = await open(page, RUNNING_RUN_DETAIL, OLD_OBSERVABILITY)
    await expect(steps.locator(".ro-step").nth(1).locator(".ov-pill")).toHaveText("Running")
    await expect(page.locator("body")).not.toContainText("Interrupted attempt")
    expect(errors).toEqual([])
  })

  test("supersededBy alone, without the interrupted disposition, changes nothing", async ({ page }) => {
    const { errors, steps } = await open(page, SUPERSEDED_ONLY_RUN_DETAIL, OLD_OBSERVABILITY)
    await expect(steps.locator(".ro-step").first().locator(".ov-pill")).toHaveText("Running")
    await expect(page.locator("body")).not.toContainText(/Interrupted attempt|later attempt/)
    expect(errors).toEqual([])
  })
})
