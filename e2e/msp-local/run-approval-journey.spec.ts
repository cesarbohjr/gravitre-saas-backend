import fs from "node:fs"
import path from "node:path"
import { randomUUID } from "node:crypto"
import { expect, test, type APIRequestContext, type Page } from "@playwright/test"
import { loginWithPassword, setSelectedOrg } from "../helpers/auth"

// Signed-in Web journey on the disposable stack (real Auth, real Core, no connector, model or
// provider): an MSP owner enrolls, adds a client, then approves a real approval-gated run with the
// keyboard and reads the receipt and the outcome. Then: a workspace switch clears the run, a
// link from Gravitre for desktop for another workspace is flagged, another tenant sees nothing,
// and a cancelled subscription is refused. Synthetic accounts only.
//
// What this stack cannot produce is recorded as such, never asserted as shown: an independently
// verified effect (needs a provider-verified write) and an expired-trial state (needs a database
// write). Those stay fixture-only in e2e/front-journey.

type Local = { API_URL: string; ANON_KEY: string }
type Identity = { userId: string; email: string; password: string; token: string }
type Answer = { status: number; body: any }

const local = JSON.parse(fs.readFileSync(process.env.MSP_LOCAL_CONFIG ?? "", "utf-8")) as Local
const backend = process.env.MSP_BACKEND_URL ?? ""
const evidencePath = process.env.MSP_BROWSER_EVIDENCE
  ? path.join(path.dirname(process.env.MSP_BROWSER_EVIDENCE), "run-journey-evidence.json")
  : ""

test.beforeAll(() => {
  expect(local.API_URL).toBe("http://127.0.0.1:54321")
  expect(backend).toBe("http://127.0.0.1:8000")
  expect(evidencePath).not.toBe("")
})

async function identity(request: APIRequestContext, label: string): Promise<Identity> {
  const email = `${label}-${randomUUID()}@example.test`
  const password = randomUUID()
  const headers = { apikey: local.ANON_KEY }
  const signup = await request.post(`${local.API_URL}/auth/v1/signup`, { headers, data: { email, password } })
  expect(signup.ok(), `${label} signup`).toBeTruthy()
  const issued = await request.post(`${local.API_URL}/auth/v1/token?grant_type=password`, { headers, data: { email, password } })
  expect(issued.ok(), `${label} token`).toBeTruthy()
  const body = await issued.json()
  return { userId: body.user.id, email, password, token: body.access_token }
}

/** A direct call to Core with one person's real token and one workspace. */
async function core(
  request: APIRequestContext, who: Identity, orgId: string | null, method: "GET" | "POST" | "PUT", route: string, data?: unknown,
): Promise<Answer> {
  const headers: Record<string, string> = { Authorization: `Bearer ${who.token}` }
  if (orgId) headers["x-org-id"] = orgId
  const response = await request.fetch(`${backend}${route}`, { method, headers, data })
  let body: unknown = null
  try { body = await response.json() } catch { body = null }
  return { status: response.status(), body }
}

async function workspace(request: APIRequestContext, who: Identity, name: string): Promise<string> {
  const created = await core(request, who, null, "POST", "/api/organizations", { name })
  expect(created.status, `create ${name}: ${JSON.stringify(created.body)}`).toBeLessThan(300)
  return created.body.id as string
}

/**
 * A workflow of no-op steps with one approval step in the middle, saved and started over Core's own
 * routes. It reads and writes nothing outside the database. Core holds every run for approval before
 * it starts, and this one stops a second time at its approval step.
 */
async function startGatedRun(request: APIRequestContext, who: Identity, orgId: string, name: string) {
  const workflow = await core(request, who, orgId, "POST", "/api/workflows", { name, description: "Synthetic journey workflow" })
  expect(workflow.status, `create workflow: ${JSON.stringify(workflow.body)}`).toBe(201)
  const workflowId = workflow.body.id as string
  const saved = await core(request, who, orgId, "PUT", `/api/workflows/${workflowId}/builder`, {
    nodes: [
      { id: "prep", type: "task", name: "Prepare" },
      { id: "gate", type: "approval", name: "Owner approval", metadata: { prompt: "Approve to continue" } },
      { id: "done", type: "task", name: "Record result" },
    ],
    edges: [{ fromNodeId: "prep", toNodeId: "gate" }, { fromNodeId: "gate", toNodeId: "done" }],
  })
  expect(saved.status, `save workflow graph: ${JSON.stringify(saved.body)}`).toBe(200)
  const started = await core(request, who, orgId, "POST", "/api/workflows/execute", { workflow_id: workflowId, parameters: {} })
  expect(started.status, `start run: ${JSON.stringify(started.body)}`).toBe(200)
  expect(started.body.status, "a new run waits for approval").toBe("pending_approval")
  return { workflowId, runId: started.body.run_id as string, started: started.body }
}

