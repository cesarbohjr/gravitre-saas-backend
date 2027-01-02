import fs from "node:fs"
import { expect, test, type Page } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

// Driven by scripts/ci/m2/journey.py. "approve": the reviewer signs in and approves the one waiting
// action, once. The server is killed while this request is open, so any answer (or none) is recorded,
// not asserted. "waiting": the same pages before the decision, for both people. "readback": what the run and Goal pages show the reviewer and the requester afterwards.
// "reject": the requester is offered no way to approve their own run, then the reviewer rejects it. "rejected": both people read it back.
// "outcome": what the run and Goal pages say to both people, and what Chat answers the requester, once the run has ended.
// "cancel": the requester cancels the run on its page.
// "run": what the run page says to both people, and what Chat answers the requester about their workflow. "retry": the administrator
// retries the step that failed, once; the requester owns the workspace, so it is offered to them too.
// "outsider": a stranger, and the reviewer working in another workspace, open the Goal, run and approval pages by their addresses.
// "customer": the workspace owner connects the service desk, sets a goal, reviews the options, chooses the ticket and starts the
// plan, all on the website.
// "member": the reviewer keeps the run, Goal and Chat pages open while the journey removes them or makes them a viewer (or, in the
// control, doesn't), then uses those same pages. What they show is recorded; the journey decides what is right.
// "cited": a member asks Chat, opens the answer's sources and clicks the document. What opens is recorded.
// "briefing": the owner has the business read, follows it, opens the briefing and takes its advice to the goal form; a member is told who it is for.
// "advice": the owner makes the briefing's advice on late orders a goal, then asks for the first order's earlier date. "counted": what the goal's page says to them
// and to another member.
type Person = { email: string; password: string }
type Input = {
  phase: "approve" | "waiting" | "readback" | "reject" | "rejected" | "member" | "outcome" | "cancel" | "run" | "retry" | "outsider" | "customer" | "cited" | "briefing" | "advice" | "counted"; run: string; goal: string; org: string; orgName: string; statement: string
  change: "removed" | "viewer" | "none"; ask: string; source?: string; scope?: string | null; start: string; out: string; reviewer: Person; requester: Person
  useful?: string; provider?: string; outsider?: Person; ownGoal?: string; ownOrg?: { id: string; name: string }; otherOrg?: { id: string; name: string }
}
const input = JSON.parse(fs.readFileSync(process.env.M2_BROWSER ?? "", "utf-8")) as Input
const write = (value: unknown) => fs.writeFileSync(input.out, JSON.stringify(value, null, 2))
const approve = (page: Page) => page.getByRole("button", { name: "Approve and continue" })

async function signIn(page: Page, who: Person, org = { id: input.org, name: input.orgName }) {
  await loginWithPassword(page, who.email, who.password)
  await setSelectedOrg(page, org.id, org.name)
  await page.waitForFunction(() => Boolean(window.__gravitreApiFetch))
}

const SILENCE = "the click sent nothing, or nothing answered"

