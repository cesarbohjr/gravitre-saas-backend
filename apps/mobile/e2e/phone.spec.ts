import { existsSync, realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { expect, test, type Page } from "@playwright/test"

/**
 * The phone app's four tabs in WebKit (iPhone 13, and iPhone SE at 320 px) and Chromium (Pixel 7): axe (WCAG 2.2 A/AA),
 * no sideways scrolling, 44 px touch targets for the tab bar and primary buttons, no script
 * errors, and no request to any origin but the signed-in Gravitre API.
 */
const HERE = dirname(fileURLToPath(import.meta.url))
const API = "https://gravitre-saas-backend-production.up.railway.app"

/** Same axe-core the web journey uses: apps/web → eslint-config-next → jsx-a11y → axe-core. */
function axePath(): string {
  const sibling = (dir: string, name: string) => realpathSync(join(realpathSync(dir), "..", name))
  const next = join(HERE, "..", "..", "web", "node_modules", "eslint-config-next")
  const file = join(sibling(sibling(next, "eslint-plugin-jsx-a11y"), "axe-core"), "axe.min.js")
  if (!existsSync(file)) throw new Error(`axe-core not found at ${file}`)
  return file
}
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]

const approval = {
  id: "ap-1", title: "Send renewal email", status: "pending", gate_type: "chat_connector_write", environment: "production",
  created_at: "2026-12-10T09:00:00Z",
  context: { action: "send_email", label: "Send email", integration: "gmail", args: { to: "buyer@example.com", subject: "Renewal" }, risk_level: "medium", run_id: "run-9" },
  policy: { source: "hitl_default", required_approvals: 1 },
}
const job = { jobId: "j-1", kind: "agent_run", status: "completed", result: { action_title: "Draft the Q1 renewal plan", agent_name: "Ava", agent_id: "ag-ava", requires_approval: true, human_input_prompt: "Draft ready. 1 approval waiting.", tool_calls: [{ action: "hubspot.search_contacts", result: { success: true } }, { action: "gmail.create_draft", result: { success: true } }] }, error: null, createdAt: "2026-12-10T08:00:00Z", finishedAt: null }
const running = { jobId: "j-2", kind: "agent_run", status: "running", result: { action_title: "Q4 renewal notes", agent_name: "Rhea", agent_id: "ag-rhea", progress_percent: 43 }, error: null, createdAt: "2026-12-10T07:30:00Z", finishedAt: null }
const event = { id: "e-1", source: "agent", event_type: "run_completed", title: "Invoices reconciled", body: "12 invoices matched", status: "completed", entity_type: null, entity_id: null, url: "https://gravitre.app/runs/r-1", integration: null, metadata: null, created_at: "2026-12-10T07:00:00Z" }
const conversation = { id: "c-1", title: "Invoices this week", preview: "Twelve.", updated_at: "2026-12-10T06:00:00Z", created_at: "2026-12-10T06:00:00Z", message_count: 2, surface: "desktop" }

