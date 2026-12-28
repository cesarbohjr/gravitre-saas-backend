// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { SWRConfig, useSWRConfig } from "swr"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ObjectiveExecution, ObjectiveLinkedRun, ObjectiveProgress } from "@/lib/api"

const mocks = vi.hoisted(() => ({
  identity: { userId: "u1", workspace: JSON.stringify(["org-a", "production"]), key: "" } as
    | { userId: string; workspace: string; key: string }
    | null,
  progress: vi.fn(),
  execute: vi.fn(),
  replan: vi.fn(),
  legacy: vi.fn(),
}))

vi.mock("@/lib/use-approval-workspace", () => ({
  useApprovalWorkspace: () => ({ identity: mocks.identity, loading: false, signedIn: true }),
  useActiveWorkspaceScope: (identity: { workspace: string } | null) => {
    if (!identity) return { isCurrent: () => false, scope: undefined }
    const [orgId, environment] = JSON.parse(identity.workspace) as [string, string]
    return { isCurrent: () => true, scope: { orgId, environment } }
  },
}))
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>()
  return { ...actual, objectivesApi: { ...actual.objectivesApi, progress: mocks.progress, execute: mocks.execute, replan: mocks.replan } }
})
vi.mock("@/lib/fetcher", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/fetcher")>()
  return { ...actual, fetcher: mocks.legacy }
})
vi.mock("@/components/gravitre/app-shell", () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <main>{children}</main>,
}))
vi.mock("@/components/gravitre/illustration", () => ({ Illustration: () => null }))
vi.mock("@/components/gravitre/ai-workspace-provider", () => ({ usePublishGravitreAISelection: () => undefined }))
vi.mock("@/components/intelligence/ask-gravitre-summon-button", () => ({ AskGravitreSummonButton: () => null }))
vi.mock("next/navigation", () => ({ useParams: () => ({ id: "goal-1" }), usePathname: () => "/goals/goal-1", useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }))
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

import { ObjectiveGoalPage } from "@/components/goals/objective-goal-page"
import GoalDetailPage from "@/app/(app)/goals/[id]/page"
import { ApiRequestError } from "@/lib/api"

function run(over: Partial<ObjectiveLinkedRun> & { runId: string }): ObjectiveLinkedRun {
  return { playRunId: `p-${over.runId}`, status: "completed", approvalStatus: null, approvals: [], approvalsTruncated: false, verifiedOutcomes: [], ...over }
}

function progress(over: Partial<ObjectiveProgress> = {}): ObjectiveProgress {
  return {
    objectiveId: "goal-1",
    statement: "Recover overdue invoices",
    status: "active",
    metricKey: "invoices_collected",
    target: 10,
    period: "month",
    current: 4,
    currentStatus: "verified",
    remaining: 6,
    metrics: [
      { metricKey: "invoices_collected", status: "verified", value: 4, unit: "count", currency: null, verifiedResultCount: 4, assistedResultCount: 0 } as never,
    ],
    attributedToObjective: { invoices_collected: 0 },
    attributionStatus: "available",
    actionsAwaitingVerification: 0,
    plan: [{ playKey: "collect", name: "Collect overdue invoices", why: "", status: "ready", movesPrimary: true }],
    planHistory: [{ revision: 1, reason: "legacy_promotion" }],
    truthRule: "",
    linkedRecords: { status: "available", runs: [], truncated: false },
    ...over,
  }
}

let root: Root
let host: HTMLDivElement

async function render(node: React.ReactNode) {
  await act(async () => {
    root.render(<SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0, refreshInterval: 0 }}>{node}</SWRConfig>)
  })
  await act(async () => {
    await new Promise((r) => setTimeout(r, 0))
  })
}

const text = () => host.textContent ?? ""
const stat = (label: string) =>
  Array.from(host.querySelectorAll(".gl-stats div")).find((d) => d.querySelector("dt")?.textContent?.startsWith(label))?.querySelector("dd")?.textContent

