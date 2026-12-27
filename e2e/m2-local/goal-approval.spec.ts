import fs from "node:fs"
import { expect, test, type Page } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

// Driven by scripts/ci/m2/journey.py. "approve": the reviewer signs in and approves the one waiting
// action, once. The server is killed while this request is open, so any answer (or none) is recorded,
// not asserted. "waiting": the same pages before the decision, for both people. "readback": what the run and Goal pages show the reviewer and the requester afterwards.
// "reject": the requester is offered no way to approve their own run, then the reviewer rejects it. "rejected": both people read it back.
type Person = { email: string; password: string }
type Input = {
  phase: "approve" | "waiting" | "readback" | "reject" | "rejected"; run: string; goal: string; org: string; orgName: string; statement: string
  out: string; reviewer: Person; requester: Person
}
const input = JSON.parse(fs.readFileSync(process.env.M2_BROWSER ?? "", "utf-8")) as Input
const write = (value: unknown) => fs.writeFileSync(input.out, JSON.stringify(value, null, 2))
const approve = (page: Page) => page.getByRole("button", { name: "Approve and continue" })

async function signIn(page: Page, who: Person) {
  await loginWithPassword(page, who.email, who.password)
  await setSelectedOrg(page, input.org, input.orgName)
  await page.waitForFunction(() => Boolean(window.__gravitreApiFetch))
}

test("approve the waiting action", async ({ page }) => {
  test.skip(input.phase !== "approve")
  await signIn(page, input.reviewer)
  await page.goto(`/runs/${input.run}`)
  await expect(approve(page)).toBeEnabled({ timeout: 180_000 })
  const shown = await page.locator("main").innerText()
  let posts = 0
  page.on("request", (r) => { if (r.method() === "POST" && /\/(approve|resume)$/.test(new URL(r.url()).pathname)) posts++ })
  const settled = page.waitForEvent("requestfinished", { predicate: (r) => /\/(approve|resume)$/.test(new URL(r.url()).pathname) })
    .then(async (r) => (await r.response())?.status() ?? null)
  const failed = page.waitForEvent("requestfailed", { predicate: (r) => /\/(approve|resume)$/.test(new URL(r.url()).pathname) })
    .then((r) => r.failure()?.errorText ?? "failed")
  await approve(page).click()
  const answer = await Promise.race([settled, failed])
  await page.waitForTimeout(1_000)
  write({ clicks: 1, posts, answer, shownBefore: shown.slice(0, 3000), shownAfter: (await page.locator("main").innerText()).slice(0, 3000) })
  expect(posts).toBe(1)
})

/** Press one decision on the run page and record every decision request it sends, with Core's answer. */
async function decide(page: Page, button: "Reject") {
  const sent: { path: string; status: number; body: string }[] = []
  page.on("response", async (r) => {
    const path = new URL(r.url()).pathname
    if (r.request().method() === "POST" && /\/(approve|reject|resume)$/.test(path)) sent.push({ path, status: r.status(), body: (await r.text()).slice(0, 600) })
  })
  await page.goto(`/runs/${input.run}`)
  const control = page.getByRole("button", { name: button, exact: true })
  await expect(page.locator("main")).toContainText("Waiting for approval", { timeout: 180_000 })
  await expect(control).toBeEnabled({ timeout: 60_000 })
  await control.click()
  await expect.poll(() => sent.length, { timeout: 60_000 }).toBeGreaterThan(0)
  await page.waitForTimeout(1_500)
  return { sent, shown: (await page.locator("body").innerText()).slice(0, 6000) }
}

test("the requester cannot approve their own run, then the reviewer rejects it", async ({ browser }) => {
  test.skip(input.phase !== "reject")
  const own = await browser.newContext()
  const mine = await own.newPage()
  await signIn(mine, input.requester)
  await mine.goto(`/runs/${input.run}`)
  await expect(mine.locator("main")).toContainText("Waiting for approval", { timeout: 180_000 })
  await expect(mine.getByRole("button", { name: "Reject", exact: true })).toBeEnabled({ timeout: 60_000 })
  const self = { approveButtons: await approve(mine).count(), shown: (await mine.locator("main").innerText()).slice(0, 3000) }
  write({ self })
  await own.close()
  const context = await browser.newContext()
  const page = await context.newPage()
  await signIn(page, input.reviewer)
  write({ self, reject: await decide(page, "Reject") })
  await context.close()
})