async function fakeCore(page: Page, foreign: string[]) {
  page.on("request", (r) => {
    const u = new URL(r.url())
    if (u.origin !== API && u.origin !== "http://localhost:1430" && !u.protocol.startsWith("data") && !u.protocol.startsWith("blob")) foreign.push(r.url())
  })
  await page.route(`${API}/**`, (route) => {
    const path = new URL(route.request().url()).pathname
    const json = (body: unknown) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) })
    if (path === "/api/auth/me") return json({ email: "owner@example.com", role: "admin", user: { full_name: "Sam Rivera" }, organizations: [{ id: "org-a", name: "Acme", role: "admin" }, { id: "org-b", name: "Beta", role: "member" }] })
    if (path === "/api/approvals") return json({ approvals: [approval] })
    if (path === "/api/agent-jobs") return json({ jobs: [job, running] })
    if (path === "/api/activity/recent") return json({ events: [event, { ...event, id: "e-2", title: "Asked to update Jordan Lee in HubSpot", status: "pending_approval", url: null, created_at: "2026-12-10T07:10:00Z", metadata: { agent_name: "Ava" } }] })
    if (path === "/api/conversations") return json({ conversations: [conversation] })
    if (path === "/api/conversations/c-1/messages") return json({ messages: [{ id: "m1", role: "user", content: "How many invoices are open?", created_at: "" }, { id: "m2", role: "assistant", content: "Twelve, totalling $8,400.", created_at: "" }] })
    if (path === "/api/voice/status") return json({ tts_enabled: true, stt_enabled: true })
    if (path === "/api/org/role-permissions") return json({ my_role: "owner", my_capabilities: ["approve_writes"] })
    if (path === "/api/metrics/home-reports") return json({ totals: { hoursSaved: 6, completed: 14 } })
    if (path === "/api/agents/ag-ava/tool-permissions") return json([{ id: "tp-1", agentId: "ag-ava", connectorType: "hubspot", scopes: ["read"] }, { id: "tp-2", agentId: "ag-ava", connectorType: "gmail", scopes: ["send"] }])
    if (path === "/api/agents") return json({ agents: [{ id: "ag-ava", name: "Ava", role: "Outreach", department: "Sales", status: "active" }, { id: "ag-rhea", name: "Rhea", role: "Account notes", status: "error" }] })
    return json({})
  })
}

async function check(page: Page, label: string) {
  await page.addScriptTag({ path: axePath() })
  const violations = await page.evaluate(async (tags) => {
    const w = window as unknown as { axe: { run: (d: Document, o: unknown) => Promise<{ violations: Array<{ id: string; impact: string | null; nodes: Array<{ target: unknown[] }> }> }> } }
    const r = await w.axe.run(document, { runOnly: { type: "tag", values: tags }, resultTypes: ["violations"] })
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, targets: v.nodes.slice(0, 4).map((n) => n.target.join(" ")) }))
  }, TAGS)
  test.info().annotations.push({ type: `axe ${label}`, description: JSON.stringify(violations) })
  const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
  expect(serious, `${label}: ${JSON.stringify(serious, null, 2)}`).toEqual([])
  const { scrollWidth, innerWidth } = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }))
  expect(scrollWidth, `${label}: no sideways scrolling`).toBeLessThanOrEqual(innerWidth)
  const small = await page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>("button, a[href], select")]
      .filter((b) => b.offsetParent !== null)
      .map((b) => ({ text: (b.textContent || "").trim(), h: Math.round(b.getBoundingClientRect().height), w: Math.round(b.getBoundingClientRect().width) }))
      .filter((b) => b.h < 44 || b.w < 44),
  )
  expect(small, `${label}: touch targets under 44 px`).toEqual([])
}

test("every tab renders, is accessible, fits the screen and talks only to Gravitre", async ({ page }) => {
  const errors: string[] = []
  const foreign: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()) })
  await fakeCore(page, foreign)
  await page.goto("/e2e/harness.html")

  const tab = (name: string) => page.locator("nav.tabs").getByRole("button", { name, exact: true })
  await expect(page.getByText("Send renewal email")).toBeVisible()
  await check(page, "Approvals")

  await tab("Assignments").click()
  await expect(page.getByText("Draft the Q1 renewal plan")).toBeVisible()
  await check(page, "Assignments")

  await tab("Activity").click()
  await expect(page.getByText("Invoices reconciled")).toBeVisible()
  await check(page, "Activity")

  await tab("Ask").click()
  await expect(page.getByText("Invoices this week")).toBeVisible()
  await check(page, "Ask")

  await page.getByRole("button", { name: "Talk", exact: true }).click()
  await expect(page.getByRole("button", { name: "Talk", exact: true, pressed: false })).toBeVisible()
  await expect(page.getByRole("button", { name: "End" })).toBeVisible()
  await check(page, "Talk")

  expect(errors, "no script errors").toEqual([])
  expect(foreign, "no request outside Gravitre's API").toEqual([])
})

