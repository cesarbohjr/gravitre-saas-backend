// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { SWRConfig } from "swr"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ObjectiveProgress } from "@/lib/api"

const mocks = vi.hoisted(() => ({ preview: vi.fn(), create: vi.fn(), confirmTicket: vi.fn(), execute: vi.fn(), list: vi.fn(), push: vi.fn() }))
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>()
  return {
    ...actual,
    objectivesApi: { ...actual.objectivesApi, preview: mocks.preview, create: mocks.create, confirmTicket: mocks.confirmTicket, execute: mocks.execute },
    connectorsApi: { ...actual.connectorsApi, list: mocks.list },
  }
})
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: mocks.push }) }))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

import { ApiRequestError } from "@/lib/api"
import { ConfigureConnectorDialog } from "@/components/connectors/redesign/connector-dialogs"
import { MeasuredGoalDialog } from "@/components/goals/measured-goal-dialog"
import { ObjectivePlanActions } from "@/components/goals/objective-plan-actions"
import { ObjectiveTicketInput } from "@/components/goals/objective-ticket-input"
import { readGoalOptions } from "@/lib/goals/goal-options"

const SCOPE = { orgId: "org-a", environment: "production" }
const WORDS = "Raise SLA compliance to 95%"
const brief = (over: Record<string, unknown> = {}, candidates: Record<string, unknown>[] = []) => ({
  contract: { metricLabel: "SLA compliance", definition: "Tickets resolved in time", unit: "percent", target: { value: 95, relative: false }, baseline: { value: null, reason: "no_results" }, ...over },
  plan: {
    steps: [
      { playKey: "sla-rescue", name: "SLA Rescue", why: "Steps in early", movesPrimary: true, status: "ready", capabilityVendors: { ticket: "freshservice" }, approvals: [{ approval: "always" }], measurement: [{ afterHours: 24 }, { afterHours: 1 }] },
      { name: "No key" },
    ],
    strategyComparison: { candidates },
  },
  feasibility: { constraints: [{ kind: "connect", message: "Connect a phone system" }, { kind: "other", message: "Not this" }] },
})

describe("readGoalOptions", () => {
  it("reports only what Core sent", () => {
    expect(readGoalOptions(brief())).toEqual({
      kind: "ready", measure: "SLA compliance", counts: "Tickets resolved in time", target: "95%", relative: null,
      baseline: "No confirmed starting point yet. Gravitre needs confirmed results from your systems first.",
      options: [{ playKey: "sla-rescue", name: "SLA Rescue", why: "Steps in early", movesMain: true, ready: true, systems: ["Freshservice"], needsApproval: true, checkedAfterHours: 1, history: "No confirmed results from this option yet." }],
      unavailable: ["Connect a phone system"],
    })
  })
  it("a change is not shown as a level, and an unknown target stays unknown", () => {
    expect(readGoalOptions(brief({ target: { value: 24, requested: 20, relative: true } }))).toMatchObject({ target: "A 20% change from your starting point", relative: null })
    expect(readGoalOptions(brief({ target: { value: null, requested: 95, relative: true } }))).toMatchObject({ target: "A 95% change from your starting point", relative: "95%" })
    expect(readGoalOptions(brief({ target: {} }))).toMatchObject({ target: null })
    expect(readGoalOptions(brief({ unit: "minutes", target: { value: 30 }, baseline: { value: 45 } }))).toMatchObject({ target: "30 minutes", baseline: "Starting point: 45 minutes" })
  })
  it("past results are said as history, with how many there were", () => {
    const history = (decidedSamples: number, observedWinRate: number | null) =>
      readGoalOptions(brief({}, [{ playKey: "sla-rescue", decidedSamples, observedWinRate }])) as { options: { history: string }[] }
    expect(history(4, 0.75).options[0].history).toBe("75% of 4 confirmed results here met the goal. That is history, not a forecast.")
    expect(history(4, null).options[0].history).toBe("No confirmed results from this option yet.")
  })
  it("words Core can't measure become its question", () => {
    expect(readGoalOptions({ contract: { question: "Which result?" }, plan: {} })).toEqual({ kind: "clarify", question: "Which result?" })
  })
})

