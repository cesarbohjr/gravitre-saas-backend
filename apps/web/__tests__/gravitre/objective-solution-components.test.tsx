// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, describe, expect, it, vi } from "vitest"

const swr = vi.hoisted(() => ({ data: undefined as unknown, error: undefined as unknown, key: "", mutate: (() => undefined) as () => void }))
vi.mock("swr", () => ({ default: (key: string) => ((swr.key = key), { data: swr.data, error: swr.error, mutate: swr.mutate }) }))
vi.mock("next/link", () => ({ default: ({ children, href, className }: { children: React.ReactNode; href: string; className?: string }) => <a href={href} className={className}>{children}</a> }))
vi.mock("@/lib/api", () => ({ businessMetricsApi: { catalog: vi.fn() } }))

import type { ObjectiveBrief } from "@/lib/api"
import { ObjectiveClarify } from "@/components/objectives/objective-clarify"
import { ObjectiveEvidence, ObjectiveRunPreview, ObjectiveSolution } from "@/components/objectives/objective-solution"
import msp from "@/lib/e2e-shot-msp-service-desk.json"

const brief = msp.mspTarget as unknown as ObjectiveBrief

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
async function render(node: React.ReactNode) {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
  await act(async () => root?.render(node))
  return container
}

describe("objective solution composition", () => {
  it("shows what will be measured and where, without a verified value", async () => {
    const text = (await render(<ObjectiveEvidence brief={brief} />)).textContent ?? ""
    expect(text).toContain("What Gravitre will measure")
    expect(text).toContain("SLA compliance")
    expect(text).toContain("Needs verified tickets resolved within SLA and tickets resolved.")
    expect(text).toContain("Results count only after Gravitre re-reads them there.")
  })

  it("lists every Play Core found with its install and connection state", async () => {
    const el = await render(<ObjectiveSolution brief={brief} />)
    const summaries = [...el.querySelectorAll("summary")].map((s) => s.textContent ?? "")
    expect(summaries).toHaveLength(brief.resources?.length ?? 0)
    expect(summaries[0]).toContain("Not installed")
    expect(summaries.join("\n")).not.toContain("Ready to run")
    expect(summaries.at(-1)).toContain("Needs one of: Okta")
  })

  it("previews the run honestly: nothing starts when no Play is installed", async () => {
    const text = (await render(<ObjectiveRunPreview brief={brief} />)).textContent ?? ""
    expect(text).toContain("Nothing in this plan can start yet.")
    expect(text).toContain("Needs setting up first (6)")
    expect(text).toContain("Blocked until a connection is added (2)")
    expect(text).toContain("Every write to your systems waits for approval")
  })
})

describe("objective clarification", () => {
  const catalog = {
    metrics: [
      { metricKey: "sla_compliance", label: "SLA compliance", department: "msp", description: "Share of tickets resolved within SLA." },
      { metricKey: "qualified_leads", label: "Qualified leads", department: "sales", description: "Leads that passed qualification." },
    ],
    departments: [
      { id: "msp", label: "MSP" },
      { id: "sales", label: "Sales" },
    ],
  }

  it("asks Core's question, is keyed by workspace and offers Core's catalog only", async () => {
    swr.data = catalog
    const onChoose = vi.fn()
    const el = await render(<ObjectiveClarify question="Which business result should move?" orgId="org-a" onChoose={onChoose} />)
    expect(swr.key).toBe("metric-catalog:org-a")
    expect(el.textContent).toContain("Which business result should move?")
    const select = el.querySelector("select")!
    expect([...select.querySelectorAll("optgroup")].map((g) => g.label)).toEqual(["MSP", "Sales"])
    const button = [...el.querySelectorAll("button")].find((b) => b.textContent?.includes("Plan with this number"))!
    expect(button.disabled).toBe(true)

    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!
      setter.call(select, "sla_compliance")
      select.dispatchEvent(new Event("change", { bubbles: true }))
    })
    expect(el.textContent).toContain("Share of tickets resolved within SLA.")
    expect(select.getAttribute("aria-describedby")).toBeTruthy()
    await act(async () => button.click())
    expect(onChoose).toHaveBeenCalledWith("sla_compliance")
  })

  it("offers a retry when the catalog cannot load, and nothing to choose", async () => {
    swr.error = new Error("down")
    const retry = vi.fn()
    swr.mutate = retry
    const el = await render(<ObjectiveClarify question={undefined} orgId={null} onChoose={vi.fn()} />)
    expect(el.textContent).toContain("Could not load the list of numbers")
    expect(el.querySelector("select")).toBeNull()
    await act(async () => [...el.querySelectorAll("button")].find((b) => b.textContent === "try again")!.click())
    expect(retry).toHaveBeenCalled()
  })
})
