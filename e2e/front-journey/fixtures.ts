import type { Page } from "@playwright/test"

/**
 * ISOLATED LOCAL FIXTURES. Not Codex's joined proof, not production data. Shapes follow the
 * contracts in source 032591ae (CR-3 objective_execution_scope.py, /api/auth/me _compute_me,
 * /api/settings/lite-membership, enterprise routes with require_admin). Nothing here invents a
 * route, field, receipt or successful result: every success shown is one the fixture states.
 */
export const ORG = "00000000-0000-0000-0000-000000000001" // the harness's selected org
export const MSP_ORG = "00000000-0000-0000-0000-0000000000aa"
/** A second ordinary organization. The harness org (ORG) is the app's legacy demo id, which it drops once a real list exists. */
export const CLIENT_ORG = "00000000-0000-0000-0000-0000000000c1"

export type Reply = { status?: number; body: unknown; /** Answer late, e.g. after a workspace switch. */ delayMs?: number }
export type Overrides = Record<string, Reply>

export function me(
  role: string | null,
  opts: { platformAdmin?: boolean; organizations?: Array<{ id: string; role: string }>; orgId?: string | null } = {},
) {
  return {
    user_id: "shot-user",
    org_id: opts.orgId === undefined ? ORG : opts.orgId,
    role,
    platformAdmin: opts.platformAdmin ?? false,
    organizations: opts.organizations ?? [{ id: ORG, name: "Northwind Logistics", role: role ?? "member" }],
    current_org: { id: ORG, name: "Northwind Logistics" },
    billing: { can_access_app: true, billing_status: "active", plan: "control" },
  }
}

export const persona = {
  smbMember: { "/api/auth/me": { body: me("member") }, "/api/settings/lite-membership": { body: { is_admin: false } } },
  smbOwner: { "/api/auth/me": { body: me("owner") }, "/api/settings/lite-membership": { body: { is_admin: true } } },
  /** Owner of the MSP's own org, member of the selected client org. */
  mspOperatorInClient: {
    "/api/auth/me": {
      body: me("member", {
        organizations: [
          { id: MSP_ORG, role: "owner" },
          { id: ORG, role: "member" },
        ],
      }),
    },
    "/api/settings/lite-membership": { body: { is_admin: false } },
  },
  /**
   * Owner in two ordinary organizations, starting in Harbor MSP, so a switch to Acme Dental is one the app keeps
   * (it reverts an organization the user isn't in, and drops the harness's legacy demo org once a real list exists).
   */
  ownerInTwo: {
    "/api/auth/me": {
      body: me("owner", { orgId: MSP_ORG, organizations: [{ id: MSP_ORG, role: "owner" }, { id: CLIENT_ORG, role: "owner" }] }),
    },
    "/api/organizations": {
      body: { organizations: [{ id: MSP_ORG, name: "Harbor MSP", role: "owner" }, { id: CLIENT_ORG, name: "Acme Dental", role: "owner" }] },
    },
    "/api/settings/lite-membership": { body: { is_admin: true } },
  },
  enterpriseAdmin: { "/api/auth/me": { body: me("admin") }, "/api/settings/lite-membership": { body: { is_admin: true } } },
} satisfies Record<string, Overrides>

export const suggestion = {
  id: "sug-fixture-1",
  suggestionType: "connect_connector",
  connectorType: "zendesk",
  title: "Connect your helpdesk",
  message: "Your team mentions helpdesk tickets in 14 runs this month.",
  evidence: {},
  confidence: 0.82,
  priority: 90,
  status: "open",
}

export const health = {
  score: 72,
  grade: "at_risk",
  dimensions: {
    connectorsLive: { score: 80, label: "Connector health", summary: "4 of 5 connectors live" },
    workflowSuccessRate: { score: 64, label: "Workflow success", summary: "64% of runs succeeded" },
  },
  risks: [],
  weights: { connectorsLive: 0.5, workflowSuccessRate: 0.5 },
  lookbackDays: 30,
  computedAt: "2026-12-08T08:00:00Z",
}

export const enterpriseReads: Overrides = {
  "/api/enterprise/integration-health": { body: health },
  "/api/enterprise/integration-health/history": { body: { snapshots: [], count: 0 } },
  "/api/enterprise/integration-suggestions": { body: { suggestions: [suggestion], count: 1 } },
}