test("approve the waiting action", async ({ page }) => {
  test.skip(input.phase !== "approve")
  await signIn(page, input.reviewer)
  await page.goto(`/runs/${input.run}`)
  await expect(approve(page)).toBeEnabled({ timeout: 180_000 })
  const shown = await page.getByRole("main").innerText()
  let posts = 0
  page.on("request", (r) => { if (r.method() === "POST" && /\/(approve|resume)$/.test(new URL(r.url()).pathname)) posts++ })
  const settled = page.waitForEvent("requestfinished", { predicate: (r) => /\/(approve|resume)$/.test(new URL(r.url()).pathname) })
    .then(async (r) => (await r.response())?.status() ?? null)
  const failed = page.waitForEvent("requestfailed", { predicate: (r) => /\/(approve|resume)$/.test(new URL(r.url()).pathname) })
    .then((r) => r.failure()?.errorText ?? "failed")
  await approve(page).click()
  const silence = page.waitForTimeout(90_000).then(() => SILENCE)
  // What this open page calls the run until the approval is answered, without being reloaded.
  const called: string[] = []
  let answered = false
  const watching = (async () => {
    while (!answered) {
      const now = await page.getByRole("main").innerText().catch(() => "")
      for (const word of ["Running now", "Gravitre is waiting for the connected app to answer", "Gravitre is checking the result in the connected app"]) if (now.includes(word) && !called.includes(word)) called.push(word)
      await page.waitForTimeout(250)
    }
  })()
  const answer = await Promise.race([settled, failed, silence])
  answered = true
  await watching
  await page.waitForTimeout(1_000)
  write({ clicks: 1, posts, answer, called, shownBefore: shown.slice(0, 3000), shownAfter: (await page.getByRole("main").innerText()).slice(0, 3000) })
  expect(posts).toBe(1)
  expect(answer).not.toBe(SILENCE)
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
  await expect(page.getByRole("main")).toContainText("Waiting for approval", { timeout: 180_000 })
  await expect(control).toBeEnabled({ timeout: 60_000 })
  await control.click()
  if (button === "Reject") {
    const dialog = page.getByRole("alertdialog")
    await dialog.getByLabel("Reason for rejecting").fill("Not the right change for this ticket.")
    await dialog.getByRole("button", { name: "Reject", exact: true }).click()
  }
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
  await expect(mine.getByRole("main")).toContainText("Waiting for approval", { timeout: 180_000 })
  await expect(mine.getByRole("button", { name: "Reject", exact: true })).toBeEnabled({ timeout: 60_000 })
  const self = { approveButtons: await approve(mine).count(), shown: (await mine.getByRole("main").innerText()).slice(0, 3000) }
  write({ self })
  await own.close()
  const context = await browser.newContext()
  const page = await context.newPage()
  await signIn(page, input.reviewer)
  write({ self, reject: await decide(page, "Reject") })
  await context.close()
})

