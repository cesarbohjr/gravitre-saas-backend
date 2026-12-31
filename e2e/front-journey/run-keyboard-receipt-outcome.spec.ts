import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, ORG, persona, setReplies } from "./fixtures"

/**
 * Keyboard-only pass of the run page from approval to receipt to verified outcome (directive 7687077065).
 * FIXTURE-ONLY STATES: every response is a local synthetic fixture (no Core, no signed-in session, no
 * screen reader). It checks what a keyboard user can reach and what is exposed to assistive technology
 * (focus, visible focus, live status); it is not a human or screen-reader review.
 */
const RUN = "run_support_4821"
const ENV_ID = "6f0c2b8e-7d1a-4c55-9a43-0d2f6b1e9c70"
const RECEIPT_ID = "9e4a1f6c-2d3b-4c7e-8a90-1b5f7d2c6e38"
const APPROVE = `POST /api/approvals/${RUN}/approve`
const T = (m: number) => new Date(Date.now() - m * 60_000).toISOString()
const base = {
  id: RUN, workflow_id: "wf_support_routing", workflow_name: "Support escalation routing",
  environment: "production", environmentId: ENV_ID, triggered_by: "Schedule · hourly", started_at: T(44),
}
const step = (id: string, name: string, stepType: string, status: string, orderIndex: number, extra = {}) => ({ id, name, stepType, status, orderIndex, ...extra })
const pending = { run: { ...base, status: "pending_approval", viewerCanApprove: true }, steps: [step("stp_3", "Approve P1 reassignment", "approval", "running", 0), step("stp_4", "Assign tickets in Zendesk", "connector", "pending", 1)] }
const committed = {
  run: { ...base, status: "completed", completed_at: T(1) },
  steps: [
    step("stp_3", "Approve P1 reassignment", "approval", "completed", 0, { outputSnapshot: { decision: "approved" } }),
    step("stp_4", "Assign tickets in Zendesk", "connector", "completed", 1, { outputSnapshot: { receipt_id: RECEIPT_ID } }),
  ],
}
const outcome = {
  businessOutcome: {
    id: RUN, runId: RUN, orgId: ORG, title: "P1 tickets reassigned", status: "verified", lifecycleState: "verified",
    sections: { summary: "3 P1 tickets were reassigned in Zendesk.", verification: { verified: true, confidence: "verified", method: "Provider receipt" } },
  },
  durableEvidence: {
    orgId: ORG, environmentId: ENV_ID, runId: RUN,
    effects: [{ outcomeId: "2b7d9c1e-4f60-4a8b-9e21-5c3d7a0f1b84", receiptId: RECEIPT_ID, result: "success", verifiedAt: T(0).replace(/\.\d+Z$/, "Z") }],
  },
}

type Stop = { name: string; tag: string; visible: boolean; inMain: boolean }
async function focused(page: Page): Promise<Stop> {
  // Focus rings fade in (CSS transitions): read the style once they have finished, as keyboard-focus.spec.ts does.
  await page.waitForFunction(() => {
    const e = document.activeElement
    return !e || e.getAnimations({ subtree: false }).every((a) => a.playState !== "running")
  }, undefined, { timeout: 2_000 }).catch(() => {})
  return page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null
    if (!el || el === document.body) return { name: "(body)", tag: "body", visible: false, inMain: false }
    // Tab past the last control moves focus to the browser itself; the page keeps its last activeElement.
    if (!document.hasFocus()) return { name: "(outside the page)", tag: "outside", visible: false, inMain: false }
    const shows = (x: Element) => {
      const cs = getComputedStyle(x)
      return (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) || (cs.boxShadow !== "none" && !/^(rgba\(0, 0, 0, 0\)[^,]*,?\s*)+$/.test(cs.boxShadow))
    }
    // Some fields draw focus on a wrapper (focus-within); accept the parent.
    const ring = shows(el) || (el.parentElement !== null && el.parentElement.matches(":focus-within") && shows(el.parentElement))
    const name = (el.getAttribute("aria-label") || el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 60)
    return { name, tag: el.tagName.toLowerCase(), visible: ring, inMain: Boolean(el.closest("main")) }
  })
}

/** Tab forward until `name` has focus; returns every stop on the way. Fails after `limit` presses (a trap or an unreachable control). */
async function tabTo(page: Page, name: RegExp, limit = 80): Promise<Stop[]> {
  const stops: Stop[] = []
  for (let i = 0; i < limit; i++) {
    await page.keyboard.press("Tab")
    const stop = await focused(page)
    stops.push(stop)
    if (name.test(stop.name)) return stops
  }
  throw new Error(`"${name}" not reached by Tab in ${limit} presses: ${stops.map((s) => s.name).join(" | ")}`)
}