/** A Goal's CR-3 progress with the run states Core writes today. */
export function goalProgress(over: { attributed?: Record<string, number>; status?: "available" | "partial" | "unavailable" }) {
  return {
    objectiveId: "goal_overdue",
    statement: "Resolve 95% of priority tickets within SLA this month",
    status: "active",
    metricKey: "sla_met_pct",
    target: 95,
    period: "month",
    current: 88,
    currentStatus: "verified",
    remaining: 7,
    metrics: [{ metricKey: "sla_met_pct", status: "verified", value: 88, unit: "percent", currency: null, verifiedResultCount: 3, assistedResultCount: 0, reason: null }],
    attributedToObjective: over.attributed ?? {},
    attributionStatus: over.status ?? "unavailable",
    actionsAwaitingVerification: 1,
    plan: [{ playKey: "ticket_triage", name: "Priority ticket triage", why: "Routes priority tickets for approval.", status: "ready", movesPrimary: true }],
    planHistory: [{ revision: 1, reason: "legacy_promotion" }],
    truthRule: "A ticket counts once the helpdesk shows it resolved inside its SLA.",
    linkedRecords: {
      status: "available",
      truncated: false,
      runs: [
        { runId: "run_pending", playRunId: "prun_1", playKey: "ticket_triage", status: "pending", approvalStatus: "pending_approval", approvals: [{ approvalId: "appr_1", status: "pending" }], viewerCanApprove: true, approvalsTruncated: false, verifiedOutcomes: [] },
        { runId: "run_rejected", playRunId: "prun_2", playKey: "ticket_triage", status: "cancelled", approvalStatus: "rejected", approvals: [{ approvalId: "appr_2", status: "rejected" }], approvalsTruncated: false, verifiedOutcomes: [] },
        { runId: "run_ticket", playRunId: "prun_3", playKey: "ticket_triage", status: "completed", approvalStatus: "approved", approvals: [{ approvalId: "appr_3", status: "approved" }], approvalsTruncated: false, verifiedOutcomes: [{ outcomeId: "out_1", receiptId: "rcpt_1", verifiedAt: "2026-12-08T07:30:00Z", result: "success" }] },
        { runId: "run_done", playRunId: "prun_4", playKey: "ticket_triage", status: "completed", approvalStatus: "not_required", approvals: [], approvalsTruncated: false, verifiedOutcomes: [] },
        { runId: "run_verifying", playRunId: "prun_5", playKey: "ticket_triage", status: "verifying", approvalStatus: "approved", approvals: [], approvalsTruncated: false, verifiedOutcomes: [] },
        { runId: "run_unknown", playRunId: "prun_6", playKey: "ticket_triage", status: "completed", approvalStatus: "not_required", approvals: [], approvalsTruncated: false, verifiedOutcomes: null },
      ],
    },
  }
}

/**
 * Layers per-test replies over the /e2e/shots harness. The harness patches window.fetch during
 * HTML parse; this wraps whatever it installs, answers listed "METHOD /path" or "/path" first,
 * and records every request so tests can prove nothing was retried.
 */
export async function installOverrides(page: Page, overrides: Overrides) {
  await page.addInitScript((initial: Overrides) => {
    const w = window as unknown as {
      __FJ: Overrides
      __FJ_CALLS: string[]
      __FJ_SCOPES: Array<{ call: string; org: string | null; env: string | null }>
      fetch: typeof fetch
    }
    w.__FJ = initial
    w.__FJ_CALLS = []
    w.__FJ_SCOPES = []
    const native = window.fetch.bind(window)
    let inner: typeof fetch | null = null
    let depth = 0
    const wrapped: typeof fetch = (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url
      let path = url
      try {
        path = new URL(url, window.location.origin).pathname
      } catch {
        // keep url
      }
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase()
      if (path.startsWith("/api/")) {
        w.__FJ_CALLS.push(`${method} ${path}`)
        // The workspace scope each request was sent with (the headers Core resolves org/env from).
        const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined))
        w.__FJ_SCOPES.push({ call: `${method} ${path}`, org: headers.get("x-org-id"), env: headers.get("x-environment") })
      }
      const hit = w.__FJ[`${method} ${path}`] ?? (method === "GET" ? w.__FJ[path] : undefined)
      if (hit) {
        // Snapshot the reply now: a later setReplies must not change an answer already in flight.
        const status = hit.status ?? 200
        const body = JSON.stringify(hit.body)
        const respond = () => new Response(body, { status, headers: { "content-type": "application/json" } })
        return hit.delayMs ? new Promise((resolve) => setTimeout(() => resolve(respond()), hit.delayMs)) : Promise.resolve(respond())
      }
      if (!inner || depth > 0) return native(input, init)
      depth += 1
      try {
        return inner(input, init)
      } finally {
        depth -= 1
      }
    }
    Object.defineProperty(window, "fetch", {
      configurable: true,
      get: () => wrapped,
      set: (value: typeof fetch) => {
        inner = value
      },
    })
  }, overrides)
}

export async function setReplies(page: Page, overrides: Overrides) {
  await page.evaluate((next) => {
    const w = window as unknown as { __FJ: Record<string, unknown> }
    Object.assign(w.__FJ, next)
  }, overrides)
}

export async function calls(page: Page, entry: string): Promise<number> {
  return page.evaluate((e) => (window as unknown as { __FJ_CALLS: string[] }).__FJ_CALLS.filter((c) => c === e).length, entry)
}

/** No horizontal scroll at this viewport. */
export async function noHorizontalOverflow(page: Page): Promise<{ scrollWidth: number; innerWidth: number }> {
  return page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }))
}

/**
 * Pixels by which the settled toast overlaps the mobile bottom nav: 0 when clear or when the nav
 * isn't shown, -1 when no toast is on screen. Waits until the toast stops moving (entry animation).
 */
