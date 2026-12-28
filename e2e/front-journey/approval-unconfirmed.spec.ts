import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, noHorizontalOverflow, persona, setReplies, type Overrides } from "./fixtures"

/**
 * M1 approval rule on the web Approvals page, ISOLATED LOCAL FIXTURES (no Core):
 * an Approve that gets no answer from Core (timeout, lost connection, 5xx) may or may not have
 * run. The page says so where the person is, keeps focus there, and offers no second Approve
 * (button, mobile dock or the A shortcut). It never retries by itself. A refusal Core did answer
 * stays a refusal. Runs on the desktop and phone projects.
 */
const ID = "apr_01hq9d4k2m"
const APPROVE = `POST /api/approvals/${ID}/approve`
const HARNESS_NOISE =
  /net::ERR_BLOCKED_BY_CLIENT|Download the React DevTools|\[Fast Refresh\]|webpack-hmr|Failed to load resource|Encountered a script tag while rendering React component/

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`))
  page.on("console", (m) => m.type() === "error" && !HARNESS_NOISE.test(m.text()) && errors.push(m.text()))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("**/_vercel/**", (route) => route.fulfill({ status: 200, contentType: "text/javascript", body: "" }))
  await installOverrides(page, overrides)
  await page.goto(`/e2e/shots/approvals?id=${ID}`)
  await expect(page.getByRole("heading", { level: 2, name: "Create HubSpot contact for Priya Raman" })).toBeVisible()
  return errors
}

/** The Approve control the person can reach at this size: the detail pane, or the phone's action dock. */
const approveButtons = (page: Page) => page.locator('[data-review-cta="approve"]:visible')

test.describe("Approvals: an unconfirmed Approve", () => {
  test("no answer from Core: announced in place, focus kept, no second Approve, no retry", async ({ page }, info) => {
    const errors = await open(page, { ...persona.smbOwner, [APPROVE]: { status: 504, body: { detail: "Upstream timed out" } } })
    const approve = approveButtons(page).last()
    await approve.focus()
    await page.keyboard.press("Enter")
    await expect.poll(() => calls(page, APPROVE)).toBe(1)
    await expect(page.getByText("Working...")).toHaveCount(0)

    // No Approve is offered again for this request, by button or by shortcut.
    for (const b of await approveButtons(page).all()) await expect(b, "Approve offered again after an unconfirmed submission").toBeDisabled()
    await expect(page.getByTestId("approval-mobile-actions")).toHaveCount(0)
    const notice = page.getByRole("status").filter({ hasText: "didn't get an answer" })
    await expect(notice).toBeVisible()
    await expect(notice).toContainText("may or may not have gone through")
    await expect(notice).toBeFocused()
    // The person's role did not change: the page must not say they lack it.
    await expect(page.getByText("Only workspace admins can decide this request.")).toHaveCount(0)
    await page.keyboard.press("a")
    await page.waitForTimeout(400)
    expect(await calls(page, APPROVE)).toBe(1)
    // The request is still listed as waiting: nothing claims it ran or failed.
    await expect(page.locator(".dq-card .gv-pill", { hasText: "Decision pending" })).toBeVisible()
    const { scrollWidth, innerWidth } = await noHorizontalOverflow(page)
    expect(scrollWidth).toBeLessThanOrEqual(innerWidth + 1)
    await page.screenshot({ path: `e2e/front-journey/results/${info.project.name}-approval-unconfirmed.png` })
    expect(errors).toEqual([])
  })

  for (const [label, action, key] of [["Approve", APPROVE, "a"], ["the page's own refresh", "/api/approvals", ""]] as const) {
    test(`access removed, found by ${label}: says so, holds focus, and shows nothing from that workspace`, async ({ page }) => {
      const refused = { status: 403, body: { detail: "User is not a member of the requested organization" } }
      const errors = await open(page, { ...persona.smbOwner, ...(key ? { [action]: refused } : {}) })
      if (key) await page.keyboard.press(key)
      else {
        await setReplies(page, { "/api/approvals": refused })
        await page.getByRole("button", { name: "Refresh", exact: true }).click()
      }
      const lost = page.getByRole("alert").filter({ hasText: "Ask a workspace owner to add you again" })
      await expect(lost).toBeFocused()
      await expect(page.getByText("Priya Raman")).toHaveCount(0)
      await expect(page.getByRole("button", { name: /^(Approve|Reject)/ })).toHaveCount(0)
      expect(errors).toEqual([])
    })
  }

  test("Core recorded the approval but held the run: its reason is shown, not 'approved' or 'still needs approval'", async ({ page }) => {
    // Core 6d0351a: an Objective run's atomic claim can keep the run pending after the approval is recorded.
    const reason = "The Objective changed after this run was opened; its approvals no longer apply."
    const errors = await open(page, {
      ...persona.smbOwner,
      [APPROVE]: { status: 200, body: {
        run_id: ID, status: "pending_approval", approval_status: "pending_approval", message: "Approval recorded",
        reason: { code: "objective_revision_changed", message: reason },
      } },
    })
    await approveButtons(page).last().click()
    await expect.poll(() => calls(page, APPROVE)).toBe(1)
    await expect(page.getByText("Approval recorded, run not started", { exact: true })).toBeVisible()
    await expect(page.getByText(reason, { exact: true })).toBeVisible()
    await expect(page.getByText(/still needs approval/)).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("control: a refusal Core answered stays a refusal and is not called unconfirmed", async ({ page }) => {
    const errors = await open(page, { ...persona.smbOwner, [APPROVE]: { status: 403, body: { detail: "You can't approve this request" } } })
    await approveButtons(page).last().click()
    await expect(page.getByText("You can't approve this request")).toBeVisible()
    await expect(page.getByRole("status").filter({ hasText: "didn't get an answer" })).toHaveCount(0)
    await page.waitForTimeout(400)
    expect(await calls(page, APPROVE)).toBe(1)
    expect(errors).toEqual([])
  })

  test("someone who can't approve is told who decides, beside Reject and what would change, with no Approve", async ({ page }, info) => {
    await open(page, { ...persona.smbOwner })
    const request = await page.evaluate(async () => {
      const body = await (await fetch("/api/approvals")).json()
      return { ...body.approvals[0], viewer_can_approve: false, viewerCanApprove: false }
    })
    const errors = await open(page, { ...persona.smbOwner, "GET /api/approvals": { status: 200, body: { approvals: [request] } } })
    await expect(approveButtons(page)).toHaveCount(0)
    await expect(page.getByText("Waiting for someone else to approve").locator("visible=true").first()).toBeVisible()
    await expect(page.getByText(/waiting on you/i)).toHaveCount(0)
    const dock = page.getByTestId("approval-mobile-actions")
    if (info.project.name.startsWith("mobile")) {
      await expect(dock).toContainText("Waiting for someone else to approve")
      await expect(dock).toContainText("If approved")
      await expect(dock.getByRole("button", { name: "Full details" })).toBeVisible()
      await expect(dock.getByRole("button", { name: "Reject" })).toBeVisible()
    }
    expect(errors).toEqual([])
  })

  test("on a phone, a request with more to read asks for that before Approve, and reading it decides nothing", async ({ page }, info) => {
    await open(page, { ...persona.smbOwner })
    const base = await page.evaluate(async () => (await (await fetch("/api/approvals")).json()).approvals[0])
    const write = (id: number, args = {}) => ({ text: `Update ticket ${id}`, app: "freshservice", access: "write", action: "freshservice.tickets.update", arguments: { ticket_id: id, ...args } })
    const request = { ...base, gate_type: "execute", viewer_can_approve: true, viewerCanApprove: true, steps: [write(4242, { priority: "High" }), write(4243, { responder: null })] }
    const list = (r: unknown) => ({ "GET /api/approvals": { status: 200, body: { approvals: [r] } } })
    const errors = await open(page, { ...persona.smbOwner, ...list(request) })
    const heading = page.locator("#approval-details")
    const review = page.locator('[data-review-cta="review"]:visible')
    const plan = page.locator(".dq-plan")
    if (!info.project.name.startsWith("mobile")) {
      await expect(approveButtons(page)).toHaveCount(1)
      await expect(review).toHaveCount(0)
      // Every change is listed above Approve, not only below it.
      const summary = page.locator("[data-change-summary]")
      for (const text of ["4242", "Priority: High", "4243", "Responder: (empty)"]) await expect(summary).toContainText(text)
      expect((await summary.boundingBox())!.y).toBeLessThan((await approveButtons(page).boundingBox())!.y)
      await expect(plan).toContainText("4243")
      await expect(plan).toContainText("Responder: (empty)")
      expect(errors).toEqual([])
      return
    }
    for (const width of [412, 360, 320]) {
      await page.setViewportSize({ width, height: 700 })
      await expect(review).toHaveText("Review all 2 changes")
      await expect(approveButtons(page)).toHaveCount(0)
      await expect(page.getByRole("button", { name: "Reject" }).locator("visible=true").last()).toBeInViewport({ ratio: 1 })
      await expect(review).toBeInViewport({ ratio: 1 })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
      // The A key follows the same rule; the next pass uses the button.
      if (width === 412) {
        // Held down: the repeats must not go on to approve.
        for (let i = 0; i < 4; i++) await page.keyboard.down("a")
        await page.keyboard.up("a")
      } else {
        // A double tap: the second lands where Approve appears.
        const { x, y, width: w, height: h } = (await review.boundingBox())!
        await page.mouse.dblclick(x + w / 2, y + h / 2)
      }
      await expect(heading).toBeFocused()
      await expect(heading).toBeInViewport()
      for (const text of ["4242", "Priority: High", "4243", "Responder: (empty)"]) await expect(plan).toContainText(text)
      expect(await calls(page, APPROVE)).toBe(0)
      await expect(approveButtons(page).last()).toBeInViewport({ ratio: 1 })
      await expect(approveButtons(page).last()).toBeEnabled()
      expect(await calls(page, APPROVE)).toBe(0)
      // Coming back shows the same waiting request, to be read again.
      await page.reload()
      await expect(page.getByText("You can decide this").locator("visible=true").first()).toBeVisible()
    }
    await review.click()
    // An edited request is read again.
    await setReplies(page, list({ ...request, steps: [write(4242, { priority: "Low" }), write(4243, { responder: null })] }))
    await page.getByRole("button", { name: /refresh/i }).first().click()
    await expect(review).toHaveText("Review all 2 changes")
    await expect(approveButtons(page)).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("after rejecting one request, another person deciding the next isn't told as 'nothing was decided'", async ({ page }) => {
    const REJECT = `POST /api/approvals/${ID}/reject`
    const errors = await open(page, { ...persona.smbOwner, [REJECT]: { status: 200, body: { status: "rejected" } } })
    const all = await page.evaluate(async () => (await (await fetch("/api/approvals")).json()).approvals)
    const next = all.filter((a: { id: string }) => a.id !== ID)
    expect(next.length).toBeGreaterThan(1)
    await page.locator("button:visible", { hasText: /^Reject/ }).last().click()
    await page.getByRole("alertdialog").getByRole("textbox").fill("Wrong ticket")
    await setReplies(page, { "GET /api/approvals": { status: 200, body: { approvals: next } } })
    await page.getByRole("alertdialog").getByRole("button", { name: "Reject" }).click()
    await expect(page.getByText("Nothing ran. Your reason is saved.")).toBeVisible()
    const shown = await page.locator('[data-review-surface="approvals-inspect"] h2').first().innerText()
    // Whichever request is on screen now, someone else decides it.
    await setReplies(page, { "GET /api/approvals": { status: 200, body: { approvals: [] } } })
    await page.getByRole("button", { name: /refresh/i }).first().click()
    await expect(page.getByText("It was decided or moved while you had it open."), shown).toBeVisible()
    await expect(page.getByText("Nothing was decided on this page.")).toHaveCount(0)
    expect(errors).toEqual([])
  })
})
