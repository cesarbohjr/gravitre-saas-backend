// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { BillingAlertsAdmin, type BillingAlert } from "@/components/admin/billing-alerts-admin"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let container: HTMLDivElement
const resolve = vi.fn().mockResolvedValue(undefined)
const show = (alerts: BillingAlert[]) => act(() => root.render(<BillingAlertsAdmin alerts={alerts} busy={false} onResolve={resolve} />))
beforeEach(() => { resolve.mockClear(); container = document.body.appendChild(document.createElement("div")); root = createRoot(container) })
afterEach(() => { act(() => root.unmount()); container.remove() })

it("shows what an alert is about and closes it only with a note", () => {
  show([
    { id: "a1", kind: "marketplace_transfer_unconfirmed", org_id: null, occurrences: 1, details: { payout_id: "p1", stripe_transfer_id: "tr_1" } },
    { id: "a2", kind: "stripe_webhook_failed", org_id: "org-2", occurrences: 3 },
  ])
  expect(container.textContent).toContain("payout id: p1 · stripe transfer id: tr_1")
  expect(container.textContent).toContain("Workspace org-2 · seen 3 times")
  const [first, second] = [...container.querySelectorAll("button")]
  expect([first.disabled, second.disabled]).toEqual([true, true])
  const input = container.querySelector<HTMLInputElement>("input")!
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, " Paid once, checked ")
    input.dispatchEvent(new Event("input", { bubbles: true }))
  })
  expect([first.disabled, second.disabled]).toEqual([false, true])
  act(() => first.click())
  expect(resolve.mock.calls).toEqual([["a1", "Paid once, checked", 1]])
})

it("says when nothing is open", () => {
  show([])
  expect(container.textContent).toContain("No unresolved billing alerts")
})