test("doubled text size still fits: the tab bar wraps instead of scrolling sideways", async ({ page }) => {
  const foreign: string[] = []
  await fakeCore(page, foreign)
  await page.goto("/e2e/harness.html")
  await expect(page.getByText("Send renewal email")).toBeVisible()
  // Stands in for iOS Dynamic Type and Android font scale at 200% (WCAG 1.4.4 with 1.4.10).
  await page.addStyleTag({ content: "body { font-size: 200% }" })
  const { scrollWidth, innerWidth } = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }))
  expect(scrollWidth, "no sideways scrolling at 200% text").toBeLessThanOrEqual(innerWidth)
  const tabs = await page.locator("nav.tabs button").evaluateAll((bs) => bs.map((b) => { const r = b.getBoundingClientRect(); return { right: r.right, h: r.height } }))
  expect(tabs).toHaveLength(5)
  for (const t of tabs) { expect(t.right).toBeLessThanOrEqual(innerWidth); expect(t.h).toBeGreaterThanOrEqual(44) }
  expect(foreign).toEqual([])
})

function watch(page: Page) {
  const errors: string[] = []
  const foreign: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()) })
  return { errors, foreign }
}

test("detail views and forms are accessible and fit the screen", async ({ page }) => {
  const { errors, foreign } = watch(page)
  await fakeCore(page, foreign)
  await page.goto("/e2e/harness.html")
  const tab = (name: string) => page.locator("nav.tabs").getByRole("button", { name, exact: true })

  await page.getByText("Send renewal email").click()
  await expect(page.getByRole("button", { name: "Approve" })).toBeVisible()
  await check(page, "Approval detail")
  await page.getByRole("button", { name: "Reject", exact: true }).click()
  await expect(page.getByRole("dialog", { name: /Reject/ })).toBeVisible()
  await expect(page.locator("#reject-reason")).toBeFocused()
  await check(page, "Approval reject form")
  await page.getByRole("button", { name: "Cancel" }).click()
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect(page.getByRole("button", { name: "Reject", exact: true })).toBeFocused()
  await page.getByRole("button", { name: "Back to approvals" }).click()

  await tab("Assignments").click()
  await page.getByText("Draft the Q1 renewal plan").click()
  await expect(page.getByRole("button", { name: "Open on gravitre.app" })).toBeVisible()
  await check(page, "Assignment detail")
  await page.getByRole("button", { name: "Back to assignments" }).click()

  await tab("Activity").click()
  await page.getByText("Invoices reconciled").click()
  await expect(page.getByRole("button", { name: "Back to activity" })).toBeVisible()
  await check(page, "Activity detail")
  await page.getByRole("button", { name: "Back to activity" }).click()

  await tab("Ask").click()
  await page.getByText("Invoices this week").click()
  await expect(page.getByText("Twelve, totalling $8,400.")).toBeVisible()
  await check(page, "Conversation")
  await page.getByRole("button", { name: "Continue by talking" }).click()
  await expect(page.getByText('Continuing "Invoices this week"')).toBeVisible()
  await expect(page.getByRole("button", { name: "End" })).toBeVisible()
  await check(page, "Talk, continuing a conversation")
  await page.getByRole("button", { name: "Type" }).click()
  await expect(page.getByRole("heading", { name: "Invoices this week" })).toBeVisible()
  await page.getByRole("button", { name: "Back to conversations" }).click()
  await expect(page.getByText("Invoices this week")).toBeVisible()


  await page.locator("nav.tabs").getByRole("button", { name: /^Approvals/ }).click()
  await page.getByRole("button", { name: /switch workspace/ }).click()
  await expect(page.getByRole("dialog", { name: "Workspaces" })).toBeVisible()
  await check(page, "Workspace sheet")
  await page.keyboard.press("Escape")
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await page.getByRole("button", { name: "Account" }).click()
  await expect(page.getByRole("dialog", { name: "Account" })).toBeVisible()
  await expect(page.getByText("Sam Rivera")).toBeVisible()
  await check(page, "Account sheet")
  await page.getByRole("button", { name: "Done" }).click()
  await expect(page.getByRole("button", { name: "Account" })).toBeFocused()

  expect(errors, "no script errors").toEqual([])
  expect(foreign, "no request outside Gravitre's API").toEqual([])
})