test.describe("Keyboard only: approve, then the receipt and the outcome (fixture-only states)", () => {
  test.skip(({ isMobile }) => isMobile, "hardware-keyboard pass; the phone layout is covered by the touch checks")

  test("approve with the keyboard; the new status is announced, focus is not lost, and the outcome is reachable", async ({ page }) => {
    const errors: string[] = []
    page.on("pageerror", (e) => errors.push(e.message))
    await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
    await installOverrides(page, {
      ...persona.smbOwner,
      [`GET /api/runs/${RUN}`]: { status: 200, body: pending },
      [`GET /api/business-outcomes/${RUN}`]: { status: 200, body: {} },
      [APPROVE]: { status: 200, body: { success: true, status: "approved" } },
    })
    await page.goto("/e2e/shots/run-detail")
    await expect(page.getByRole("region", { name: "Your approval is needed" })).toBeVisible()

    // 1. Reach Approve by Tab alone, with a visible focus indicator on every stop.
    const toApprove = await tabTo(page, /^Approve and continue$/)
    expect(toApprove.filter((s) => !s.visible).map((s) => s.name), "stops without a visible focus indicator").toEqual([])
    test.info().annotations.push({ type: "tab-order-to-approve", description: toApprove.map((s) => s.name).join(" | ") })

    // 2. Decide with the keyboard. Core then reports the run finished with a receipt and a measured outcome.
    await setReplies(page, {
      [`GET /api/runs/${RUN}`]: { status: 200, body: committed },
      [`GET /api/business-outcomes/${RUN}`]: { status: 200, body: outcome },
    })
    await page.keyboard.press("Enter")
    await expect.poll(() => calls(page, APPROVE)).toBe(1)

    // 3. The result is exposed in a live region, so it is announced without moving focus.
    const live = page.locator('[role="status"], [aria-live="polite"], [aria-live="assertive"]')
    await expect(live.filter({ hasText: /All 2 steps finished|Completed/ }).first()).toBeVisible()
    const outcomeCheck = page.getByRole("region", { name: "Outcome check · verification" })
    await expect(outcomeCheck).toContainText("Independently measured")

    // 4. Focus was not dropped to the page body when the approval card went away.
    const after = await focused(page)
    test.info().annotations.push({ type: "focus-after-approve", description: `${after.tag}: ${after.name}` })
    expect(after.tag, "focus fell back to the page body after the decision").not.toBe("body")

    // 5. No decision is offered again, and the page can still be tabbed through without a trap.
    await expect(page.getByRole("button", { name: /^(Approve and continue|Reject)$/ })).toHaveCount(0)
    const rest: Stop[] = []
    for (let i = 0; i < 40; i++) { await page.keyboard.press("Tab"); rest.push(await focused(page)) }
    expect(new Set(rest.map((s) => `${s.tag}:${s.name}`)).size, "Tab is stuck on one control").toBeGreaterThan(3)
    expect(rest.filter((s) => s.tag !== "body" && s.tag !== "outside" && !s.visible).map((s) => s.name), "stops without a visible focus indicator").toEqual([])
    expect(await calls(page, APPROVE)).toBe(1)
    expect(errors).toEqual([])
  })
})

test.describe("Keyboard only: the run finishes before Core's approval answer arrives (fixture-only states)", () => {
  test.skip(({ isMobile }) => isMobile, "hardware-keyboard pass")

  test("focus moves to the run title, not the page body, when the page's own refresh shows the finished run first", async ({ page }) => {
    // Seen in CI run 50451279933 on 524baf3c2: the run page polls while a run waits for approval, so the
    // refreshed run can arrive before the approval POST answers. The card then unmounted with focus in it.
    await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
    await installOverrides(page, {
      ...persona.smbOwner,
      [`GET /api/runs/${RUN}`]: { status: 200, body: pending },
      [`GET /api/business-outcomes/${RUN}`]: { status: 200, body: {} },
      [APPROVE]: { status: 200, body: { success: true, status: "completed" }, delayMs: 6_000 },
    })
    await page.goto("/e2e/shots/run-detail")
    await expect(page.getByRole("region", { name: "Your approval is needed" })).toBeVisible()
    await tabTo(page, /^Approve and continue$/)
    await setReplies(page, {
      [`GET /api/runs/${RUN}`]: { status: 200, body: committed },
      [`GET /api/business-outcomes/${RUN}`]: { status: 200, body: outcome },
    })
    await page.keyboard.press("Enter")
    // The poll shows the finished run while the approval answer is still on its way.
    await expect(page.getByRole("button", { name: /^(Approve and continue|Reject)$/ })).toHaveCount(0, { timeout: 5_000 })
    expect(await calls(page, APPROVE)).toBe(1)
    await expect(page.locator("h1#run-outcome-title")).toBeFocused()
    // The late answer does not move focus again or offer a second decision.
    await page.waitForTimeout(6_500)
    await expect(page.locator("h1#run-outcome-title")).toBeFocused()
    expect(await calls(page, APPROVE)).toBe(1)
  })
})

