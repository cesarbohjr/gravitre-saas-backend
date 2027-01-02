import { existsSync, realpathSync } from "node:fs"
import { join } from "node:path"

import { expect, test, type Page } from "@playwright/test"

import { enterpriseReads, installOverrides, measuredGoalScreens, persona, type Overrides } from "./fixtures"

/**
 * Automated WCAG 2.2 A/AA checks (axe-core) on the fixture pages, per persona, desktop and phone.
 * LOCAL FIXTURES only. axe-core is the version eslint-plugin-jsx-a11y already pins in the lockfile
 * (through eslint-config-next), so no dependency is added. axe finds a subset of WCAG failures;
 * this is not a screen-reader or human accessibility review.
 */
/** apps/web → eslint-config-next → eslint-plugin-jsx-a11y → axe-core, through pnpm's real directories. Read lazily so a
 * missing package fails these tests only, not the whole suite's load. */
function axePath(): string {
  const sibling = (pkgDir: string, name: string) => realpathSync(join(realpathSync(pkgDir), "..", name))
  const next = join(__dirname, "..", "..", "apps", "web", "node_modules", "eslint-config-next")
  const file = join(sibling(sibling(next, "eslint-plugin-jsx-a11y"), "axe-core"), "axe.min.js")
  if (!existsSync(file)) throw new Error(`axe-core not found at ${file}`)
  return file
}

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]

/** `ready` names the page's main heading; the assistant opens as a window over the current page, so its heading is an h2. */
type Case = { page: string; who: keyof typeof persona; extra?: Overrides; ready?: string; label?: string; waitText?: string; open?: (page: Page) => Promise<void> }

/** F1b option a: the in-run approval gate with Core's `approval_context.proposed_writes` (same shape as
 * run-proposed-writes.spec.ts), so the exact-writes panel, the unreadable alert and the batch with Approve held are
 * checked too, not only the default run page. */
const GATE_RUN = "run_support_4821"
const GATE_WRITE = {
  node_id: "write_deal",
  invoke_action: "hubspot.update_deal",
  arguments: { DEAL_ID: "9001", DEAL_PROPERTIES: { dealstage: "closedwon" }, note: "paid\u202Eexe.pdf", connector_id: "conn_1" },
  fingerprint: "a3f9c2e17b4d0e6f5a8b9c0d1e2f3a4b",
}
function gate(proposedWrites: unknown[], batch: unknown = null): Overrides {
  return {
    [`/api/runs/${GATE_RUN}`]: {
      body: {
        run: {
          id: GATE_RUN, workflow_id: "wf_deal_progress", workflow_name: "Pipeline progression", status: "awaiting_approval",
          environment: "production", triggered_by: "Objective", started_at: "2026-12-13T07:00:00Z",
          parameters: { approval_context: { node_id: "gate", proposed_writes: proposedWrites } },
        },
        steps: [
          { id: "stp_1", name: "Read deal", stepType: "source", status: "completed", orderIndex: 0 },
          { id: "stp_2", name: "Approve the update", stepType: "approval", status: "running", orderIndex: 1 },
        ],
      },
    },
    [`/api/workflows/runs/${GATE_RUN}/approval-batch`]: { body: { batch } },
  }
}
const GATE_BATCH = {
  batchId: "batch_1", runId: GATE_RUN, nodeId: "node_review", status: "pending",
  items: [
    { itemKey: "item_a", label: "Update deal 9001", status: "pending" },
    { itemKey: "item_b", label: "Update deal 9002", status: "pending" },
  ],
}
const CASES: Case[] = [
  { page: "home", who: "smbOwner" },
  { page: "goals", who: "smbOwner" },
  { page: "goal-detail", who: "smbMember" },
  { page: "plays", who: "smbOwner" },
  { page: "play-detail/pipeline_recovery", who: "smbOwner" },
  { page: "run-detail", who: "smbMember" },
  { page: "run-detail", who: "smbOwner", label: "proposed writes shown", extra: gate([GATE_WRITE]), waitText: "normally invisible" },
  { page: "run-detail", who: "smbOwner", label: "proposed writes unreadable", extra: gate([{ ...GATE_WRITE, fingerprint: undefined }]), waitText: "approving is paused" },
  { page: "run-detail", who: "smbOwner", label: "batch with Approve held", extra: gate([{ ...GATE_WRITE, node_id: undefined }], GATE_BATCH), waitText: "2 items to decide" },
  { page: "approvals", who: "enterpriseAdmin" },
  { page: "assignments", who: "mspOperatorInClient" },
  { page: "assignment-detail", who: "mspOperatorInClient" },
  { page: "ai", who: "smbMember", ready: "What can I do for you?" },
  { page: "billing-states", who: "smbOwner" },
  { page: "connectors", who: "enterpriseAdmin" },
  { page: "settings-enterprise?section=command-center", who: "enterpriseAdmin", extra: enterpriseReads },
  { page: "settings-roles", who: "enterpriseAdmin" },
  { page: "settings-security", who: "enterpriseAdmin" },
  { page: "audit", who: "enterpriseAdmin" },
  ...measuredGoalScreens,
]