test("Today, Agents and Settings, opened from the account sheet, are accessible and fit the screen", async ({ page }) => {
  const { errors, foreign } = watch(page)
  await fakeCore(page, foreign)
  await page.goto("/e2e/harness.html")
  await expect(page.getByText("Send renewal email")).toBeVisible()

  await page.getByRole("button", { name: "Account" }).click()
  await page.getByRole("dialog", { name: "Account" }).getByRole("button", { name: "Agents" }).click()
  await expect(page.getByRole("heading", { name: "Agents" })).toBeFocused()
  await expect(page.getByText("1 needs you")).toBeVisible()
  // The title and tab bar don't claim you're still on Approvals.
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Account")
  await expect(page.locator('nav.tabs [aria-current="page"]')).toHaveCount(0)
  await expect(page.getByText("Needs attention")).toBeVisible()
  await check(page, "Agents")
  await page.getByRole("button", { name: /Ava/ }).click()
  await expect(page.getByRole("heading", { name: "Ava" })).toBeFocused()
  await expect(page.getByText("Draft the Q1 renewal plan")).toBeVisible()
  await expect(page.locator(".ag-tools")).toHaveText(/HubSpot.*Gmail/)
  await check(page, "Agent detail")
  await page.getByRole("button", { name: "Back to agents" }).click()
  await page.getByRole("button", { name: "Back", exact: true }).click()
  await expect(page.getByText("Send renewal email")).toBeVisible()

  await page.getByRole("button", { name: "Account" }).click()
  await page.getByRole("dialog", { name: "Account" }).getByRole("button", { name: "Today" }).click()
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Today")
  await expect(page.getByRole("heading", { level: 2, name: /^Good / })).toBeFocused()
  await expect(page.getByText("14 tasks done · about 6 hours saved this week")).toBeVisible()
  await expect(page.locator(".td-tile", { hasText: "Approvals waiting" })).toContainText("1")
  await expect(page.locator(".td-tile", { hasText: "Running now" })).toContainText("1")
  await check(page, "Today")
  await page.locator(".td-tile", { hasText: "Running now" }).click()
  await expect(page.getByText("Draft the Q1 renewal plan")).toBeVisible()
  await expect(page.locator('nav.tabs [aria-current="page"]')).toHaveText(/Assignments/)

  await page.getByRole("button", { name: "Account" }).click()
  await page.getByRole("dialog", { name: "Account" }).getByRole("button", { name: "Settings" }).click()
  await expect(page.getByRole("heading", { name: "Settings" })).toBeFocused()
  await expect(page.getByText("Driving mode will never approve anything.")).toBeVisible()
  await check(page, "Settings")
  // A tab always leaves the page.
  await page.locator("nav.tabs").getByRole("button", { name: "Assignments", exact: true }).click()
  await expect(page.getByText("Draft the Q1 renewal plan")).toBeVisible()

  expect(errors, "no script errors").toEqual([])
  expect(foreign, "no request outside Gravitre's API").toEqual([])
})

test("sign-in is accessible, fits the screen and calls no API", async ({ page }) => {
  const { errors, foreign } = watch(page)
  const api: string[] = []
  await fakeCore(page, foreign)
  page.on("request", (r) => { if (r.url().startsWith(API)) api.push(r.url()) })
  await page.goto("/e2e/harness.html?signedOut")
  await expect(page.getByRole("heading", { name: "Sign in to Gravitre" })).toBeVisible()
  await check(page, "Sign in")
  await page.getByRole("button", { name: "Continue with your browser" }).click()
  await expect(page.getByRole("button", { name: "Cancel" })).toBeVisible()
  await expect(page.getByText("Check the code")).toBeVisible()
  await check(page, "Sign in, waiting for the code")
  expect(errors, "no script errors").toEqual([])
  expect(foreign, "no request outside Gravitre's API").toEqual([])
  expect(api, "nothing is asked of Core before sign-in").toEqual([])
})

