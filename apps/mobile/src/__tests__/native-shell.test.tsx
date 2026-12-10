// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { scopeKey } from "@companion/recovery"
import { normalizeApproval, type Approval } from "@web/components/approvals/decision-queue/model"
import { Approvals, appBadge, rowLine, waitingFor } from "../screens/Approvals"
import { applyPlatform, detectPlatform } from "../lib/platform"
import { allowApprove } from "./helpers/lock"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

/** The founder's native design (2026-12-10): one brand, each platform's own components. */

const scope = scopeKey("org-1", "production")
const make = (id: string, title: string, risk: string, minutesAgo: number, integration = "gmail") =>
  normalizeApproval({
    id, title, status: "pending", gate_type: "chat_connector_write", environment: "production", requested_by_name: "Ava",
    requested_at: new Date(Date.now() - minutesAgo * 60_000).toISOString(),
    context: { action: "send_email", label: "Send email", integration, risk_level: risk },
    policy: { source: "hitl_default", required_approvals: 1 },
  })
let pending: Approval[]
let root: Root
let host: HTMLDivElement
const api = () => ({ approvals: vi.fn(async () => pending), approvalHistory: vi.fn(async () => [] as Approval[]), approve: vi.fn(), reject: vi.fn() })
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const titles = () => [...host.querySelectorAll(".ap-title")].map((t) => t.textContent)
const chip = (label: string) => [...host.querySelectorAll(".seg button")].find((b) => b.textContent?.startsWith(label)) as HTMLButtonElement

beforeEach(() => {
  pending = [make("a", "Post the pricing update", "low", 38), make("b", "Move Acme to Growth", "high", 120), make("c", "Update Jordan Lee", "medium", 2)]
  localStorage.clear(); host = document.createElement("div"); document.body.append(host); root = createRoot(host)
})
afterEach(() => { act(() => root.unmount()); host.remove(); applyPlatform("ios") })

describe("platform", () => {
  it("Android phones get Android components; everything else is drawn as iOS", () => {
    expect(detectPlatform("Mozilla/5.0 (Linux; Android 16; Pixel 10)")).toBe("android")
    expect(detectPlatform("Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X)")).toBe("ios")
    expect(detectPlatform("")).toBe("ios")
    expect(applyPlatform("android")).toBe("android")
    expect(document.documentElement.dataset.platform).toBe("android")
  })
})

describe("approvals list, native design", () => {
  it("lists oldest first, with who asked, how long ago and the risk; reports the count for the tab badge", async () => {
    const onCount = vi.fn()
    await act(async () => root.render(<Approvals api={api()} scope={scope} stillCurrent={() => true} confirmApprove={allowApprove} initiallyOnline onCount={onCount} />))
    await flush()
    expect(titles()).toEqual(["Move Acme to Growth", "Post the pricing update", "Update Jordan Lee"])
    expect(host.textContent).toContain("Ava · Connector write from chat")
    expect(host.textContent).not.toContain("Waiting 2 h")
    expect(host.textContent).toContain("High risk")
    expect(host.querySelector(".pill.risk-high")).not.toBeNull()
    expect(onCount).toHaveBeenLastCalledWith(3)
  })

  it("filters by risk without reloading, and says when nothing matches", async () => {
    const a = api()
    await act(async () => root.render(<Approvals api={a} scope={scope} stillCurrent={() => true} confirmApprove={allowApprove} initiallyOnline />))
    await flush()
    expect(chip("All").textContent).toBe("All 3")
    await act(async () => chip("Medium").click())
    expect(titles()).toEqual(["Update Jordan Lee"])
    expect(chip("Medium").getAttribute("aria-pressed")).toBe("true")
    await act(async () => chip("All").click())
    expect(titles()).toHaveLength(3)
    expect(a.approvals).toHaveBeenCalledTimes(1)
  })

  it("says when nothing matches the filter", async () => {
    pending = [make("c", "Update Jordan Lee", "medium", 2)]
    await act(async () => root.render(<Approvals api={api()} scope={scope} stillCurrent={() => true} confirmApprove={allowApprove} initiallyOnline />))
    await flush()
    await act(async () => chip("High").click())
    expect(host.textContent).toContain("Nothing matches.")
  })

  it("on Android, searches the list", async () => {
    applyPlatform("android")
    await act(async () => root.render(<Approvals api={api()} scope={scope} stillCurrent={() => true} confirmApprove={allowApprove} initiallyOnline />))
    await flush()
    const input = host.querySelector("#approval-search") as HTMLInputElement
    expect(input).not.toBeNull()
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!
    await act(async () => { set.call(input, "jordan"); input.dispatchEvent(new Event("input", { bubbles: true })) })
    expect(titles()).toEqual(["Update Jordan Lee"])
  })

  it("the second line says who asked and why; the wait isn't repeated, a deadline is", () => {
    const plain = make("x", "t", "low", 5)
    expect(rowLine(plain)).toBe("Ava · Connector write from chat")
    const why = normalizeApproval({ id: "w", title: "t", status: "pending", requested_by_name: "Ava", requested_at: new Date().toISOString(), context: { approval_reason: "Contact changes need approval" } })
    expect(rowLine(why)).toBe("Ava · Contact changes need approval")
    const late = normalizeApproval({ id: "l", title: "t", status: "pending", requested_by_name: "Otto", requested_at: new Date(Date.now() - 3 * 3600_000).toISOString(), sla_deadline: new Date(Date.now() - 3600_000).toISOString() })
    expect(rowLine(late)).toMatch(/^Otto · .* · SLA breached$/)
  })

  it("names the connector only when Gravitre knows it, and the wait only when it has a time", () => {
    expect(appBadge(make("x", "t", "low", 1, "gmail"))).toEqual({ short: "GM", name: "Gmail" })
    expect(appBadge(make("x", "t", "low", 1, "hubspot"))).toEqual({ short: "HS", name: "HubSpot" })
    expect(appBadge(make("x", "t", "low", 1, "no-such-tool"))).toBeNull()
    expect(waitingFor(make("x", "t", "low", 14))).toBe("14 min")
    expect(waitingFor(normalizeApproval({ id: "y", title: "t", status: "pending" }))).toBeNull()
  })
})
