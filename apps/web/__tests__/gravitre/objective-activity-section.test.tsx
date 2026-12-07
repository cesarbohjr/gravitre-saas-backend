// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"

const swr = vi.hoisted(() => ({ data: undefined as unknown, error: undefined as unknown, key: "" }))
vi.mock("swr", () => ({ default: (key: string) => ((swr.key = key), { data: swr.data, error: swr.error, mutate: vi.fn() }) }))
vi.mock("next/link", () => ({ default: ({ children, href, className }: { children: React.ReactNode; href: string; className?: string }) => <a href={href} className={className}>{children}</a> }))
vi.mock("@/lib/api", () => ({ objectivesApi: {} }))
import { ObjectiveActivitySection } from "@/components/objectives/objective-activity-section"

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
let root: Root | undefined
let container: HTMLDivElement
afterEach(async () => {
  if (root) await act(async () => root?.unmount())
  root = undefined
  container?.remove()
  swr.data = undefined
  swr.error = undefined
})
async function render(orgId = "org-a") {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  await act(async () => root?.render(<ObjectiveActivitySection objectiveId="obj-1" orgId={orgId} unit="currency" currency="USD" stepNames={{ stalled_deal_recovery: "Recover stalled deals" }} />))
  return container.textContent ?? ""
}

describe("objective approvals, runs and results", () => {
  it("is keyed by workspace", async () => {
    await render("org-b")
    expect(swr.key).toBe("objective-activity:org-b:obj-1")
  })

  it("points to Activity and Approvals while Core does not serve the reads, inventing nothing", async () => {
    swr.data = { state: "unavailable" }
    const text = await render()
    expect(text).toContain("Runs started for this objective appear in Activity")
    expect(text).not.toMatch(/No runs yet|Verified/)
  })

  it("never presents a finished run as the objective moving, and values only verified results", async () => {
    swr.data = {
      state: "available",
      approvals: [{ id: "a1", title: null }, { id: "a2", title: null }],
      runs: [{ playRunId: "r1", playKey: "stalled_deal_recovery", status: "completed", startedAt: null, finishedAt: null }],
      outcomes: [
        { outcomeId: "o1", playRunId: "r1", verificationStatus: "verified", confidence: 0.9, value: 12000, verifiedAt: null, sourceUrl: "https://crm.example.com/deal/1" },
        { outcomeId: "o2", playRunId: "r1", verificationStatus: "awaiting_verification", confidence: null, value: 99999, verifiedAt: null, sourceUrl: null },
      ],
    }
    const text = await render()
    expect(text).toContain("2 decisions are waiting for approval")
    expect(text).toContain("Recover stalled deals")
    expect(text).toContain("Steps finished")
    expect(text).toContain("It does not mean the objective moved")
    expect(text).toContain("Verified in the source system")
    expect(text).toMatch(/\$12,000/)
    expect(text).toContain("Done, awaiting verification")
    expect(text).not.toMatch(/99,999/)
    const link = container.querySelector('a[href="https://crm.example.com/deal/1"]')
    expect(link?.getAttribute("rel")).toBe("noopener noreferrer")
    expect(link?.textContent).toContain("opens in a new tab")
  })

  it("says nothing has started when Core reports no runs", async () => {
    swr.data = { state: "available", approvals: [], runs: [], outcomes: [] }
    const text = await render()
    expect(text).toContain("No runs yet. Nothing has started for this objective.")
    expect(text).toContain("No results recorded yet.")
  })

  it("offers a retry when the reads fail", async () => {
    swr.error = new Error("boom")
    const text = await render()
    expect(text).toContain("Could not load this objective’s runs.")
    expect(container.querySelector("button")?.textContent).toBe("Try again")
  })
})