beforeEach(() => {
  host = document.createElement("div")
  document.body.appendChild(host)
  root = createRoot(host)
  mocks.identity = { userId: "u1", workspace: JSON.stringify(["org-a", "production"]), key: "k-a" }
  mocks.progress.mockReset()
  mocks.execute.mockReset()
  mocks.replan.mockReset()
  mocks.legacy.mockReset()
  Element.prototype.scrollIntoView = vi.fn()
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  document.body.innerHTML = ""
})

describe("member strategy review", () => {
  it("keeps progress separate and sends only the reviewed proposal on explicit confirmation", async () => {
    const current = progress({ strategyReviewRequired: true, revisionId: "saved" })
    mocks.progress.mockResolvedValue(current)
    const proposal = {
      revisionId: "saved", fingerprint: "a".repeat(64), executionAuthorized: false,
      changes: [{ playKey: "collect", change: "added" }],
      steps: [{ playKey: "collect", name: "Collect invoices", status: "ready", capabilityVendors: { collect: "billing" },
        capabilityActions: { collect: "request" }, approvals: [{ capability: "collect", approval: "always" }] }],
    }
    mocks.replan.mockResolvedValueOnce({ changed: false, strategyProposal: proposal })
      .mockResolvedValueOnce({ changed: false, strategyProposal: proposal })
      .mockResolvedValueOnce({ changed: true, revision: 3 })
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    const click = async (label: string) => act(async () => {
      const button = Array.from(host.querySelectorAll("button")).find(b => b.textContent === label)
      if (!button) throw new Error(label)
      button.click()
      await new Promise(r => setTimeout(r, 0))
    })
    expect(text()).toContain("Progress alone does not show that the plan improved")
    await click("Re-check plan")
    expect(text()).toContain("Collect invoices")
    expect(text()).toContain("Collect · Billing · Request")
    expect(text()).toContain("Approval required")
    await click("Keep current strategy")
    expect(mocks.replan).toHaveBeenCalledTimes(1)
    expect(text()).not.toContain("Confirm strategy change")
    await click("Re-check plan")
    await click("Confirm strategy change")
    expect(mocks.replan).toHaveBeenCalledTimes(3)
    expect(mocks.replan).toHaveBeenLastCalledWith("goal-1", { orgId: "org-a", environment: "production" },
      { revisionId: "saved", fingerprint: proposal.fingerprint, confirmed: true })
    expect(mocks.execute).not.toHaveBeenCalled()
  })
})