test("the requester cancels the run", async ({ page }) => {
  test.skip(input.phase !== "cancel")
  await signIn(page, input.requester)
  const sent: number[] = []
  page.on("response", (r) => { if (r.request().method() === "POST" && new URL(r.url()).pathname === "/api/agent-interrupts") sent.push(r.status()) })
  await page.goto(`/runs/${input.run}`)
  const control = page.getByRole("button", { name: "Cancel run", exact: true })
  await expect(control).toBeEnabled({ timeout: 180_000 })
  await control.click()
  await expect.poll(() => sent.length, { timeout: 60_000 }).toBeGreaterThan(0)
  await page.waitForTimeout(3_000)
  write({ sent, shown: (await page.locator("body").innerText()).slice(0, 6000) })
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
    const goal = await page.getByRole("main").innerText()
    const goalLinksRun = (await page.locator(`a[href*="${input.run}"]`).count()) > 0
    await page.goto(`/runs/${input.run}`)
    await expect(page.getByRole("main")).toContainText(/cancelled|rejected|not approved/i, { timeout: 180_000 })
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    const decisionButtons = (await approve(page).count()) + (await page.getByRole("button", { name: "Reject", exact: true }).count())
      + (await page.getByRole("button", { name: "Run again", exact: true }).count())
    seen[role] = { run: (await page.getByRole("main").innerText()).slice(0, 5000), goal: goal.slice(0, 6000), decisionButtons, goalLinksRun }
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
    await expect(page.getByRole("main")).toContainText("Waiting for approval", { timeout: 180_000 })
    if (role === "reviewer") await expect(approve(page)).toBeEnabled({ timeout: 60_000 })
    const run = await page.getByRole("main").innerText()
    await page.goto(`/goals/${input.goal}`)
    await expect(page.getByRole("heading", { level: 1, name: input.statement })).toBeVisible({ timeout: 180_000 })
    await expect(page.getByRole("list", { name: "What happened with this run" })).toHaveCount(1, { timeout: 60_000 })
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    const goal = await page.getByRole("main").innerText()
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
    await expect(page.getByRole("region", { name: "What the run reported" })).toBeVisible({ timeout: 180_000 })
    const approveButtons = await approve(page).count()
    const run = await page.getByRole("main").innerText()
    await page.goto(`/goals/${input.goal}`)
    await expect(page.getByRole("heading", { level: 1, name: input.statement })).toBeVisible({ timeout: 180_000 })
    await expect(page.getByRole("list", { name: "What happened with this run" })).toHaveCount(1, { timeout: 60_000 })
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    const goal = await page.getByRole("main").innerText()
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
  const agent = page.getByRole("link", { name: /Msp Service Coordinator/i }).first()
  const all = page.getByRole("link", { name: /^All \d+ agents/ }) // Home names only the first few.
  await expect(agent.or(all).first()).toBeVisible({ timeout: 180_000 })
  if (!(await agent.isVisible())) await all.click()
  await agent.click({ timeout: 180_000 })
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
    shown.goal = (await page.getByRole("main").innerText()).slice(0, 6000)
    await page.goto(`/runs/${input.run}`)
    await expect(page.getByRole("main")).toHaveCount(1) // While the page streams in, a hidden copy can exist for a moment.
    await expect(page.getByRole("main")).toContainText("SLA Rescue", { timeout: 180_000 })
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    await page.waitForTimeout(2_000)
    shown.run = (await page.getByRole("main").innerText()).slice(0, 6000)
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

test("open the passage an answer came from", async ({ page }) => {
  test.skip(input.phase !== "cited")
  await signIn(page, input.reviewer)
  await openChat(page)
  // What Chat's own "Internet research" choice adds to the request; the choice is offered only now and then.
  if (input.scope) await page.route("**/api/chat", (r) => r.continue({ postData: JSON.stringify({ ...r.request().postDataJSON(), research_scope: input.scope }) }))
  const said = await say(page, input.ask)
  const name = input.source ?? "Handling manual"
  const sources = page.locator("details", { has: page.locator('[aria-label="Context used for this answer"]') }).last()
  await sources.locator("summary").click({ timeout: 60_000 })
  const list = (await sources.innerText()).slice(0, 2000)
  await sources.getByRole("button", { name }).first().click({ timeout: 60_000 })
  const chat = page.locator("[data-gravitre-ai-shell]")
  const chatWas = await chat.getAttribute("data-gravitre-ai-shell-mode")
  const dialog = page.getByRole("dialog")
  await expect(dialog.locator("blockquote")).toBeVisible()
  await page.waitForTimeout(6_000) // The saved copy of the conversation is loaded a few seconds after the answer.
  await dialog.locator("blockquote").click({ trial: true, timeout: 10_000 }) // Nothing lies over it.
  const shown = { title: await dialog.getByRole("heading").innerText(), passage: await dialog.locator("blockquote").innerText(), where: await dialog.getByText(input.source ? "The passage this answer used" : /^Passage \d+ of \d+/).innerText(), link: await dialog.getByRole("link", { name: "Open page" }).getAttribute("href", { timeout: 1_000 }).catch(() => null) }
  await page.screenshot({ path: input.out.replace(/json$/, "png") })
  await page.keyboard.press("Escape")
  await expect(dialog.locator("blockquote")).toHaveCount(0)
  await expect(page.getByRole("button", { name }).first()).toBeVisible() // The Sources are still open.
  write({ said, list, ...shown, chatWas, chatIs: await chat.getAttribute("data-gravitre-ai-shell-mode") })
})

test("make the advice a goal, then start what it suggests", async ({ page }) => {
  test.skip(input.phase !== "advice")
  await signIn(page, input.requester)
  await page.goto("/intelligence/briefing")
  const main = page.getByRole("main")
  await main.getByRole("button", { name: "Make this a goal" }).first().click({ timeout: 180_000 })
  await expect(page.locator("#goal-objective")).not.toHaveValue("")
  const saved = page.waitForResponse((r) => r.request().method() === "POST" && new URL(r.url()).pathname === "/api/goals")
  await page.getByRole("button", { name: "Save draft" }).click()
  const answer = (await (await saved).json()) as { goal?: { id: string }; id?: string }
  const goal = answer.goal?.id ?? answer.id ?? ""
  await page.goto(`/goals/${goal}`)
  await expect(main).toContainText("Not counted yet", { timeout: 120_000 })
  const shown = (await main.innerText()).slice(0, 4000)
  write({ goal, shown })
  await page.goto("/intelligence/briefing")
  await main.getByRole("button", { name: /^Ask to plan order S1 / }).first().click({ timeout: 180_000 })
  await page.waitForURL(/\/plays\/deliveries_plan_earlier/)
  const started = page.waitForResponse((r) => r.request().method() === "POST" && new URL(r.url()).pathname.endsWith("/plays/deliveries_plan_earlier/runs"))
  await page.getByRole("button", { name: "Run play" }).first().click({ timeout: 120_000 })
  const run = (await (await started).json()) as { workflowRuns: { runId: string }[] }
  write({ goal, shown, run: run.workflowRuns[0].runId })
})

test("what the goal came to", async ({ browser }) => {
  test.skip(input.phase !== "counted")
  const seen: string[] = []
  for (const who of [input.requester, input.reviewer]) {
    const context = await browser.newContext()
    const page = await context.newPage()
    await signIn(page, who)
    await page.goto(`/goals/${input.goal}`)
    await expect(page.locator("#goal-measured-heading")).toBeVisible({ timeout: 180_000 })
    await page.getByText("How this is counted").click()
    seen.push((await page.getByRole("main").innerText()).slice(0, 4000))
    if (!seen[1]) await page.screenshot({ path: input.out.replace(/json$/, "png"), fullPage: true })
    await context.close()
  }
  write({ seen })
})

test("read the business, then act on the briefing", async ({ browser }) => {
  test.skip(input.phase !== "briefing")
  const context = await browser.newContext()
  const page = await context.newPage()
  const asked: number[] = []
  page.on("response", (r) => { if (r.request().method() === "POST" && new URL(r.url()).pathname.endsWith("/overview/sweeps")) asked.push(r.status()) })
  await signIn(page, input.requester)
  await page.goto("/intelligence/briefing")
  const main = page.getByRole("main")
  const again = main.getByRole("button", { name: "Read again" })
  await expect(again).toBeEnabled({ timeout: 180_000 })
  await again.click()
  await expect(main.getByRole("button", { name: "Reading…" })).toBeDisabled()
  await expect(main).toContainText("Reading again")
  const during = await main.innerText()
  await expect(again).toBeEnabled({ timeout: 150_000 })
  await expect(main).not.toContainText("Reading again")
  const briefing = (await main.innerText()).slice(0, 6000)
  await page.screenshot({ path: input.out.replace(/json$/, "png"), fullPage: true })
  // The first thing to do opens the New goal form, filled in, and saves nothing by itself.
  await main.getByRole("button", { name: "Make this a goal" }).first().click()
  await page.waitForURL(/\/goals/)
  await expect(page.locator("#goal-objective")).not.toHaveValue("")
  const goal = await page.getByRole("dialog").locator("textarea, input:not([type=checkbox])").evaluateAll((all) => all.map((e) => (e as HTMLInputElement).value))
  write({ asked, during, briefing, goal, url: page.url() })
  await context.close()
  const other = await browser.newContext()
  const theirs = await other.newPage()
  await signIn(theirs, input.reviewer)
  await theirs.goto("/intelligence/briefing")
  await expect(theirs.getByText("The business briefing is for owners and admins")).toBeVisible({ timeout: 180_000 })
  write({ asked, during, briefing, goal, url: page.url(), member: (await theirs.getByRole("main").innerText()).slice(0, 2000) })
  await other.close()
})

test("read a workflow run on the run and Chat pages", async ({ browser }) => {
  test.skip(input.phase !== "run")
  test.setTimeout(600_000)
  const seen: Record<string, unknown> = {}
  for (const role of ["reviewer", "requester"] as const) {
    const context = await browser.newContext()
    context.setDefaultTimeout(60_000)
    const page = await context.newPage()
    await signIn(page, input[role])
    await page.goto(`/runs/${input.run}`)
    await expect(page.getByRole("main")).toContainText(/of [1-9]\d* steps/, { timeout: 180_000 })
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    await page.waitForTimeout(2_000)
    const shown: Record<string, unknown> = { run: (await page.getByRole("main").innerText()).slice(0, 6000) }
    if (role === "requester") {
      await openChat(page)
      shown.chat = await say(page, input.ask)
    }
    seen[role] = shown
    write(seen)
    await context.close()
  }
})

async function openSteps(page: Page) {
  await expect(page.getByRole("main")).toContainText(/2 steps/, { timeout: 180_000 })
  // Retrying lives with the recorded steps, which start folded.
  await page.locator("summary", { hasText: "Step details" }).click()
  await page.getByRole("button", { name: "Expand all" }).click()
  await page.waitForTimeout(1_000)
}

test("retry the step that failed", async ({ page, browser }) => {
  test.skip(input.phase !== "retry")
  test.setTimeout(600_000)
  const other = await (await browser.newContext()).newPage()
  await signIn(other, input.requester)
  await other.goto(`/runs/${input.run}`)
  await openSteps(other)
  const requesterOffered = await other.getByRole("button", { name: "Retry step" }).count()
  await other.context().close()
  await signIn(page, input.reviewer)
  await page.goto(`/runs/${input.run}`)
  await openSteps(page)
  const retry = page.getByRole("button", { name: "Retry step" })
  const offered = await retry.count()
  if (!offered) write({ offered, shown: (await page.getByRole("main").innerText()).slice(0, 6000) })
  await expect(retry).toHaveCount(1)
  let posts = 0
  page.on("request", (r) => { if (r.method() === "POST" && r.url().includes("/steps/")) posts++ })
  const answered = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/steps/"), { timeout: 120_000 })
  await retry.click()
  const answer = await answered
  await page.waitForTimeout(2_000)
  write({ offered, requesterOffered, posts, status: answer.status(), shown: (await page.getByRole("main").innerText()).slice(0, 6000) })
})

test("the Goal, run and approval pages from another workspace", async ({ browser }) => {
  test.skip(input.phase !== "outsider")
  test.setTimeout(600_000)
  const seen: Record<string, unknown> = {}
  for (const [name, who, org] of [["stranger", input.outsider, input.ownOrg], ["reviewer", input.reviewer, input.otherOrg]] as const) {
    if (!who || !org) throw new Error("The journey names both people")
    const context = await browser.newContext()
    context.setDefaultTimeout(60_000)
    const page = await context.newPage()
    await signIn(page, who, { id: org.id, name: org.name ?? "Workspace" })
    const pages: Record<string, unknown> = {}
    for (const [key, path] of [["goal", `/goals/${input.goal}`], ["run", `/runs/${input.run}`], ["approvals", "/approvals"], ["goals", "/goals"]]) {
      await page.goto(path)
      // Each page is read once it has settled on what it will say, not while it is still loading.
      await page.waitForLoadState("networkidle", { timeout: 15_000 }).catch(() => undefined)
      await page.waitForTimeout(4_000)
      pages[key] = await text(page)
    }
    // Their workspaces have none of the Goal's agents, so this is the workspace's own Chat.
    write({ ...seen, [name]: { pages } })
    await page.goto("/home")
    await page.getByRole("button", { name: /^Ask Gravitre/ }).first().click()
    await expect(page.getByRole("textbox", { name: "Message Gravitre" })).toBeEditable()
    await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined)
    const record: Record<string, unknown> = { pages, chat: await say(page, `Look up goal ${input.goal}`) }
    if (name === "stranger") {
      await page.goto(`/goals/${input.ownGoal}`)
      await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible({ timeout: 60_000 })
      await page.waitForTimeout(3_000)
      record.own = await text(page)
    }
    seen[name] = record
    write(seen)
    await context.close()
  }
})

/**
 * Stands in for the vendor's hosted key-entry window, which a disposable stack can't reach. It is the one page here that
 * isn't the product: it takes the session the product opened, asks for a key, and lets the provider stand-in finish the sign-in
 * with its signed webhook. The key typed here is made up and goes nowhere.
 */
async function hostedKeyEntry(page: Page) {
  await page.route((url) => url.hostname === "connect.nango.dev", async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === "/finish") {
      const answer = await fetch(`${input.provider}/_fixture/authorize`, { method: "POST", headers: { "Content-Type": "application/json" }, body: route.request().postData() })
      return route.fulfill({ status: answer.status, contentType: "application/json", body: await answer.text() })
    }
    return route.fulfill({ contentType: "text/html", body: `<!doctype html><title>Stand-in key entry</title><body style="background:#fff">
      <form><label>API key <input id="key" type="password" required></label><button disabled>Connect</button></form><script>
      let token; const tell = (type, payload) => parent.postMessage({ type, payload }, "*")
      addEventListener("message", (e) => { if (e.data?.type === "session_token") { token = e.data.sessionToken; document.querySelector("button").disabled = false } })
      document.querySelector("form").addEventListener("submit", async (e) => { e.preventDefault()
        const r = await fetch("/finish", { method: "POST", body: JSON.stringify({ token }) }); const made = await r.json()
        tell(r.ok && made.delivered === 200 ? "connect" : "error", { connectionId: made.connection_id }) })
      tell("ready")</script></body>` })
  })
}

