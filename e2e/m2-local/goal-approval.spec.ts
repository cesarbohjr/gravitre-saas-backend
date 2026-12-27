import fs from "node:fs"
import { expect, test, type Page } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

// Driven by scripts/ci/m2/journey.py. "approve": the reviewer signs in and approves the one waiting
// action, once. The server is killed while this request is open, so any answer (or none) is recorded,
// not asserted. "waiting": the same pages before the decision, for both people. "readback": what the run and Goal pages show the reviewer and the requester afterwards.
// "reject": the requester is offered no way to approve their own run, then the reviewer rejects it. "rejected": both people read it back.
// "outcome": what the run and Goal pages say to both people, and what Chat answers the requester, once the run has ended.
// "member": the reviewer keeps the run, Goal and Chat pages open while the journey removes them or makes them a viewer (or, in the
// control, doesn't), then uses those same pages. What they show is recorded; the journey decides what is right.
type Person = { email: string; password: string }
type Input = {
  phase: "approve" | "waiting" | "readback" | "reject" | "rejected" | "member" | "outcome"; run: string; goal: string; org: string; orgName: string; statement: string
  change: "removed" | "viewer" | "none"; ask: string; start: string; out: string; reviewer: Person; requester: Person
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

const text = async (page: Page) => ({
  main: (await page.locator("body").innerText()).slice(0, 6000), approveButtons: await approve(page).count(), url: new URL(page.url()).pathname,
})

/** Send one Chat message and record the HTTP answer and what the page then says. */
async function say(page: Page, words: string) {
  const composer = page.getByRole("textbox", { name: "Message Gravitre" })
  await composer.click()
  await composer.fill(words)
  await expect(composer).toHaveValue(words)
  const answered = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/chat" && r.request().method() === "POST", { timeout: 90_000 })
  await page.keyboard.press("Enter")
  const answer = await answered
  // The reply is streamed into the page: it is complete once the page has said the same thing for three seconds.
  let shown = ""
  for (let quiet = 0, tries = 0; quiet < 3 && tries < 60; tries++) {
    await page.waitForTimeout(1_000)
    const now = await page.locator("body").innerText()
    quiet = now === shown ? quiet + 1 : 0
    shown = now
  }
  return { status: answer.status(), body: answer.ok() ? "" : (await answer.text()).slice(0, 400), shown: shown.slice(0, 8000) }
}

/** Chat as someone opens it from an agent's page. General Chat runs in Fast mode, which has no Goal tools. */
async function openChat(page: Page) {
  await page.goto("/home")
  await page.getByRole("link", { name: /Msp Service Coordinator/i }).first().click({ timeout: 180_000 })
  await page.getByRole("button", { name: "Chat with agent" }).click({ timeout: 180_000 })
  await expect(page.getByRole("textbox", { name: "Message Gravitre" })).toBeEditable({ timeout: 180_000 })
  await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
}

test("use pages that were open before access changed", async ({ browser }) => {
  test.skip(input.phase !== "member")
  test.setTimeout(900_000)
  // Chat has its own signed-in session: once one tab is refused, the app moves every tab of that browser off the workspace.
  const [context, chatContext] = [await browser.newContext(), await browser.newContext()]
  for (const c of [context, chatContext]) c.setDefaultTimeout(60_000)
  const [run, goal, chat] = [await context.newPage(), await context.newPage(), await chatContext.newPage()]
  await signIn(run, input.reviewer)
  await run.goto(`/runs/${input.run}`)
  await expect(approve(run)).toBeEnabled({ timeout: 180_000 })
  await goal.goto(`/goals/${input.goal}`)
  await expect(goal.getByRole("heading", { level: 1, name: input.statement })).toBeVisible({ timeout: 180_000 })
  await signIn(chat, input.reviewer)
  await openChat(chat)
  const seen: Record<string, unknown> = { chatBefore: await say(chat, input.ask) }
  // The run page rereads the run every few seconds and would drop the button by itself. Hold those reads, so the click
  // is the one a person makes on a page that hasn't caught up yet.
  let caughtUp = () => {}
  const clicked = new Promise<void>((resolve) => { caughtUp = resolve })
  await run.route((url) => url.pathname.startsWith(`/api/runs/${input.run}`), async (route) => { await clicked; await route.continue() })
  // Chat's own background reads would likewise move it off the workspace before anyone types. Hold them until it has sent.
  let sent = () => {}
  const chatSent = new Promise<void>((resolve) => { sent = resolve })
  await chat.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    if (route.request().method() === "GET") await chatSent
    await route.continue()
  })
  chat.on("response", (r) => { if (new URL(r.url()).pathname === "/api/chat") sent() })
  fs.writeFileSync(input.out.replace(/json$/, "ready"), "ready")
  await expect.poll(() => fs.existsSync(input.out.replace(/json$/, "go")), { timeout: 420_000, intervals: [250] }).toBe(true)

  const posts: { status: number; body: string }[] = []
  run.on("response", async (r) => {
    if (r.request().method() === "POST" && /\/(approve|resume)$/.test(new URL(r.url()).pathname))
      posts.push({ status: r.status(), body: (await r.text()).slice(0, 400) })
  })
  await run.bringToFront()
  await approve(run).click({ timeout: 15_000 })
  await expect.poll(() => posts.length, { timeout: 90_000 }).toBeGreaterThan(0)
  caughtUp()
  await run.waitForTimeout(1_500)
  seen.approve = { posts, shown: (await text(run)).main }
  // Without a reload, the page that was refused stops showing what it had already loaded.
  if (input.change === "removed") {
    await expect(run.getByText("SLA Rescue")).toHaveCount(0, { timeout: 8_000 }).catch(() => undefined)
    seen.runRefused = await text(run)
  }
  write(seen)

  await chat.bringToFront()
  seen.chat = await say(chat, input.change === "none" ? input.ask : input.start)
  write(seen)

  // The open Goal page refreshes itself (as it does each minute and on focus), then is reloaded.
  await goal.bringToFront()
  const read = goal.waitForResponse((r) => r.url().includes(`/${input.goal}/progress`), { timeout: 20_000 })
    .catch(() => undefined) // With no workspace left, the page has nothing to ask for.
  await goal.evaluate(() => { window.dispatchEvent(new Event("focus")); document.dispatchEvent(new Event("visibilitychange")) })
  await read
  await goal.waitForTimeout(3_000)
  seen.goalRefreshed = await text(goal)
  for (const [name, page] of [["goalReloaded", goal], ["runReloaded", run]] as const) {
    await page.reload()
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    await page.waitForTimeout(2_000)
    seen[name] = await text(page)
  }
  write(seen)
  await context.close()
  await chatContext.close()
  if (input.change !== "removed") return

  const later = await browser.newContext()
  later.setDefaultTimeout(60_000)
  const page = await later.newPage()
  await signIn(page, input.reviewer)
  const fresh: Record<string, unknown> = {}
  for (const [name, path] of [["run", `/runs/${input.run}`], ["goal", `/goals/${input.goal}`]] as const) {
    await setSelectedOrg(page, input.org, input.orgName)
    await page.goto(path)
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    await page.waitForTimeout(2_000)
    fresh[name] = await text(page)
  }
  // No workspace is left to open Chat from, so the journey sends the Chat message on a new sign-in itself.
  seen.fresh = fresh
  write(seen)
  await later.close()
})

test("read the ended run on the run, Goal and Chat pages", async ({ browser }) => {
  test.skip(input.phase !== "outcome")
  test.setTimeout(600_000)
  const seen: Record<string, unknown> = {}
  for (const role of ["reviewer", "requester"] as const) {
    const context = await browser.newContext()
    context.setDefaultTimeout(60_000)
    const page = await context.newPage()
    await signIn(page, input[role])
    const shown: Record<string, unknown> = {}
    await page.goto(`/goals/${input.goal}`)
    await expect(page.getByRole("list", { name: "What happened with this run" }).first()).toBeVisible({ timeout: 180_000 })
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    shown.goal = (await page.locator("main").innerText()).slice(0, 6000)
    await page.goto(`/runs/${input.run}`)
    await expect(page.locator("main")).toContainText("SLA Rescue", { timeout: 180_000 })
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    await page.waitForTimeout(2_000)
    shown.run = (await page.locator("main").innerText()).slice(0, 6000)
    shown.approveButtons = await approve(page).count()
    if (role === "requester") {
      await openChat(page)
      shown.chat = await say(page, input.ask)
    }
    seen[role] = shown
    write(seen)
    await context.close()
  }
})