export async function toastOverlapWithBottomNav(page: Page): Promise<number> {
  // Measure the toast at rest. Sonner slides it up from below the nav; on a slow runner that
  // motion can stall for over a second, so "unchanged for a while" is not "settled". Wait until
  // the toast is mounted and none of its CSS transitions or animations is still running, then
  // require the same position on consecutive frames.
  await page.waitForFunction(
    () => {
      const toast = document.querySelector("[data-sonner-toast]")
      if (!toast || toast.getAttribute("data-mounted") !== "true") return false
      return toast.getAnimations({ subtree: true }).every((a) => a.playState === "finished" || a.playState === "idle")
    },
    null,
    { timeout: 30_000 },
  )
  return page.evaluate(async () => {
    const frame = () => new Promise((resolve) => requestAnimationFrame(() => resolve(null)))
    const read = () => document.querySelector("[data-sonner-toast]")?.getBoundingClientRect() ?? null
    let last = read()
    for (let stable = 0, i = 0; stable < 3 && i < 120; i++) {
      await frame()
      const next = read()
      stable = last && next && next.top === last.top && next.bottom === last.bottom ? stable + 1 : 0
      last = next
    }
    if (!last) return -1
    const nav = document.querySelector("[data-mobile-bottom-nav]")
    if (!nav || getComputedStyle(nav).display === "none") return 0
    return Math.max(0, Math.round(last.bottom - nav.getBoundingClientRect().top))
  })
}

/** The org/environment headers each matching request was sent with, in order. */
export async function scopes(page: Page, call: string): Promise<Array<{ org: string | null; env: string | null }>> {
  return page.evaluate(
    (c) =>
      (window as unknown as { __FJ_SCOPES: Array<{ call: string; org: string | null; env: string | null }> }).__FJ_SCOPES
        .filter((s) => s.call === c)
        .map(({ org, env }) => ({ org, env })),
    call,
  )
}

/** Select a workspace the way the app does in this tab: storage, then the scope-changed event. */
export async function selectWorkspaceInThisTab(page: Page, org: { id: string; name: string }) {
  await page.evaluate((next) => {
    localStorage.setItem("gravitre:selectedOrg", JSON.stringify(next))
    window.dispatchEvent(new Event("gravitre:workspace-scope-changed"))
  }, org)
}

/** The organization this tab has selected now (after any correction the app made). */
export async function selectedOrgId(page: Page): Promise<string | null> {
  return page.evaluate(() => {
    try {
      return (JSON.parse(localStorage.getItem("gravitre:selectedOrg") ?? "null") as { id?: string } | null)?.id ?? null
    } catch {
      return null
    }
  })
}

/** The two screens a customer sets a measured goal on: the options dialog, and the ticket panel on the goal's page. */
export type OpenScreen = { page: string; who: "smbOwner"; label: string; extra: Overrides; open: (page: Page) => Promise<void> }
export const measuredGoalScreens: OpenScreen[] = [
  {
    page: "goals", who: "smbOwner", label: "measured goal dialog",
    extra: {
      "POST /api/goals/objectives/plan": { body: {
        contract: { metricLabel: "SLA compliance", definition: "Share of tickets resolved in time", unit: "percent", target: { value: 95, relative: false }, baseline: { value: null, reason: "none" } },
        plan: { steps: [
          { playKey: "sla-rescue", name: "SLA Rescue", why: "Steps in before a ticket misses its deadline.", movesPrimary: true, status: "ready", capabilityVendors: { ticket: "freshservice" }, approvals: [{ approval: "always" }] },
          { playKey: "stale", name: "Stale Ticket Recovery", why: "Finds tickets that stopped moving.", movesPrimary: false, status: "blocked" },
        ] },
        feasibility: { constraints: [{ kind: "connect", message: "Connect a phone system to add call coverage" }] },
      } },
    },
    open: async (page) => {
      await page.getByRole("button", { name: "Set a measured goal" }).click()
      await page.getByLabel("Your goal").fill("Raise SLA compliance to 95%")
      await page.getByRole("button", { name: "Review options" }).click()
      await page.getByTestId("goal-options").waitFor()
    },
  },
  {
    page: "goal-detail", who: "smbOwner", label: "ticket panel after a refusal",
    extra: {
      "/api/goals/objectives/goal_overdue/progress": { body: {
        ...goalProgress({ attributed: {}, status: "available" }), revisionId: "rev_1",
        plan: [{ playKey: "sla-rescue", name: "SLA Rescue", why: "Steps in early.", status: "ready", movesPrimary: true, capabilityActions: { ticket: "freshservice.tickets.update_status" } }],
      } },
      "/api/connectors": { body: { connectors: [{ id: "c1", name: "Service desk", type: "freshservice", vendor: "freshservice", status: "active" }] } },
      "POST /api/goals/objectives/goal_overdue/inputs/confirm": { body: { status: "clarification_required", reason: "Freshservice did not confirm the selected ticket" } },
    },
    open: async (page) => {
      await page.getByLabel("Ticket number").fill("999")
      await page.getByRole("button", { name: "Confirm this ticket" }).click()
      await page.getByText("Nothing was saved").waitFor()
    },
  },
]