test("the customer connects, sets a goal, chooses and starts", async ({ page }) => {
  test.skip(input.phase !== "customer")
  test.setTimeout(420_000)
  page.setDefaultTimeout(Number(process.env.M2_STEP_MS ?? 60_000))
  await hostedKeyEntry(page)
  await signIn(page, input.requester)
  const seen: Record<string, unknown> = {}
  const main = async () => (await page.getByRole("main").innerText()).slice(0, 6000)

  // Connect the service desk, and say which workspace and client it may change tickets in.
  await page.goto("/connectors")
  await page.getByRole("button", { name: "Add your first connector" }).click({ timeout: 180_000 })
  const add = page.getByRole("dialog")
  await add.getByPlaceholder(/search/i).first().fill("Freshservice")
  await expect(add).toContainText("Actions supported")
  await add.getByRole("button", { name: /^Freshservice/ }).click()
  seen.adding = await add.innerText()
  await add.getByRole("button", { name: "Continue to Freshservice" }).click()
  await page.getByLabel("Freshservice subdomain").fill("acme-msp")
  await page.getByRole("button", { name: "Continue", exact: true }).click()
  await page.getByRole("button", { name: "Enter API key securely" }).click()
  const hosted = page.frameLocator("#connect-ui")
  await hosted.getByLabel("API key").click()
  // Typed at a person's pace once the window has the keyboard, so a dialog that took it back would show here.
  await expect.poll(() => page.evaluate(() => document.activeElement?.id)).toBe("connect-ui")
  await page.keyboard.type("made-up-key", { delay: 40 })
  await expect(hosted.getByLabel("API key")).toHaveValue("made-up-key")
  await hosted.getByRole("button", { name: "Connect" }).click()
  await expect(page.locator("#connect-ui")).toHaveCount(0)
  await expect(page.getByRole("dialog")).toHaveCount(0, { timeout: 15_000 })
  await page.getByRole("button", { name: "Freshservice options", exact: true }).click()
  await page.getByRole("menuitem", { name: "Configure" }).click()
  await page.getByLabel("Freshservice workspace ID").fill("7")
  await page.getByLabel(/^Freshservice client ID/).fill("9")
  await page.getByRole("button", { name: "Save changes" }).click()
  await expect(page.getByRole("dialog")).toHaveCount(0)
  seen.connected = await main()
  write(seen)

  // Add the Play and let it act, with approval.
  await page.goto("/marketplace/assets/msp3-play-sla-rescue")
  await page.getByRole("button", { name: "Install to workspace" }).first().click({ timeout: 60_000 })
  await page.getByRole("button", { name: /^Confirm install/ }).click()
  await expect(page.getByRole("link", { name: "View installed" })).toBeVisible()
  await page.goto("/plays/sla-rescue")
  await page.getByRole("button", { name: /^Act with approval/ }).click()
  await page.getByRole("button", { name: "Save setup" }).click()
  await expect(page.getByText("Setup saved", { exact: true })).toBeVisible()
  seen.play = await main()
  write(seen)

  // State the goal, review how it counts and the options with their evidence, and only then save it.
  await page.goto("/goals")
  await page.getByRole("button", { name: "Set a measured goal" }).click()
  await page.getByLabel("Your goal").fill(input.statement)
  let saves = 0
  page.on("request", (r) => { if (r.method() === "POST" && new URL(r.url()).pathname === "/api/goals/objectives") saves++ })
  await page.getByRole("button", { name: "Review options" }).click()
  await expect(page.getByTestId("goal-options")).toBeVisible({ timeout: 60_000 })
  seen.review = { shown: await page.getByRole("dialog").innerText(), savedBeforeChoosing: saves }
  write(seen)
  await page.getByRole("button", { name: "Save this goal" }).click()
  await page.waitForURL(/\/goals\/[0-9a-f-]{36}$/)
  seen.goal = new URL(page.url()).pathname.split("/").pop()
  seen.saves = saves
  await expect(page.getByRole("heading", { level: 1, name: input.statement })).toBeVisible({ timeout: 60_000 })
  seen.saved = await main()
  write(seen)

  // A ticket Freshservice doesn't have is refused. The right one is checked, saved, and still changes nothing.
  const answers: string[] = seen.ticket = []
  const choose = page.getByRole("button", { name: "Confirm this ticket" })
  const panel = page.locator("section").filter({ has: page.getByRole("heading", { name: "Choose the ticket SLA Rescue should change" }) }).last()
  await page.getByLabel("Ticket number").fill("999")
  await choose.click()
  await expect(panel.getByRole("alert")).toContainText("Nothing was saved")
  answers.push(await panel.getByRole("alert").innerText())
  await page.getByLabel("Ticket number").fill("4242")
  await page.getByLabel("New status").selectOption({ label: "Resolved" })
  for (let tries = 0; tries < 4; tries++) { // Core paces these checks; the page says to wait a few seconds, so a person does.
    await choose.click()
    await expect(panel.getByRole("alert").or(panel.getByText(/^Ticket 4242 will be set/))).toBeVisible()
    if (await panel.getByText(/^Ticket 4242 will be set/).count()) break
    answers.push(await panel.getByRole("alert").innerText())
    await page.waitForTimeout(5_000)
  }
  answers.push(await panel.getByText(/^Ticket 4242 will be set/).innerText())
  write(seen)

  await expect(page.getByRole("main")).toContainText("The ticket to change was confirmed (current)") // The page now holds the plan with this ticket.
  await page.getByRole("button", { name: "Start ready steps" }).click()
  await page.getByRole("button", { name: "Start steps" }).click()
  await expect(page.getByTestId("objective-execution")).toBeVisible({ timeout: 60_000 })
  seen.started = await page.getByTestId("objective-execution").innerText()
  write(seen)
})
