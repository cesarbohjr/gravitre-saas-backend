// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { RunChargesAdmin, type RunCharge } from "@/components/admin/run-charges-admin"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let container: HTMLDivElement
const settle = vi.fn().mockResolvedValue(undefined)
const charges: RunCharge[] = [
  { run_id: "run-1", org_id: "org-1", outcome: "refund_due", reason: "never started; charge already reported", created_at: "2026-12-28T00:00:00Z" },
  { run_id: "run-2", org_id: "org-2", outcome: "held", reason: "saved progress but no started step", created_at: "2026-12-28T00:00:00Z" },
]
const show = (rows: RunCharge[] | null) => act(() => root.render(<RunChargesAdmin charges={rows} busy={false} onSettle={settle} />))
beforeEach(() => { settle.mockClear(); container = document.body.appendChild(document.createElement("div")); root = createRoot(container) })
afterEach(() => { act(() => root.unmount()); container.remove() })

it("asks for the decision before a charge can be settled, one at a time", () => {
  show(charges)
  const [first, second] = [...container.querySelectorAll("button")]
  expect([first.disabled, second.disabled]).toEqual([true, true])
  const input = container.querySelector<HTMLInputElement>("input")!
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, " Refunded by hand ")
    input.dispatchEvent(new Event("input", { bubbles: true }))
  })
  expect([first.disabled, second.disabled]).toEqual([false, true])
  act(() => first.click())
  expect(settle.mock.calls).toEqual([["run-1", "Refunded by hand"]])
})

it("says when the list can't be read instead of saying nothing is waiting", () => {
  show(null)
  expect(container.textContent).toContain("couldn't be read")
  expect(container.textContent).not.toContain("No run charges")
  show([])
  expect(container.textContent).toContain("No run charges are waiting")
})