test("Driving mode layout: state only, accessible, fits the screen, calls nothing", async ({ page }) => {
  // Layout only (slice 6): the app can't open Driving mode until Voice's hands-free contract exists,
  // so this draws the screen on its own dev-only page.
  const { errors, foreign } = watch(page)
  const requests: string[] = []
  page.on("request", (r) => { if (!r.url().startsWith("http://localhost:1430/")) requests.push(r.url()) })
  await page.goto("/e2e/driving.html?state=listening&waiting=3")
  await expect(page.getByRole("heading", { name: "Listening" })).toBeVisible()
  await expect(page.getByText("3 approvals wait until you’re parked")).toBeVisible()
  await check(page, "Driving, listening")
  const mute = page.getByRole("button", { name: "Mute" })
  await mute.click()
  await expect(mute).toHaveAttribute("aria-pressed", "true")
  await expect(page.getByText("Muted. Gravitre can't hear you.")).toBeVisible()
  await page.goto("/e2e/driving.html?state=answering&waiting=3")
  await expect(page.getByRole("heading", { name: "Answering" })).toBeVisible()
  await check(page, "Driving, answering")
  await page.getByRole("button", { name: "Stop" }).click()
  await expect(page.getByRole("heading", { name: "Listening" })).toBeVisible()
  await page.goto("/e2e/driving.html?state=paused&waiting=3&saved=1")
  await expect(page.getByRole("heading", { name: "Paused and saved" })).toBeVisible()
  await check(page, "Driving, paused")
  await page.getByRole("button", { name: "End" }).click()
  await expect(page.getByText("Driving mode ended")).toBeVisible()
  expect(errors, "no script errors").toEqual([])
  expect(foreign, "no request outside Gravitre's API").toEqual([])
  expect(requests, "Driving mode layout asks nothing of Core").toEqual([])
})

test("Face ID before an approve: a cancelled unlock sends nothing, a confirmed one sends once, and turning it off needs it too", async ({ page }) => {
  const { errors, foreign } = watch(page)
  await fakeCore(page, foreign)
  const approves: string[] = []
  page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/approve")) approves.push(r.url()) })
  await page.goto("/e2e/harness.html")
  const answer = (a: string) => page.evaluate((v) => { (window as unknown as { __lockAnswer: string }).__lockAnswer = v }, a)
  const asked = () => page.evaluate(() => (window as unknown as { __lockAsked: string[] }).__lockAsked.length)
  const name = test.info().project.name.startsWith("android") ? "Screen lock" : "Face ID"

  await page.getByText("Send renewal email").click()
  await answer("cancelled")
  await page.getByRole("button", { name: "Approve" }).click()
  await expect(page.getByText(`Not approved. ${name} was cancelled, so nothing was sent.`)).toBeVisible()
  // Still on the request, so the person can try again.
  await expect(page.getByRole("button", { name: "Approve" })).toBeVisible()
  expect(await asked()).toBe(1)
  expect(approves).toEqual([])
  await answer("verified")
  await page.getByRole("button", { name: "Approve" }).click()
  await expect.poll(() => approves.length).toBe(1)
  expect(await asked()).toBe(2)

  await page.getByRole("button", { name: "Account", exact: true }).click()
  await page.getByRole("dialog", { name: "Account" }).getByRole("button", { name: /^Settings/ }).click()
  const sw = page.getByRole("switch", { name: `${name} to approve` })
  await expect(sw).toHaveAttribute("aria-checked", "true")
  await check(page, "Settings with the unlock switch")
  await answer("cancelled")
  await sw.click()
  await expect(page.getByText("Still on: the unlock was cancelled.")).toBeVisible()
  await expect(sw).toHaveAttribute("aria-checked", "true")
  await answer("verified")
  await sw.click()
  await expect(sw).toHaveAttribute("aria-checked", "false")
  expect(await asked()).toBe(4)
  // Turning it back on never needs the unlock.
  await sw.click()
  await expect(sw).toHaveAttribute("aria-checked", "true")
  expect(await asked()).toBe(4)

  expect(errors, "no script errors").toEqual([])
  expect(foreign, "no request outside Gravitre's API").toEqual([])
})

