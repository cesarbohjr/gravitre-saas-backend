import fs from "node:fs"
import { expect, test, type Page } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

// Driven by scripts/ci/m2/journey.py. "approve": the reviewer signs in and approves the one waiting
// action, once. The server is killed while this request is open, so any answer (or none) is recorded,
// not asserted. "waiting": the same pages before the decision, for both people. "readback": what the run and Goal pages show the reviewer and the requester afterwards.
type Person = { email: string; password: string }
type Input = {
  phase: "approve" | "waiting" | "readback"; run: string; goal: string; org: string; orgName: string; statement: string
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