test.describe("Keyboard only: the approval card goes before the run's status changes (fixture-only states)", () => {
  test.skip(({ isMobile }) => isMobile, "hardware-keyboard pass")

  test("focus moves to the run title, not the page body, when the approval check fails after the decision", async ({ page }) => {
    // Seen in signed CI run 50591224450 (msp-local run-approval-journey.spec.ts:228): after the final
    // keyboard approval the page read focus on body. The approval check polls every 2 s while the run
    // waits; once Core has the decision it can fail, which removes Approve while the page still shows the
    // run waiting, so the rule keyed to the waiting state never moved focus.
    const RESUME = `POST /api/workflows/runs/${RUN}/resume`
    const BATCH = `GET /api/workflows/runs/${RUN}/approval-batch`
    const waiting = { run: { ...base, status: "awaiting_approval", viewerCanApprove: true }, steps: [step("stp_3", "Approve P1 reassignment", "approval", "awaiting_approval", 0), step("stp_4", "Assign tickets in Zendesk", "connector", "pending", 1)] }
    await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
    await installOverrides(page, {
      ...persona.smbOwner,
      [`GET /api/runs/${RUN}`]: { status: 200, body: waiting },
      [BATCH]: { status: 200, body: { batch: null } },
      [`GET /api/business-outcomes/${RUN}`]: { status: 200, body: {} },
      [RESUME]: { status: 200, body: { success: true, status: "completed" }, delayMs: 300 },
    })
    await page.goto("/e2e/shots/run-detail")
    await expect(page.getByRole("region", { name: "Your approval is needed" })).toBeVisible()
    await tabTo(page, /^Approve and continue$/)
    // Core has the decision: the approval check now fails, and the run read is slow to show it finished.
    await setReplies(page, {
      [BATCH]: { status: 409, body: { detail: "Run is not awaiting approval" } },
      [`GET /api/runs/${RUN}`]: { status: 200, body: waiting, delayMs: 8_000 },
    })
    await page.keyboard.press("Enter")
    await expect.poll(() => calls(page, RESUME)).toBe(1)
    await expect(page.getByRole("button", { name: /^(Approve and continue|Reject)$/ })).toHaveCount(0, { timeout: 6_000 })
    await expect(page.locator("h1#run-outcome-title")).toBeFocused()
    // When the finished run arrives, focus stays on the title and no second decision is offered.
    await setReplies(page, {
      [`GET /api/runs/${RUN}`]: { status: 200, body: committed },
      [`GET /api/business-outcomes/${RUN}`]: { status: 200, body: outcome },
    })
    await expect(page.getByRole("region", { name: "Outcome check · verification" })).toContainText("Independently measured", { timeout: 20_000 })
    await expect(page.locator("h1#run-outcome-title")).toBeFocused()
    expect(await calls(page, RESUME)).toBe(1)
  })
})

test.describe("Keyboard only: skip link (fixture page)", () => {
  test.skip(({ isMobile }) => isMobile, "hardware-keyboard pass")

  test("the first Tab stop skips the sidebar and top bar, and the next Tab lands inside the page", async ({ page }) => {
    await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
    await installOverrides(page, { ...persona.smbOwner, [`GET /api/runs/${RUN}`]: { status: 200, body: pending } })
    await page.goto("/e2e/shots/run-detail")
    await expect(page.getByRole("region", { name: "Your approval is needed" })).toBeVisible()
    await page.keyboard.press("Tab")
    const skip = page.getByRole("link", { name: "Skip to main content" })
    await expect(skip).toBeFocused()
    await expect(skip).toBeInViewport()
    await page.keyboard.press("Enter")
    await expect(page.locator("main#main-content")).toBeFocused()
    await page.keyboard.press("Tab")
    const next = await focused(page)
    expect(next.inMain, `after the skip link, Tab landed outside the page content: ${next.name}`).toBe(true)
  })
})