async function signIn(page: Page, who: Identity, orgId: string, orgName: string) {
  await loginWithPassword(page, who.email, who.password)
  await setSelectedOrg(page, orgId, orgName)
  await page.waitForFunction(() => Boolean(window.__gravitreApiFetch))
}

function watchConsole(page: Page, into: string[]) {
  page.on("console", (message) => { if (message.type() === "error") into.push(message.text().slice(0, 300)) })
  page.on("pageerror", (error) => into.push(error.message.slice(0, 300)))
}

/** The focused control, for the keyboard checks. */
async function focusedName(page: Page): Promise<string> {
  return page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null
    if (!el || el === document.body) return "body"
    return `${el.tagName.toLowerCase()}: ${(el.getAttribute("aria-label") || el.innerText || "").trim().slice(0, 80)}`
  })
}

const approveButton = (page: Page) => page.getByRole("button", { name: "Approve and continue" })
const unavailable = (page: Page) => page.getByText("Run details are unavailable")

test("signed-in run: keyboard approval, receipt, outcome, workspace switch, wrong workspace and billing", async ({ browser, request }) => {
  test.setTimeout(1_500_000)
  const tag = randomUUID().slice(0, 8)
  const owner = await identity(request, "run-owner")
  const rival = await identity(request, "run-rival")
  const payer = await identity(request, "run-payer")
  const mspName = `Synthetic MSP ${tag}`
  const otherName = `Synthetic second ${tag}`
  const mspOrg = await workspace(request, owner, mspName)
  const otherOrg = await workspace(request, owner, otherName)
  const rivalOrg = await workspace(request, rival, `Synthetic rival ${tag}`)
  const payerName = `Synthetic payer ${tag}`
  const payerOrg = await workspace(request, payer, payerName)
  const clientName = `Synthetic client ${tag}`
  const workflowName = `Journey workflow ${tag}`
  const heldName = `Held workflow ${tag}`

  const evidence: Record<string, unknown> = {
    owner_user_id: owner.userId, rival_user_id: rival.userId, payer_user_id: payer.userId,
    msp_org_id: mspOrg, other_org_id: otherOrg, rival_org_id: rivalOrg, payer_org_id: payerOrg,
    not_possible_on_this_stack: [
      "independently verified effect (needs a provider-verified write)",
      "expired-trial refusal (needs a database write)",
      "the in-product upgrade prompt for a late 402 (a cancelled workspace is sent to Billing first)",
    ],
  }
  const consoleErrors: string[] = []
  const save = () => fs.writeFileSync(evidencePath, JSON.stringify({ ...evidence, console_errors: consoleErrors }, null, 2), { mode: 0o600 })
  save()

  const context = await browser.newContext()
  const page = await context.newPage()
  watchConsole(page, consoleErrors)

  await test.step("sign in and finish workspace setup", async () => {
    await signIn(page, owner, mspOrg, mspName)
    for (const org of [mspOrg, otherOrg]) {
      const skipped = await core(request, owner, org, "POST", "/api/onboarding/skip")
      expect(skipped.status, "skip workspace setup").toBe(200)
    }
  })

  await test.step("join the partner program and add a client", async () => {
    await page.goto("/settings/clients")
    const join = page.getByRole("button", { name: "Join the partner program" })
    await expect(join).toBeVisible({ timeout: 180_000 })
    const enrolled = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/msp/program/enroll" && r.request().method() === "POST")
    await join.click()
    expect((await enrolled).status()).toBe(200)
    await page.getByRole("button", { name: "Add client" }).click()
    const dialog = page.getByRole("dialog", { name: "Add a client" })
    await dialog.getByPlaceholder("Northwind Dental").fill(clientName)
    const response = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/msp/program/clients" && r.request().method() === "POST")
    await dialog.getByRole("button", { name: "Create workspace" }).click()
    const answer = await response
    const body = await answer.json()
    expect(answer.status()).toBe(201)
    evidence.msp = { enroll_status: 200, client_create_status: 201, client_org_id: body.client?.client_org_id, client_billing: body.billing }
    save()
    await expect(dialog).toBeHidden()
  })

  let runId = ""
  await test.step("start a run that waits for approval", async () => {
    const run = await startGatedRun(request, owner, mspOrg, workflowName)
    runId = run.runId
    evidence.run = { run_id: runId, workflow_id: run.workflowId, started: run.started }
    save()
  })

  const decisions: Array<{ route: string; status: number; run_status: unknown; focus_after: string }> = []
  await test.step("approve with the keyboard and read the receipt", async () => {
    await page.goto(`/runs/${runId}`)
    await expect(page.locator("h1#run-outcome-title")).toBeVisible({ timeout: 180_000 })
    // The skip link is the first stop; it lands in the page, past the sidebar and top bar.
    await page.keyboard.press("Tab")
    await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused()
    await page.keyboard.press("Enter")
    await expect(page.locator("main#main-content")).toBeFocused()

    // Core holds the run before it starts, then the run stops again at its own approval step.
    for (let round = 1; round <= 3; round++) {
      const approve = approveButton(page)
      await expect(approve, `approval ${round} is offered`).toBeEnabled({ timeout: 120_000 })
      let stops = 0
      while (!(await approve.evaluate((el) => el === document.activeElement))) {
        expect(++stops, "Approve was not reached with Tab").toBeLessThan(80)
        await page.keyboard.press("Tab")
      }
      const decided = page.waitForResponse((r) => {
        const route = new URL(r.url()).pathname
        return r.request().method() === "POST" && (route === `/api/approvals/${runId}/approve` || route === `/api/workflows/runs/${runId}/resume`)
      })
      await page.keyboard.press("Enter")
      const answer = await decided
      const body = await answer.json().catch(() => null)
      const status = body?.status
      // The receipt is built from Core's answer: a recorded decision is not called a finished run,
      // and a finished run is not called a verified outcome.
      if (status === "completed") {
        await expect(page.getByText("Run finished", { exact: true })).toBeVisible()
        await expect(page.getByText("Check the recorded outcome for verification.")).toBeVisible()
      } else {
        await expect(page.getByText("Decision recorded", { exact: true }).first()).toBeVisible()
        await expect(page.getByText("Approval submitted. This run still needs approval.").first()).toBeVisible()
      }
      // The page must have taken the new state before focus is read.
      if (status === "completed") await expect(approveButton(page)).toHaveCount(0, { timeout: 60_000 })
      else await page.waitForTimeout(1_500)
      decisions.push({ route: new URL(answer.url()).pathname, status: answer.status(), run_status: status, focus_after: await focusedName(page) })
      evidence.decisions = decisions
      save()
      expect(answer.status(), `decision ${round}: ${JSON.stringify(body)}`).toBe(200)
      if (status === "completed") break
      expect(["awaiting_approval", "pending_approval"], `run status after approval ${round}`).toContain(status)
    }
    expect(decisions.at(-1)?.run_status, "the run finished after the approvals").toBe("completed")
    // After the last decision the approval card is gone; focus is on the page title, not lost.
    expect(decisions.at(-1)?.focus_after, "focus after the final decision").toMatch(/^h1: /)
    await expect(page.getByRole("button", { name: "Reject" })).toHaveCount(0)
  })

  await test.step("the outcome is shown as reported, not as verified", async () => {
    const reported = page.getByRole("region", { name: "Core outcome projection" })
    await expect(reported).toBeVisible({ timeout: 120_000 })
    await expect(reported.getByText("Not independently checked")).toBeVisible()
    // This stack has no provider, so nothing was independently measured, and the page must not say so.
    await expect(page.getByRole("region", { name: "Independently verified business effects" })).toHaveCount(0)
    const readback = await core(request, owner, mspOrg, "GET", `/api/runs/${runId}`)
    const outcome = await core(request, owner, mspOrg, "GET", `/api/business-outcomes/${runId}`)
    evidence.outcome = {
      run_status: readback.body?.run?.status, approval_status: readback.body?.run?.approvalStatus,
      steps: (readback.body?.steps ?? []).map((s: any) => ({ name: s.name, type: s.stepType, status: s.status })),
      outcome_status: outcome.status, outcome_lifecycle: outcome.body?.businessOutcome?.lifecycleState,
      outcome_title: outcome.body?.businessOutcome?.title, has_durable_evidence: outcome.body?.durableEvidence != null,
      independently_verified_section_shown: false,
    }
    save()
    expect(readback.body?.run?.status).toBe("completed")
    // No further key press or navigation since approval. The completed run
    // and outcome refresh must preserve focus on this run's actual title.
    await expect(page.locator("h1#run-outcome-title")).toBeFocused()
    await expect(approveButton(page)).toHaveCount(0)
    // A reload reads the same state from Core: finished, with nothing left to decide.
    await page.reload()
    await expect(page.getByRole("region", { name: "Core outcome projection" })).toBeVisible({ timeout: 120_000 })
    await expect(approveButton(page)).toHaveCount(0)
  })

  await test.step("a link from Gravitre for desktop for another workspace is flagged and switches nothing", async () => {
    await page.goto(`/runs/${runId}?ws=${otherOrg}&env=production`)
    await expect(page.getByTestId("workspace-link-notice")).toBeVisible({ timeout: 120_000 })
    const selected = await page.evaluate(() => JSON.parse(window.localStorage.getItem("gravitre:selectedOrg") ?? "null")?.id)
    expect(selected, "the link did not switch workspace on its own").toBe(mspOrg)
    // The same link for the workspace in use raises nothing and drops its tags.
    await page.goto(`/runs/${runId}?ws=${mspOrg}&env=production`)
    await expect(page.getByRole("region", { name: "Core outcome projection" })).toBeVisible({ timeout: 120_000 })
    await expect(page.getByTestId("workspace-link-notice")).toHaveCount(0)
    await expect(page).toHaveURL(new RegExp(`/runs/${runId}$`))
    evidence.desktop_link = { other_workspace_notice: true, switched_on_its_own: false, matching_link_notice: false }
    save()
  })

  await test.step("switching workspace clears the run and its outcome", async () => {
    await expect(page.locator("h1#run-outcome-title")).toContainText(/\S/)
    const before = await page.locator("main").innerText()
    expect(before).toContain("Not independently checked")
    await page.evaluate((next) => {
      window.localStorage.setItem("gravitre:selectedOrg", JSON.stringify(next))
      window.dispatchEvent(new Event("gravitre:workspace-scope-changed"))
    }, { id: otherOrg, name: otherName })
    await expect(unavailable(page)).toBeVisible({ timeout: 120_000 })
    const after = await page.locator("main").innerText()
    for (const gone of [workflowName, "Not independently checked", "Owner approval", "Record result"]) {
      expect(after, `"${gone}" stayed on screen after the switch`).not.toContain(gone)
    }
    const kept = await page.evaluate(() => JSON.parse(window.localStorage.getItem("gravitre:selectedOrg") ?? "null")?.id)
    expect(kept, "the switch did not stick").toBe(otherOrg)
    // The same after a reload in the new workspace.
    await page.reload()
    await expect(unavailable(page)).toBeVisible({ timeout: 120_000 })
    expect(await page.locator("main").innerText()).not.toContain(workflowName)
    const raw = await core(request, owner, otherOrg, "GET", `/api/runs/${runId}`)
    evidence.workspace_switch = { cleared_in_tab: true, cleared_after_reload: true, core_status_in_other_workspace: raw.status, core_body: raw.body }
    save()
    expect(raw.status).toBe(404)
  })

  await test.step("another tenant sees nothing and cannot decide", async () => {
    const held = await startGatedRun(request, owner, mspOrg, heldName)
    const asOwnOrg = await core(request, rival, rivalOrg, "GET", `/api/runs/${runId}`)
    const asMspOrg = await core(request, rival, mspOrg, "GET", `/api/runs/${runId}`)
    const outcomeOwnOrg = await core(request, rival, rivalOrg, "GET", `/api/business-outcomes/${runId}`)
    const outcomeMspOrg = await core(request, rival, mspOrg, "GET", `/api/business-outcomes/${runId}`)
    const approveOwnOrg = await core(request, rival, rivalOrg, "POST", `/api/approvals/${held.runId}/approve`, {})
    const approveMspOrg = await core(request, rival, mspOrg, "POST", `/api/approvals/${held.runId}/approve`, {})
    const stillHeld = await core(request, owner, mspOrg, "GET", `/api/runs/${held.runId}`)

    const other = await browser.newContext()
    const rivalPage = await other.newPage()
    const rivalErrors: string[] = []
    watchConsole(rivalPage, rivalErrors)
    await signIn(rivalPage, rival, rivalOrg, "Synthetic rival")
    expect((await core(request, rival, rivalOrg, "POST", "/api/onboarding/skip")).status).toBe(200)
    await rivalPage.goto(`/runs/${runId}`)
    await expect(unavailable(rivalPage)).toBeVisible({ timeout: 180_000 })
    const shown = await rivalPage.locator("body").innerText()
    // A link carrying the owner's workspace does not get the rival in either.
    await rivalPage.goto(`/runs/${runId}?ws=${mspOrg}&env=production`)
    await expect(unavailable(rivalPage)).toBeVisible({ timeout: 120_000 })
    const shownTagged = await rivalPage.locator("body").innerText()
    const rivalSelected = await rivalPage.evaluate(() => JSON.parse(window.localStorage.getItem("gravitre:selectedOrg") ?? "null")?.id)
    await other.close()

    evidence.wrong_workspace = {
      run_as_own_workspace: asOwnOrg, run_as_owner_workspace: asMspOrg,
      outcome_as_own_workspace: outcomeOwnOrg.status, outcome_as_owner_workspace: outcomeMspOrg.status,
      approve_as_own_workspace: approveOwnOrg, approve_as_owner_workspace: approveMspOrg,
      held_run_status_afterwards: stillHeld.body?.run?.status, held_run_approvals_received: stillHeld.body?.run?.approvalsReceived,
      browser_selected_org_is_own: rivalSelected !== mspOrg, console_errors: rivalErrors,
    }
    save()
    expect(asOwnOrg.status).toBe(404)
    expect(asMspOrg.status).toBe(403)
    expect([403, 404]).toContain(outcomeOwnOrg.status)
    expect(outcomeMspOrg.status).toBe(403)
    expect([403, 404]).toContain(approveOwnOrg.status)
    expect(approveMspOrg.status).toBe(403)
    expect(stillHeld.body?.run?.status, "the rival's attempts changed nothing").toBe("pending_approval")
    expect(stillHeld.body?.run?.approvalsReceived ?? 0).toBe(0)
    for (const text of [shown, shownTagged, JSON.stringify(asOwnOrg.body), JSON.stringify(asMspOrg.body)]) {
      for (const secret of [workflowName, heldName, mspName, "Owner approval"]) expect(text).not.toContain(secret)
    }
    expect(rivalSelected, "the rival was never moved into the owner's workspace").not.toBe(mspOrg)
  })

  await test.step("a cancelled subscription is refused and sent to Billing", async () => {
    expect((await core(request, payer, payerOrg, "POST", "/api/onboarding/skip")).status).toBe(200)
    const statusBefore = await core(request, payer, payerOrg, "GET", "/api/billing/status")
    const run = await startGatedRun(request, payer, payerOrg, `Payer workflow ${tag}`)
    const readBefore = await core(request, payer, payerOrg, "GET", `/api/runs/${run.runId}`)
    const cancelled = await core(request, payer, payerOrg, "POST", "/api/billing/cancel", { at_period_end: false })
    const statusAfter = await core(request, payer, payerOrg, "GET", "/api/billing/status")
    const readAfter = await core(request, payer, payerOrg, "GET", `/api/runs/${run.runId}`)
    const startAfter = await core(request, payer, payerOrg, "POST", "/api/workflows/execute", { workflow_id: run.workflowId, parameters: {} })

    const other = await browser.newContext()
    const payerPage = await other.newPage()
    const payerErrors: string[] = []
    watchConsole(payerPage, payerErrors)
    await signIn(payerPage, payer, payerOrg, payerName)
    await payerPage.goto(`/runs/${run.runId}`)
    await expect(payerPage).toHaveURL(/\/settings\/billing/, { timeout: 180_000 })
    const landed = new URL(payerPage.url())
    await expect(approveButton(payerPage)).toHaveCount(0)
    const shown = await payerPage.locator("body").innerText()
    await other.close()

    evidence.billing = {
      msp_client_billing: (evidence.msp as { client_billing?: unknown } | undefined)?.client_billing,
      status_before: { http: statusBefore.status, plan: statusBefore.body?.plan, billing_status: statusBefore.body?.billing_status ?? statusBefore.body?.status },
      run_read_before_cancel: readBefore.status,
      cancel: cancelled,
      status_after: { http: statusAfter.status, billing_status: statusAfter.body?.billing_status ?? statusAfter.body?.status },
      run_read_after_cancel: readAfter, start_after_cancel: startAfter,
      browser_landed: `${landed.pathname}${landed.search}`, console_errors: payerErrors,
    }
    save()
    expect(readBefore.status).toBe(200)
    expect(cancelled.status, `cancel: ${JSON.stringify(cancelled.body)}`).toBe(200)
    expect(readAfter.status, `run read after cancel: ${JSON.stringify(readAfter.body)}`).toBe(402)
    expect(readAfter.body?.error).toBe("plan_required")
    expect(startAfter.status).toBe(402)
    expect(landed.searchParams.get("reason")).toBe("subscription_required")
    expect(shown, "the held run is not shown to a cancelled workspace").not.toContain(`Payer workflow ${tag}`)
  })

  save()
  await context.close()
})
