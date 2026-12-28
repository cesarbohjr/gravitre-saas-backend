// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { normalizeApproval } from "@web/components/approvals/decision-queue/model"
import { ApprovalDetail } from "../screens/ApprovalDetail"
import { applyPlatform } from "../lib/platform"
import { HELD } from "../lib/decide"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const write = normalizeApproval({
  id: "ap 1",
  title: "Update Jordan Lee in HubSpot",
  status: "pending",
  gate_type: "chat_connector_write",
  environment: "production",
  requested_by: "Ava",
  context: { action: "update_contact", label: "Update contact", integration: "hubspot", args: { lifecycle_stage: "Marketing qualified" }, risk_level: "medium" },
  policy: { source: "hitl_default", required_approvals: 1 },
})

let root: Root
let host: HTMLDivElement
type Over = Partial<{ held: boolean; online: boolean; busy: boolean; environment: string }>
const onDecide = vi.fn()
const openWeb = vi.fn()
function render(over: Over = {}) {
  act(() =>
    root.render(
      <ApprovalDetail
        approval={write}
        environment={over.environment ?? "production"}
        held={over.held ?? false}
        online={over.online ?? true}
        busy={over.busy ?? false}
        onBack={() => {}}
        onDecide={onDecide}
        openWeb={openWeb}
      />,
    ),
  )
}
const buttons = (label: string) => [...host.querySelectorAll("button")].filter((b) => b.textContent === label || b.getAttribute("aria-label") === label)
const button = (label: string) => buttons(label)[0] as HTMLButtonElement | undefined
const dialog = () => host.querySelector('[role="dialog"]') as HTMLElement | null

beforeEach(() => {
  onDecide.mockReset()
  openWeb.mockReset()
  host = document.createElement("div")
  document.body.append(host)
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  applyPlatform("ios")
})

describe("phone approval detail, native design", () => {
  it("shows Core's request: who asked, what will happen, the app, and a way to open it on gravitre.app", () => {
    render()
    expect(host.textContent).toContain("Ava asked")
    expect(host.textContent).toContain("Marketing qualified")
    expect(host.textContent).toContain("Why it's waiting")
    act(() => button("Open on gravitre.app")!.click())
    expect(openWeb).toHaveBeenCalledWith("/approvals?id=ap%201")
  })

  it("offers no Approve when Core says this person can't approve it, and still offers Reject", () => {
    act(() => root.render(<ApprovalDetail approval={{ ...write, viewerCanApprove: false }} environment="production" held={false} online busy={false} onBack={() => {}} onDecide={onDecide} openWeb={openWeb} />))
    expect(button("Approve")).toBeUndefined()
    expect(button("Reject")).toBeDefined()
    expect(host.textContent).not.toContain("Approving makes this change now")
  })

  it("Reject opens a labelled dialog with the reason box focused; there is only one Reject while it is open", () => {
    render()
    act(() => button("Reject")!.click())
    expect(dialog()!.getAttribute("aria-modal")).toBe("true")
    expect(document.getElementById(dialog()!.getAttribute("aria-labelledby")!)!.textContent).toBe("Reject change")
    expect(document.activeElement?.id).toBe("reject-reason")
    expect(buttons("Reject")).toHaveLength(1)
    expect(host.textContent).toContain("Nothing changes in HubSpot.")
    expect(host.querySelector(".detail-page")!.hasAttribute("inert")).toBe(true)
  })

  it("Cancel and Escape close the sheet without deciding, and focus goes back to Reject", () => {
    render()
    act(() => button("Reject")!.click())
    act(() => button("Cancel")!.click())
    expect(dialog()).toBeNull()
    expect(document.activeElement?.textContent).toBe("Reject")
    act(() => button("Reject")!.click())
    act(() => { dialog()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })) })
    expect(dialog()).toBeNull()
    expect(onDecide).not.toHaveBeenCalled()
  })

  it("Android draws the Material sheet: its own title, outlined field label, and Cancel as a text button", () => {
    applyPlatform("android")
    render()
    act(() => button("Reject")!.click())
    expect(document.getElementById(dialog()!.getAttribute("aria-labelledby")!)!.textContent).toBe("Reject this change?")
    expect(host.querySelector('label[for="reject-reason"]')!.textContent).toBe("Reason (optional)")
    expect(button("Cancel")!.className).toContain("text")
  })

  it("a held decision shows the hold and no Approve or Reject", () => {
    render({ held: true })
    expect(host.textContent).toContain(HELD)
    expect(button("Approve")).toBeUndefined()
    expect(button("Reject")).toBeUndefined()
  })

  it("offline, busy or another environment: Approve and Reject are disabled, in the bar and in the sheet", () => {
    render({ online: false })
    expect(button("Approve")!.disabled).toBe(true)
    expect(button("Reject")!.disabled).toBe(true)
    render({ environment: "staging" })
    expect(host.textContent).toContain("Decide it on gravitre.app")
    expect(button("Approve")!.disabled).toBe(true)
    render({ busy: true })
    expect(button("Approve")!.disabled).toBe(true)
  })

  it("the sheet's Reject is disabled when the phone goes offline while it is open", () => {
    render()
    act(() => button("Reject")!.click())
    render({ online: false })
    expect(button("Reject")!.disabled).toBe(true)
    expect(dialog()).not.toBeNull()
  })
})