let root: Root
let host: HTMLDivElement
const onChanged = vi.fn()
const onOpenChange = vi.fn()
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
async function show(node: React.ReactNode) {
  await act(async () => root.render(<SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>{node}</SWRConfig>))
  await flush()
}
const text = () => document.body.textContent ?? ""
const button = (label: string) => Array.from(document.querySelectorAll("button")).find((b) => b.textContent === label)
async function click(label: string) {
  const b = button(label)
  if (!b) throw new Error(`Missing button: ${label}`)
  await act(async () => b.click())
  await flush()
}
function type(label: string, value: string) {
  const named = Array.from(document.querySelectorAll("label")).find((l) => l.textContent?.trim().startsWith(label))
  const el = named?.control as HTMLInputElement | null | undefined
  if (!el) throw new Error(`Missing field: ${label}`)
  act(() => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value")!.set!.call(el, value)
    el.dispatchEvent(new Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true }))
  })
}

beforeEach(() => {
  host = document.createElement("div")
  document.body.appendChild(host)
  root = createRoot(host)
  vi.resetAllMocks()
})
afterEach(() => {
  act(() => root.unmount())
  document.body.innerHTML = ""
})

describe("Set a measured goal", () => {
  const open = () => show(<MeasuredGoalDialog scope={SCOPE} open onOpenChange={onOpenChange} onChanged={onChanged} />)
  it("shows the options first, and saves only the words that were reviewed", async () => {
    mocks.preview.mockResolvedValue(brief())
    mocks.create.mockResolvedValue({ objectiveId: "g1" })
    await open()
    type("Your goal", `  ${WORDS} `)
    expect(button("Save this goal")).toBeUndefined()
    await click("Review options")
    expect(text()).toContain("SLA Rescue")
    expect(text()).toContain("Asks for approval before it changes anything")
    expect(mocks.create).not.toHaveBeenCalled()
    type("Your goal", "Something else")
    expect(button("Save this goal")).toBeUndefined()
    type("Your goal", WORDS)
    await click("Save this goal")
    expect(mocks.create.mock.calls).toEqual([[WORDS, SCOPE]])
    expect(mocks.push).toHaveBeenCalledWith("/goals/g1?saved=1")
  })
  it("a lost answer to saving is never sent again", async () => {
    mocks.preview.mockResolvedValue(brief())
    mocks.create.mockRejectedValue(new TypeError("Failed to fetch"))
    await open()
    type("Your goal", WORDS)
    await click("Review options")
    await click("Save this goal")
    expect(text()).toContain("couldn't confirm whether the goal was saved")
    expect(button("Save this goal")).toBeUndefined()
    expect(mocks.push).not.toHaveBeenCalled()
  })
  it("a refusal says why, and can be tried again", async () => {
    mocks.preview.mockResolvedValue(brief())
    mocks.create.mockRejectedValue(new ApiRequestError("Viewers can't add goals", 403, {}))
    await open()
    type("Your goal", WORDS)
    await click("Review options")
    await click("Save this goal")
    expect(text()).toContain("The goal wasn't saved.")
    expect(button("Save this goal")).toBeDefined()
  })
})