test("run and Goal pages show the run rejected", async ({ browser }) => {
  test.skip(input.phase !== "rejected")
  const seen: Record<string, { run: string; goal: string; decisionButtons: number; goalLinksRun: boolean }> = {}
  for (const role of ["reviewer", "requester"] as const) {
    const context = await browser.newContext()
    const page = await context.newPage()
    await signIn(page, input[role])
    await page.goto(`/goals/${input.goal}`)
    await expect(page.getByRole("heading", { level: 1, name: input.statement })).toBeVisible({ timeout: 180_000 })
    await expect(page.getByRole("list", { name: "What happened with this run" })).toHaveCount(1, { timeout: 60_000 })
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    const goal = await page.locator("main").innerText()
    const goalLinksRun = (await page.locator(`a[href*="${input.run}"]`).count()) > 0
    await page.goto(`/runs/${input.run}`)
    await expect(page.locator("main")).toContainText(/cancelled|rejected|not approved/i, { timeout: 180_000 })
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    const decisionButtons = (await approve(page).count()) + (await page.getByRole("button", { name: "Reject", exact: true }).count())
      + (await page.getByRole("button", { name: "Run again", exact: true }).count())
    seen[role] = { run: (await page.locator("main").innerText()).slice(0, 5000), goal: goal.slice(0, 6000), decisionButtons, goalLinksRun }
    write({ seen })
    await context.close()
  }
})

test("run and Goal pages show the run waiting", async ({ browser }) => {
  test.skip(input.phase !== "waiting")
  const seen: Record<string, { run: string; goal: string; goalLinksRun: boolean }> = {}
  for (const role of ["reviewer", "requester"] as const) {
    const context = await browser.newContext()
    const page = await context.newPage()
    await signIn(page, input[role])
    await page.goto(`/runs/${input.run}`)
    await expect(page.locator("main")).toContainText("Waiting for approval", { timeout: 180_000 })
    if (role === "reviewer") await expect(approve(page)).toBeEnabled({ timeout: 60_000 })
    const run = await page.locator("main").innerText()
    await page.goto(`/goals/${input.goal}`)
    await expect(page.getByRole("heading", { level: 1, name: input.statement })).toBeVisible({ timeout: 180_000 })
    await expect(page.getByRole("list", { name: "What happened with this run" })).toHaveCount(1, { timeout: 60_000 })
    await page.waitForLoadState("networkidle").catch(() => undefined)
    const goal = await page.locator("main").innerText()
    const goalLinksRun = (await page.locator(`a[href*="${input.run}"]`).count()) > 0
    seen[role] = { run: run.slice(0, 3000), goal: goal.slice(0, 6000), goalLinksRun }
    write({ agrees: false, seen })
    await context.close()
  }
  const agrees = Object.values(seen).every((s) => s.goalLinksRun && /Decision\s+Waiting/i.test(s.goal)
    && !/Run finished|Decision\s+Approved/i.test(s.goal))
  write({ agrees, seen })
})

test("run and Goal pages show the final state", async ({ browser }) => {
  test.skip(input.phase !== "readback")
  const seen: Record<string, { run: string; goal: string; approveButtons: number; goalLinksRun: boolean }> = {}
  for (const role of ["reviewer", "requester"] as const) {
    const context = await browser.newContext()
    const page = await context.newPage()
    await signIn(page, input[role])
    await page.goto(`/runs/${input.run}`)
    await expect(page.getByRole("region", { name: "Core outcome projection" })).toBeVisible({ timeout: 180_000 })
    const approveButtons = await approve(page).count()
    const run = await page.locator("main").innerText()
    await page.goto(`/goals/${input.goal}`)
    await expect(page.getByRole("heading", { level: 1, name: input.statement })).toBeVisible({ timeout: 180_000 })
    await expect(page.getByRole("list", { name: "What happened with this run" })).toHaveCount(1, { timeout: 60_000 })
    await page.waitForLoadState("networkidle").catch(() => undefined)
    const goal = await page.locator("main").innerText()
    const goalLinksRun = (await page.locator(`a[href*="${input.run}"]`).count()) > 0
    seen[role] = { run: run.slice(0, 5000), goal: goal.slice(0, 6000), approveButtons, goalLinksRun }
    write({ agrees: false, seen })
    await context.close()
  }
  // The Goal page links this one run, says it finished and was approved, and nothing is left to approve.
  const agrees = Object.values(seen).every((s) => s.approveButtons === 0 && s.goalLinksRun
    && s.goal.includes(input.statement) && /Run finished/.test(s.goal) && /Decision\s+Approved/i.test(s.goal))
  write({ agrees, seen })
})