/** Colour contrast is measured on rendered pixels, so an entrance animation (`gv-rise` fades from opacity 0) caught
 * mid-fade blends text toward the background and reports a contrast the finished page doesn't have. Wait for every
 * finite running animation to finish first; the final colours are then what axe checks. */
async function settleAnimations(page: Page) {
  // A card that arrives late starts its own fade after the others ended, so the page has to stay still for a moment.
  await page.evaluate(async () => {
    const moving = () =>
      document.getAnimations().filter((a) => (a.playState === "running" || a.pending) && Number.isFinite(a.effect?.getComputedTiming().endTime ?? Infinity))
    const until = Date.now() + 15_000
    for (let still = 0; still < 5; ) {
      if (Date.now() > until) throw new Error("The page never stopped moving, so its colours can't be measured")
      const now = moving()
      await new Promise((done) => setTimeout(done, 100))
      still = now.length || moving().length ? 0 : still + 1
    }
  })
}

async function axe(page: Page) {
  await page.addScriptTag({ path: axePath() })
  await settleAnimations(page)
  return page.evaluate(async (tags) => {
    const w = window as unknown as { axe: { run: (ctx: Document, opts: unknown) => Promise<{ violations: Array<{ id: string; impact: string | null; help: string; nodes: Array<{ target: unknown[] }> }> }> } }
    const r = await w.axe.run(document, { runOnly: { type: "tag", values: tags }, resultTypes: ["violations"] })
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, targets: v.nodes.slice(0, 5).map((n) => n.target.join(" ")) }))
  }, TAGS)
}

/** The same pages while their list is still on its way. Without this, the loading state is checked only when a slow
 * browser happens to be caught in it. */
const HELD = { body: {}, delayMs: 90_000 }
const LOADING: Array<{ page: string; who: Case["who"]; held: string; says: string }> = [
  { page: "assignments", who: "mspOperatorInClient", held: "/api/assignments", says: "Loading assignments" },
  { page: "goals", who: "smbOwner", held: "/api/goals", says: "Loading goals" },
  { page: "goal-detail", who: "smbOwner", held: "/api/goals/objectives/goal_overdue/progress", says: "Loading goal progress" },
  { page: "agents", who: "smbOwner", held: "/api/agents", says: "Loading agents" },
]

test.describe("Accessibility (axe-core, WCAG 2.2 A/AA) on fixture pages", () => {
  for (const c of CASES) {
    test(`${c.page}${c.label ? ` (${c.label})` : ""} as ${c.who}`, async ({ page }) => {
      await installOverrides(page, { ...persona[c.who], ...c.extra })
      await page.goto(`/e2e/shots/${c.page}`)
      await page.waitForLoadState("networkidle")
      const heading = c.ready ? page.getByRole("heading", { name: c.ready }) : page.locator("h1").first()
      await expect(heading).toBeVisible()
      if (c.waitText) await expect(page.getByText(c.waitText).first()).toBeVisible()
      await c.open?.(page)
      const violations = await axe(page)
      const serious = violations.filter((v) => v.impact === "serious" || v.impact === "critical")
      test.info().annotations.push({ type: "axe", description: JSON.stringify(violations) })
      expect(serious, JSON.stringify(serious, null, 2)).toEqual([])
    })
  }

  for (const c of LOADING) {
    test(`${c.page} while it is loading`, async ({ page }) => {
      await installOverrides(page, { ...persona[c.who], [c.held]: HELD })
      await page.goto(`/e2e/shots/${c.page}`)
      const placeholder = page.getByRole("img", { name: c.says, exact: true })
      await expect(placeholder).toBeVisible()
      const violations = await axe(page)
      await expect(placeholder).toBeVisible()
      expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical")).toEqual([])
    })
  }
})
