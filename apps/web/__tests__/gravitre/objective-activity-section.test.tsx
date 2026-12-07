// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"

vi.mock("next/link", () => ({ default: ({ children, href, className }: { children: React.ReactNode; href: string; className?: string }) => <a href={href} className={className}>{children}</a> }))
import { ObjectiveActivitySection } from "@/components/objectives/objective-activity-section"

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
let root: Root | undefined
let container: HTMLDivElement
afterEach(async () => {
  if (root) await act(async () => root?.unmount())
  root = undefined
  container?.remove()
})
async function render(activity?: unknown) {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  await act(async () => root?.render(<ObjectiveActivitySection activity={activity} unit="currency" currency="USD" stepNames={{ stalled_deal_recovery: "Recover stalled deals" }} />))
  return container.textContent ?? ""
}

describe("objective approvals, runs and results", () => {
  it("points to Activity and Approvals while Core does not serve the reads, inventing nothing", async () => {
    const text = await render(undefined)
    expect(text).toContain("Runs started for this objective appear in Activity")
    expect(text).not.toMatch(/No runs yet|Verified/)
  })

  it("never presents a finished run as the objective moving, and values only verified results", async () => {
    const text = await render({
      approvals: [{ id: "a1", title: null }, { id: "a2", title: null }],
      runs: [{ playRunId: "r1", playKey: "stalled_deal_recovery", status: "completed", startedAt: null, finishedAt: null }],
      outcomes: [
        { outcomeId: "o1", playRunId: "r1", verificationStatus: "verified", confidence: 0.9, value: 12000, verifiedAt: null, sourceUrl: "https://crm.example.com/deal/1" },
        { outcomeId: "o2", playRunId: "r1", verificationStatus: "awaiting_verification", confidence: null, value: 99999, verifiedAt: null, sourceUrl: null },
      ],
    })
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
    const text = await render({ approvals: [], runs: [], outcomes: [] })
    expect(text).toContain("No runs yet. Nothing has started for this objective.")
    expect(text).toContain("No results recorded yet.")
  })

})