describe("whether the plan can be started now", () => {
  const start = () => Array.from(host.querySelectorAll("button")).find((b) => b.textContent === "Start ready steps") as HTMLButtonElement
  const waiting = (over: Partial<ObjectiveLinkedRun> = {}) =>
    run({ runId: "r1", status: "pending_approval", playKey: "collect", planRevisionId: "rev-1", approvals: [{ approvalId: "a", status: "pending" }], ...over })
  const show = async (runs: ObjectiveLinkedRun[], over: Partial<ObjectiveProgress> = {}) => {
    mocks.progress.mockResolvedValue(progress({ revisionId: "rev-2", linkedRecords: { status: "available", runs, truncated: false }, ...over }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
  }
  /** The reason is tied to the button, so a screen reader hears it with the button's name. */
  const reason = () => host.querySelector(`#${start().getAttribute("aria-describedby")}`)?.textContent ?? ""

  it("control: with no run it can be started", async () => {
    await show([])
    expect(start().disabled).toBe(false)
  })
  it("an older request that can no longer start blocks it, and says to reject that one first", async () => {
    await show([waiting({ planChanged: true })])
    expect(start().disabled).toBe(true)
    expect(reason()).toContain("Open that run and reject it first")
  })
  it("a plan that already has a run can't be started twice", async () => {
    await show([waiting({ planRevisionId: "rev-2", status: "running", approvals: [] })])
    expect(start().disabled).toBe(true)
    expect(reason()).not.toBe("")
  })
  const ticketStep = (playKey: string, capabilityActions = {}) => ({ playKey, name: playKey, why: "", status: "ready" as const, movesPrimary: true, capabilityActions })
  const TICKET = { desk: "freshservice.tickets.update_status" }
  it("the only step still needs a ticket: nothing to start, and the button says why", async () => {
    await show([], { plan: [ticketStep("rescue", TICKET)] } as never)
    expect(start().disabled).toBe(true)
    expect(reason()).toContain("No ticket is chosen yet, so rescue won’t start")
  })
  it("another step can start without the ticket: the button works and still says what won't start", async () => {
    await show([], { plan: [ticketStep("rescue", TICKET), ticketStep("remind")] } as never)
    expect(start().disabled).toBe(false)
    expect(reason()).toContain("rescue won’t start")
  })
  it("an open run of a different Play doesn't block this one", async () => {
    await show([waiting({ playKey: "another" })])
    expect(start().disabled).toBe(false)
  })
  it("with several ready Plays, the one a person chose a ticket for decides", async () => {
    const plan = ["collect", "remind"].map((playKey) => ({ playKey, name: playKey, why: "", status: "ready" as const, movesPrimary: true }))
    await show([waiting({ planChanged: true })], { plan, confirmedInput: { playKey: "collect", action: "freshservice.tickets.update_status", ticketId: 4242, status: 4 } } as never)
    expect(start().disabled).toBe(true)
  })
})

describe("verified attribution", () => {
  it("names runs by their Play or the change asked for, and shows no id, key or internal word", async () => {
    const id = "d9e30a1f-4a54-4f52-8e3c-0a2dd81cf51a"
    mocks.progress.mockResolvedValue(progress({ linkedRecords: { status: "available", truncated: false,
      runs: [run({ runId: id, playKey: "collect_overdue", verifiedOutcomes: [{ outcomeId: "sla_met_pct", receiptId: "rcpt_9f3a", verifiedAt: "2026-12-08T10:00:00Z", result: "success" }] })] } } as never))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(host.querySelector(".gl-entry h3")?.textContent).not.toMatch(/_/)
    expect(text()).not.toMatch(/d9e30a1f|rcpt_|sla_met_pct|collect_overdue|\bCore\b|Nexus|ledger|Unknown/i)
  })

  it("shows a measured zero as zero", async () => {
    mocks.progress.mockResolvedValue(progress())
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(stat("From this goal")).toBe("0")
  })

  it("shows an unavailable total as unknown, never zero", async () => {
    mocks.progress.mockResolvedValue(progress({ attributionStatus: "unavailable", attributedToObjective: { invoices_collected: 0 } }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(stat("From this goal")).toBe("Not yet verified")
  })

  it("shows a positive incomplete total as incomplete, never as a bound", async () => {
    mocks.progress.mockResolvedValue(progress({ attributionStatus: "partial", attributedToObjective: { invoices_collected: 3 } }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(stat("From this goal")).toBe("3 · Incomplete")
    expect(text()).toContain("The total from this goal's runs is incomplete")
    expect(text()).toContain("may raise or lower it")
    expect(text()).not.toMatch(/at least|minimum/i)
  })

  it("shows a negative incomplete total as incomplete", async () => {
    mocks.progress.mockResolvedValue(progress({ attributionStatus: "partial", attributedToObjective: { invoices_collected: -2 } }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(stat("From this goal")).toBe("-2 · Incomplete")
    expect(text()).not.toMatch(/at least/i)
  })

  it("follows Core's signed total across zero between reads", async () => {
    mocks.progress.mockResolvedValueOnce(progress({ attributionStatus: "partial", attributedToObjective: { invoices_collected: 2 } }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(stat("From this goal")).toBe("2 · Incomplete")
    // A later read after a negative adjustment: the page shows Core's new total, never keeps 2 as a floor.
    mocks.progress.mockResolvedValueOnce(progress({ attributionStatus: "available", attributedToObjective: { invoices_collected: -1 } }))
    mocks.replan.mockResolvedValue({ objectiveId: "goal-1", changed: false })
    const recheck = Array.from(host.querySelectorAll("button")).find((b) => b.textContent === "Re-check plan") as HTMLButtonElement
    await act(async () => {
      recheck.click()
      await new Promise((r) => setTimeout(r, 0))
    })
    await act(async () => {
      await new Promise((r) => setTimeout(r, 0))
    })
    expect(mocks.progress).toHaveBeenCalledTimes(2)
    expect(stat("From this goal")).toBe("-1")
  })

  it("marks a total incomplete when Core truncated the linked records", async () => {
    mocks.progress.mockResolvedValue(
      progress({ attributionStatus: "partial", attributedToObjective: { invoices_collected: 7 }, linkedRecords: { status: "available", runs: [], truncated: true } }),
    )
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(stat("From this goal")).toBe("7 · Incomplete")
    expect(text()).toContain("Showing the newest 50 runs")
  })

  it("shows a missing metric as unknown", async () => {
    mocks.progress.mockResolvedValue(progress({ attributedToObjective: {} }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(stat("From this goal")).toBe("Not yet verified")
  })
})

describe("goal plan revisions", () => {
  it("shows Core's current explanation only on the current revision", async () => {
    const explanation = "The order changed. Too few eligible outcomes remained to rank the Plays by past results. The reason for the drop is unknown."
    mocks.progress.mockResolvedValue(progress({
      planHistory: [
        { revision: 2, reason: "requested", explanation },
        { revision: 1, reason: "initial" },
      ],
    }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    const rows = host.querySelectorAll(".gl-revisions li")
    expect(rows[0]?.textContent).toBe(`Revision 2: ${explanation} (current)`)
    expect(rows[1]?.textContent).toBe("Revision 1: First plan")
  })

  it("shows verified shortfalls and ranking changes using Core's recorded reasons", async () => {
    mocks.progress.mockResolvedValue(progress({
      planHistory: [
        { revision: 6, reason: "unrecognized" },
        { revision: 5, reason: "behind_proposed_target" },
        { revision: 4, reason: "proposed_target_missed" },
        { revision: 3, reason: "verified_evidence_order" },
        { revision: 2, reason: "behind_target" },
        { revision: 1, reason: "target_missed" },
      ],
    }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(text()).toContain("Verified progress fell behind the target pace")
    expect(text()).toContain("Verified results fell short at the end of the measurement window")
    expect(text()).toContain("Verified progress fell behind the proposed target")
    expect(text()).toContain("Verified results fell short of the proposed target")
    expect(text()).toContain("Verified outcomes changed the order of the recommended Plays")
    expect(text()).toContain("Reason not recorded")
  })

  it("names the reasons Core's scheduled review saves without claiming cause or a met target", async () => {
    mocks.progress.mockResolvedValue(progress({
      planHistory: [
        { revision: 4, reason: "dated_outcome_verdict" },
        { revision: 3, reason: "verified_strategy_change" },
        { revision: 2, reason: "below_target" },
        { revision: 1, reason: "initial" },
      ],
    }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    const history = text()
    expect(history).toContain("Revision 4: The measurement window closed and its verified result was recorded (current)")
    expect(history).toContain("Revision 3: Verified outcomes from comparable Plays changed the recommended order")
    expect(history).toContain("Revision 2: Verified progress was below the target")
    expect(history).not.toContain("Reason not recorded")
    expect(history).not.toMatch(/target (was )?(met|reached)|because of|caused/i)
  })
})

describe("ledger from linked records", () => {
  it("lists Core's runs with honest labels and links", async () => {
    mocks.progress.mockResolvedValue(
      progress({
        linkedRecords: {
          status: "available",
          truncated: true,
          runs: [
            run({ runId: "r-approve", status: "awaiting_approval", approvals: [{ approvalId: "ap-1", status: "pending" }], viewerCanApprove: true }),
            run({ runId: "r-ok", verifiedOutcomes: [{ outcomeId: "o1", receiptId: "rc1", verifiedAt: "2026-12-01T10:00:00Z", result: "success" }] }),
            run({ runId: "r-done" }),
            run({ runId: "r-fail", status: "failed", verifiedOutcomes: null }),
          ],
        },
      }),
    )
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    const entries = Array.from(host.querySelectorAll(".gl-entry"))
    expect(entries.map((e) => e.getAttribute("data-kind"))).toEqual(["approval", "verified", "run_finished", "failed"])
    expect(entries[0].querySelector("h3 a")?.getAttribute("href")).toBe("/runs/r-approve")
    expect(entries[1].querySelector("h3 a")?.getAttribute("href")).toBe("/runs/r-ok")
    expect(entries[2].textContent).toContain("Run finished. No confirmed change")
    expect(text()).toContain("Showing the newest 50 runs")
    // The single next step points at the pending decision.
    expect(host.querySelector(".gl-next a")?.getAttribute("href")).toBe("/runs/r-approve")
  })

  it.each([[true, "Waiting on you", "/approvals?id=r1"], [false, "Waiting for an approver", "/runs/r1"], [null, "Waiting for a decision", "/runs/r1"]] as const)(
    "names whose decision it is from Core's answer (%s)", async (viewerCanApprove, title, href) => {
      mocks.progress.mockResolvedValue(progress({ linkedRecords: { status: "available", truncated: false,
        runs: [run({ runId: "r1", status: "pending_approval", approvalStatus: "pending_approval", approvals: [{ approvalId: "ap-1", status: "pending" }], viewerCanApprove })] } }))
      await render(<ObjectiveGoalPage goalId="goal-1" />)
      const entry = host.querySelector(".gl-entry h3 a")
      expect([host.querySelector(".gl-badge")?.textContent, entry?.getAttribute("href")]).toEqual([title, href])
      expect(/waiting on you|needs you|until you approve/i.test(text())).toBe(viewerCanApprove === true)
    },
  )

  it("labels a failed outcome without a delta as unsuccessful, and a run without proof as unknown", async () => {
    mocks.progress.mockResolvedValue(
      progress({
        attributedToObjective: {},
        linkedRecords: {
          status: "available",
          truncated: false,
          runs: [
            run({ runId: "r-fail", verifiedOutcomes: [{ outcomeId: "o9", receiptId: "rc9", verifiedAt: "2026-12-02T10:00:00Z", result: "failure" }] }),
            run({ runId: "r-noproof", verifiedOutcomes: null }),
            run({ runId: "r-done", verifiedOutcomes: [] }),
          ],
        },
      }),
    )
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    const entries = Array.from(host.querySelectorAll(".gl-entry"))
    expect(entries.map((e) => e.getAttribute("data-kind"))).toEqual(["verified_failure", "evidence_unavailable", "run_finished"])
    expect(entries[0].textContent).toContain("Didn’t succeed")
    expect(entries[0].textContent).toContain("The connected app shows it didn't succeed")
    // Finished but unverified: not a success, not a failure, and not counted.
    expect(entries[1].textContent).toContain("Run finished. Not verified yet")
    expect(entries[1].textContent).toContain("Not confirmed yet. That doesn't mean it failed")
    expect(entries[1].textContent).not.toMatch(/verified success|verified as unsuccessful|confirmed by the source system/i)
    expect(entries[2].textContent).toContain("No confirmed change")
    expect(text()).not.toMatch(/no change/i)
    // No measurement from Core: unknown, not zero.
    expect(stat("From this goal")).toBe("Not yet verified")
  })

  it("says the runs can't be read instead of showing an empty ledger", async () => {
    mocks.progress.mockResolvedValue(progress({ linkedRecords: { status: "unavailable", runs: [], truncated: false } }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(text()).toContain("Couldn’t read this goal’s runs right now")
    expect(text()).not.toContain("No runs for this goal yet")
  })

  it("filters to problems", async () => {
    mocks.progress.mockResolvedValue(
      progress({ linkedRecords: { status: "available", truncated: false, runs: [run({ runId: "a" }), run({ runId: "b", status: "failed" })] } }),
    )
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    const problems = Array.from(host.querySelectorAll(".gl-filter")).find((b) => b.textContent?.startsWith("Problems")) as HTMLButtonElement
    await act(async () => problems.click())
    expect(problems.getAttribute("aria-pressed")).toBe("true")
    expect(host.querySelectorAll(".gl-entry")).toHaveLength(1)
  })
})

describe("one receipt is one write (LOCAL FIXTURE, Core's linkedRecords shape)", () => {
  const ok = (outcomeId: string, receiptId: string) => ({ outcomeId, receiptId, verifiedAt: "2026-12-08T10:00:00Z", result: "success" as const })

  it("several outcomes (metrics) on one receipt read as one write, not several", async () => {
    mocks.progress.mockResolvedValue(
      progress({ linkedRecords: { status: "available", truncated: false, runs: [run({ runId: "r-one", verifiedOutcomes: [ok("sla_met_pct", "rc1"), ok("tickets_triaged", "rc1"), ok("first_response_min", "rc1")] })] } }),
    )
    await render(<ObjectiveGoalPage id="obj-1" />)
    expect(text()).toContain("Confirmed in the connected app")
    expect(text()).not.toMatch(/[23] (results verified|changes confirmed)/)
  })

  it("control: two receipts are two writes", async () => {
    mocks.progress.mockResolvedValue(
      progress({ linkedRecords: { status: "available", truncated: false, runs: [run({ runId: "r-two", verifiedOutcomes: [ok("o1", "rc1"), ok("o2", "rc2")] })] } }),
    )
    await render(<ObjectiveGoalPage id="obj-1" />)
    expect(text()).toContain("2 results verified")
    expect(text()).not.toContain("not 2")
  })
})

describe("workspace isolation", () => {
  it("reads with the active workspace and refetches on a switch", async () => {
    mocks.progress.mockImplementation(async (_id: string, scope: { orgId: string }) =>
      progress({ statement: scope.orgId === "org-a" ? "Goal in A" : "Goal in B" }),
    )
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(mocks.progress).toHaveBeenLastCalledWith("goal-1", { orgId: "org-a", environment: "production" })
    expect(host.querySelector("h1")?.textContent).toBe("Goal in A")

    mocks.identity = { userId: "u1", workspace: JSON.stringify(["org-b", "staging"]), key: "k-b" }
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(mocks.progress).toHaveBeenLastCalledWith("goal-1", { orgId: "org-b", environment: "staging" })
    expect(host.querySelector("h1")?.textContent).toBe("Goal in B")
  })

  it("reads nothing while signed out", async () => {
    mocks.identity = null
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(mocks.progress).not.toHaveBeenCalled()
  })
})

async function startSteps() {
  const trigger = Array.from(host.querySelectorAll("button")).find((b) => /start/i.test(b.textContent ?? "") && b.closest("#plan-actions")) as HTMLButtonElement
  await act(async () => trigger.click())
  const confirm = Array.from(document.querySelectorAll("button")).find((b) => b.textContent === "Start steps") as HTMLButtonElement
  await act(async () => {
    confirm.click()
    await new Promise((r) => setTimeout(r, 0))
  })
}

describe("Goal measurement eligibility", () => {
  it("separates a partner action that targets the KPI from source verification", async () => {
    mocks.progress.mockResolvedValue(progress({
      plan: [{ playKey: "sla-rescue", name: "SLA Rescue", why: "Review", status: "ready",
        movesPrimary: true, measurementEligibility: "supporting" }],
    }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(text()).toContain("Supports this goal. Its results aren’t counted here.")
    expect(text()).not.toContain("Counts only after its result is verified")
  })

  it("keeps advice visible without promising progress or offering a start", async () => {
    mocks.progress.mockResolvedValue(progress({
      plan: [{ playKey: "deal-risk-review", name: "Deal Risk Review", why: "Follow up", status: "ready",
        movesPrimary: false, measurementEligibility: "advisory" }],
    }))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(text()).toContain("Deal Risk Review")
    expect(text()).toContain("Advice only")
    expect(text()).not.toContain("Works on this goal directly")
    const start = Array.from(host.querySelectorAll<HTMLButtonElement>("#plan-actions button")).find(b => b.textContent === "Start ready steps")
    expect(start?.disabled).toBe(true)
    expect(mocks.execute).not.toHaveBeenCalled()
  })
})

describe("starting the plan (CR-7)", () => {
  it("shows Core's per-step answer, including a plan-level refusal", async () => {
    mocks.progress.mockResolvedValue(progress())
    const answer: ObjectiveExecution = {
      objectiveId: "goal-1",
      started: [],
      steps: [{ state: "clarification_required", reason: { code: "binding_awaits_approval_integration", message: "Inputs aren't attached yet." } }],
    }
    mocks.execute.mockResolvedValue(answer)
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    await startSteps()
    const result = host.querySelector("[data-testid=objective-execution]")
    expect(result?.textContent).toContain("No step started")
    expect(result?.textContent).toContain("This plan")
    expect(result?.textContent).toContain("the confirmed inputs can't run yet")
  })

  it("reports an earlier attempt's runs without claiming a new start", async () => {
    mocks.progress.mockResolvedValue(progress())
    mocks.execute.mockResolvedValue({
      objectiveId: "goal-1",
      started: [],
      steps: [
        { playKey: "collect", name: "Collect overdue invoices", state: "existing_execution", playRunId: "pr1", runStatus: "running" },
        { playKey: "remind", name: "Send reminders", state: "not_replayed" },
      ],
    })
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    await startSteps()
    expect(text()).toContain("Your earlier attempt already started this plan")
    expect(text()).not.toMatch(/\d runs? started/)
  })

  it("reuses the attempt key only when the outcome is unknown", async () => {
    mocks.progress.mockResolvedValue(progress())
    mocks.execute.mockRejectedValueOnce(new TypeError("Failed to fetch"))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    await startSteps()
    expect(text()).toContain("couldn't confirm whether the steps started")
    const firstKey = mocks.execute.mock.calls[0][2]

    mocks.execute.mockRejectedValueOnce(new ApiRequestError("Viewer cannot execute objectives", 403, {}))
    await startSteps()
    expect(mocks.execute.mock.calls[1][2]).toBe(firstKey)
    expect(text()).toContain("Your role can't start this plan")

    mocks.execute.mockResolvedValueOnce({ objectiveId: "goal-1", started: ["collect"], steps: [{ playKey: "collect", name: "Collect", state: "started", runStatus: "running" }] })
    await startSteps()
    expect(mocks.execute.mock.calls[2][2]).not.toBe(firstKey)
    expect(text()).toContain("1 run started")
    expect(mocks.execute).toHaveBeenCalledTimes(3)
    for (const call of mocks.execute.mock.calls) expect(call[1]).toEqual({ orgId: "org-a", environment: "production" })
  })

  it("treats a refused send (workspace changed) as nothing started", async () => {
    mocks.progress.mockResolvedValue(progress())
    mocks.execute.mockRejectedValueOnce(new Error("Your workspace or environment changed. Review the request again."))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    await startSteps()
    expect(text()).toContain("Your workspace or environment changed")
    expect(text()).not.toContain("couldn't confirm")
  })
})

describe("Goal route", () => {
  it("renders the verified Goal page for a canonical goal, with no objective URL", async () => {
    mocks.legacy.mockResolvedValue({ goal: { id: "goal-1", objective: "Recover overdue invoices", category: "objective" } })
    mocks.progress.mockResolvedValue(progress())
    await render(<GoalDetailPage />)
    expect(mocks.legacy.mock.calls[0][1]).toEqual({ workspaceScope: { orgId: "org-a", environment: "production" } })
    expect(host.querySelector("#ledger")).not.toBeNull()
    expect(host.innerHTML).not.toContain("/objectives/")
  })

  it("keeps the legacy detail for other goals", async () => {
    mocks.legacy.mockResolvedValue({ goal: { id: "goal-1", objective: "Write a better onboarding guide", category: "operations" } })
    await render(<GoalDetailPage />)
    expect(host.querySelector("#ledger")).toBeNull()
    expect(mocks.progress).not.toHaveBeenCalled()
    expect(text()).toContain("Plan milestones")
  })
})

describe("load failures read plainly (7658146021)", () => {
  const DB_TEXT = "Cannot coerce the result to a single JSON object"
  const retryButton = () => Array.from(host.querySelectorAll("button")).find((b) => /try again|retry/i.test(b.textContent ?? ""))

  it("legacy Goal route: an ordinary not-found Goal gets a plain message, no database text, no retry", async () => {
    const { ApiError } = await import("@/lib/fetcher")
    mocks.legacy.mockRejectedValue(new ApiError(DB_TEXT, 404))
    await render(<GoalDetailPage />)
    expect(text()).toContain("Goal not found")
    expect(text()).toContain("This goal isn't in the workspace you're using.")
    expect(host.innerHTML).not.toContain(DB_TEXT)
    expect(host.querySelector('[data-testid="goal-load-error"]')?.getAttribute("data-error-status")).toBe("404")
    expect(retryButton()).toBeUndefined()
    // The refusal stands: nothing about the goal is shown.
    expect(text()).not.toContain("Plan milestones")
    expect(mocks.progress).not.toHaveBeenCalled()
  })

  it("canonical Goal page: a not-found read is plain too, and the announcer says it could not load", async () => {
    const { ApiError } = await import("@/lib/fetcher")
    mocks.progress.mockRejectedValue(new ApiError(DB_TEXT, 404))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(text()).toContain("Goal not found")
    expect(host.innerHTML).not.toContain(DB_TEXT)
    expect(host.querySelector('[data-testid="goal-announcer"]')?.textContent).toBe("Could not load this goal.")
    expect(retryButton()).toBeUndefined()
    expect(host.querySelector("#ledger")).toBeNull()
  })

  it("a refused Goal (403) says there is no access, without the server's words", async () => {
    const { ApiError } = await import("@/lib/fetcher")
    mocks.legacy.mockRejectedValue(new ApiError("Not a member of the requested organization", 403))
    await render(<GoalDetailPage />)
    expect(text()).toContain("You no longer have access to this workspace. Nothing was done.")
    expect(text()).not.toContain("Not a member of the requested organization")
    expect(host.querySelector('[data-testid="goal-load-error"]')?.getAttribute("data-error-status")).toBe("403")
  })

  it("a Goal already on the page is taken off it when a refresh is refused, and kept when Core is only down", async () => {
    const { ApiError } = await import("@/lib/fetcher")
    let refreshAll: () => Promise<unknown> = async () => undefined
    const Refresh = () => {
      const { mutate } = useSWRConfig()
      refreshAll = () => mutate(() => true)
      return null
    }
    const refresh = async () => { await act(async () => { await refreshAll().catch(() => undefined); await Promise.resolve() }) }
    mocks.progress.mockResolvedValue(progress())
    await render(<><Refresh /><ObjectiveGoalPage goalId="goal-1" /></>)
    const statement = progress().statement
    expect(text()).toContain(statement)
    mocks.progress.mockRejectedValue(new ApiError("down", 503))
    await refresh()
    expect(text()).toContain(statement)
    mocks.progress.mockRejectedValue(new ApiError("Not a member of the requested organization", 403))
    await refresh()
    expect(text()).not.toContain(statement)
    expect(host.querySelector("#ledger")).toBeNull()
    expect(text()).toContain("You no longer have access to this workspace. Nothing was done.")
  })

  it("a server failure keeps Try again, with plain words", async () => {
    const { ApiError } = await import("@/lib/fetcher")
    mocks.progress.mockRejectedValue(new ApiError('relation "objective_progress" does not exist', 500))
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    expect(text()).toContain("Gravitre couldn't load this goal right now.")
    expect(text()).not.toContain("relation")
    expect(retryButton()).toBeDefined()
  })
})

describe("explicit Goal start", () => {
  it("retries only the named revision and decision after an uncertain start", async () => {
    mocks.progress.mockResolvedValue(progress({ revisionId: "rev", singlePlayDecisions: { collect: "decision" } }))
    mocks.execute.mockRejectedValueOnce(new TypeError("Failed to fetch"))
    mocks.execute.mockResolvedValueOnce({ objectiveId: "goal-1", started: [],
      steps: [{ playKey: "collect", state: "existing_execution" }] })
    await render(<ObjectiveGoalPage goalId="goal-1" />)
    const click = async (label: string) => {
      const button = Array.from(document.querySelectorAll("button")).find(b => b.textContent === label)
      expect(button).toBeDefined()
      await act(async () => { button!.click(); await new Promise(r => setTimeout(r, 0)) })
    }
    await click("Start only this Play")
    await click("Start selected Play")
    await click("Retry only Collect overdue invoices")
    await click("Start selected Play")
    expect(mocks.execute).toHaveBeenCalledTimes(2)
    expect(mocks.execute.mock.calls[0]).toEqual(["goal-1", { orgId: "org-a", environment: "production" },
      expect.any(String), { revisionId: "rev", playKey: "collect", decisionId: "decision" }])
    expect(mocks.execute.mock.calls[1]).toEqual(mocks.execute.mock.calls[0])
  })
})