test("Settings light/dark picker overrides the phone, is accessible either way, and is remembered", async ({ page }) => {
  const { errors, foreign } = watch(page)
  await fakeCore(page, foreign)
  await page.goto("/e2e/harness.html")
  await expect(page.getByText("Send renewal email")).toBeVisible()
  const canvas = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor)
  const systemDark = await page.evaluate(() => matchMedia("(prefers-color-scheme: dark)").matches)
  const before = await canvas()

  const openSettings = async () => {
    await page.getByRole("button", { name: "Account", exact: true }).click()
    await page.getByRole("dialog", { name: "Account" }).getByRole("button", { name: /^Settings/ }).click()
  }
  await openSettings()
  const other = systemDark ? "Light" : "Dark"
  await page.getByRole("radio", { name: other }).click()
  await expect(page.getByRole("radio", { name: other })).toHaveAttribute("aria-checked", "true")
  await expect(page.locator("html")).toHaveAttribute("data-theme", other.toLowerCase())
  expect(await canvas()).not.toBe(before)
  await check(page, `Settings with ${other} chosen`)

  // Remembered on this phone, and in place before the app draws.
  await page.reload()
  await expect(page.locator("html")).toHaveAttribute("data-theme", other.toLowerCase())
  await expect(page.getByText("Send renewal email")).toBeVisible()
  expect(await canvas()).not.toBe(before)
  await check(page, `Approvals with ${other} chosen`)

  await openSettings()
  await page.getByRole("radio", { name: "System" }).click()
  await expect(page.locator("html")).not.toHaveAttribute("data-theme", /.+/)
  expect(await canvas()).toBe(before)

  expect(errors, "no script errors").toEqual([])
  expect(foreign, "no request outside Gravitre's API").toEqual([])
})

test("the message box keeps one shape, from a new chat to an answer that didn't come", async ({ page }) => {
  const { foreign } = watch(page)
  await fakeCore(page, foreign)
  await page.route(`${API}/api/conversations`, (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(route.request().method() === "POST" ? { ...conversation, id: "c-1" } : { conversations: [conversation] }) }))
  await page.goto("/e2e/harness.html")
  await page.locator("nav.tabs").getByRole("button", { name: "Ask", exact: true }).click()
  await page.getByRole("button", { name: /^New (conversation|chat)$/ }).click()
  const box = () => page.evaluate(() => {
    const b = document.querySelector(".gc-cmp")!.getBoundingClientRect()
    const g = document.querySelector(".gc-go")!
    const s = g.getBoundingClientRect()
    return { left: b.left, right: innerWidth - b.right, width: b.width, height: b.height, round: getComputedStyle(g).borderRadius, button: [s.width, s.height], gaps: [b.right - s.right, b.bottom - s.bottom, s.top - b.top] }
  })
  await expect(page.getByRole("heading", { name: "What can I do for you?" })).toBeVisible()
  await check(page, "New chat")
  const start = await box()
  expect(start.left).toBeCloseTo(start.right, 1)
  expect(start.round).toBe("50%")
  expect(start.button[0]).toBe(start.button[1])
  expect(new Set(start.gaps.map(Math.round)).size, "the same space above, beside and below it").toBe(1)
  await page.getByPlaceholder("Ask Gravitre").fill("How many are overdue?")
  await page.getByRole("button", { name: "Send" }).click()
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible()
  await expect(page.locator(".gc-u")).toContainText("How many are overdue?")
  expect(await box()).toEqual(start)
  await check(page, "After asking")
})
