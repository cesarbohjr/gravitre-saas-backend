// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const state = vi.hoisted(() => ({ answer: {} as { data?: unknown; error?: unknown }, key: null as unknown }))
vi.mock("swr", () => ({ default: (key: unknown) => { state.key = key; return key ? state.answer : {} } }))
vi.mock("@/lib/api", () => ({ accountIntelligenceApi: { goalMeasured: vi.fn() } }))
import { GoalMeasured } from "@/components/goals/goal-measured"
import { suggestGoal, takeSuggestedGoal } from "@/lib/goal-suggestion"

const measured = {
  metric: "Orders sent in time", title: "1 so far", text: "1 of 5 orders left in time so far. The goal was 4.", state: "under_way", value: 1, target: 4, total: 5,
  from: "2026-06-01T00:00:00Z", to: "2026-07-01T00:00:00Z", counted: "An order counts when it left by its date.", before: { value: 2, total: 6, from: "", to: "" },
}
let host: HTMLDivElement
let root: Root
const show = (workspace = "org:production") => act(async () => root.render(<GoalMeasured goalId="g1" workspace={workspace}><p>Entered by hand</p></GoalMeasured>))

beforeEach(() => { vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true); host = document.body.appendChild(document.createElement("div")); root = createRoot(host) })
afterEach(async () => { await act(async () => root.unmount()); host.remove(); vi.unstubAllGlobals() })

describe("a goal made from a briefing", () => {
  it("says what was counted in place of the progress entered by hand", async () => {
    state.answer = { data: { measured } }
    await show()
    for (const words of ["Orders sent in time", "1 so far", measured.text, measured.counted, "Before this goal: 2 of 6."]) expect(host.textContent).toContain(words)
    expect(host.textContent).not.toContain("Entered by hand")
  })

  it("keeps the last count when it can't be read again, and says so", async () => {
    state.answer = { data: { measured }, error: new Error("down") }
    await show()
    expect(host.textContent).toContain(measured.text)
    expect(host.textContent).toContain("couldn’t be refreshed")
  })

  it("leaves any other goal as it was, and never calls a failed read no result", async () => {
    state.answer = { data: { measured: null } }
    await show()
    expect(host.textContent).toBe("Entered by hand")
    state.answer = { error: new Error("down") }
    await show()
    expect(host.textContent).toContain("Entered by hand")
    expect(host.textContent).toContain("couldn’t be read")
    await show("")
    expect(state.key).toBeNull()
  })

  it("carries where it came from to the form", () => {
    sessionStorage.clear()
    suggestGoal({ objective: "Send them", area: "operations", metric: "Orders sent in time", briefing: { id: "b1", finding: "odoo:orders_at_risk" } })
    expect(takeSuggestedGoal()).toMatchObject({ briefing: { id: "b1", finding: "odoo:orders_at_risk" } })
  })
})