describe("Choose the ticket", () => {
  const progress = (over: Record<string, unknown> = {}) => ({
    objectiveId: "g1", revisionId: "r1", planHistory: [{ revision: 1, reason: "initial" }],
    plan: [{ playKey: "sla-rescue", name: "SLA Rescue", why: "", status: "ready", movesPrimary: true, capabilityActions: { ticket: "freshservice.tickets.update_status" } }], ...over,
  }) as unknown as ObjectiveProgress
  const open = (p = progress()) => show(<ObjectiveTicketInput progress={p} scope={SCOPE} onChanged={onChanged} />)
  beforeEach(() => mocks.list.mockResolvedValue({ connectors: [{ id: "c0", name: "CRM", type: "hubspot" }, { id: "c1", name: "Service desk", vendor: "freshservice" }] }))

  it("is offered only for a ready step that changes a ticket", async () => {
    await open(progress({ plan: [{ playKey: "x", name: "X", why: "", status: "ready", movesPrimary: true }] }))
    expect(text()).toBe("")
    expect(mocks.list).not.toHaveBeenCalled()
  })
  it("sends the one service desk, this revision and the ticket", async () => {
    mocks.confirmTicket.mockResolvedValue({ status: "prepared", revisionId: "r2" })
    await open()
    expect(button("Confirm this ticket")!.disabled).toBe(true)
    type("Ticket number", "4242")
    await click("Confirm this ticket")
    expect(mocks.confirmTicket.mock.calls).toEqual([["g1", { revisionId: "r1", playKey: "sla-rescue", connectorId: "c1", ticketId: 4242, targetStatus: 4 }, SCOPE]])
    expect(text()).toContain("Ticket 4242 will be set to Resolved after you start the plan and the change is approved.")
    expect(onChanged).toHaveBeenCalledTimes(1)
  })
  it.each([
    [() => mocks.confirmTicket.mockResolvedValue({ status: "clarification_required", reason: "Freshservice did not confirm the selected ticket" }), "Freshservice did not confirm the selected ticket. Nothing was saved."],
    [() => mocks.confirmTicket.mockRejectedValue(new ApiRequestError("Forbidden", 403, {})), "Only owners and admins can choose the ticket. Nothing was saved."],
    [() => mocks.confirmTicket.mockRejectedValue(new TypeError("Failed to fetch")), "couldn't confirm whether the ticket was saved"],
  ])("a ticket that wasn't saved is never said to be", async (answer, sentence) => {
    answer()
    await open()
    type("Ticket number", "999")
    await click("Confirm this ticket")
    expect(text()).toContain(sentence)
    expect(text()).not.toContain("will be set to")
  })
})

it("a plan with a confirmed ticket is started by its exact revision; any other plan as before", async () => {
  mocks.execute.mockResolvedValue({ objectiveId: "g1", started: [], steps: [] })
  const actions = (prepared: boolean) => (
    <ObjectivePlanActions objectiveId="g1" revisionId="r2" prepared={prepared} scope={SCOPE} hasReadyStep onChanged={onChanged} />
  )
  for (const [prepared, sent] of [[true, { revisionId: "r2" }], [false, undefined]] as const) {
    await show(<div key={String(prepared)}>{actions(prepared)}</div>)
    await click("Start ready steps")
    await click("Start steps")
    expect(mocks.execute.mock.lastCall?.[3]).toEqual(sent)
  }
})

describe("where Freshservice may change tickets", () => {
  const onSave = vi.fn()
  const open = (type_: string, deskScope: { workspaceId: number | null; clientId: number | null } | null = null) => show(
    <ConfigureConnectorDialog connector={{ id: "c1", name: "Desk", type: type_, deskScope } as never} open onOpenChange={onOpenChange} onSave={onSave} />,
  )
  beforeEach(() => onSave.mockResolvedValue(true))
  it("asks only Freshservice for it, and saves both numbers", async () => {
    await open("hubspot")
    expect(text()).not.toContain("Freshservice workspace ID")
    await open("freshservice")
    type("Freshservice workspace ID", "7")
    type("Freshservice client ID", "9")
    await click("Save changes")
    expect(onSave.mock.lastCall?.at(-1)).toMatchObject({ config: { freshservice_workspace_id: 7, freshservice_client_id: 9 } })
  })
  it("doesn't save half of it", async () => {
    await open("freshservice")
    type("Freshservice workspace ID", "7")
    const save = button("Save changes")
    if (save && !save.disabled) await click("Save changes")
    expect(onSave.mock.calls.some((c) => c.at(-1)?.config)).toBe(false)
  })
})
