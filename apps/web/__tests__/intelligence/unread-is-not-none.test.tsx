import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it, vi } from "vitest"

import { readinessAreas } from "@/components/intelligence/overview/overview-model"
import { AttentionCard, DataReadinessCard } from "@/components/intelligence/overview/overview-sections"
import { LearningStage } from "@/components/intelligence/pages/learning-stage"
import { PredictionsStage } from "@/components/intelligence/pages/predictions-stage"

vi.mock("next/navigation", () => ({
  usePathname: () => "/intelligence",
  useRouter: () => ({ push: () => {}, replace: () => {}, prefetch: () => {} }),
  useSearchParams: () => new URLSearchParams(),
}))

const context = (unavailable: string[]) =>
  ({ snapshot: { unavailable, learnings: [], predictions: [], outcomes: [], metrics: {} }, metrics: {}, qualityFlags: [] }) as never

/** An empty list means none only when it was read. */
describe("what couldn't be read isn't shown as none", () => {
  it("doesn't call apps missing when it doesn't know which are connected", () => {
    expect(new Set(readinessAreas({ connectors: null, readiness: null }).map((a) => `${a.depth} ${a.cta}`))).toEqual(new Set(["Not known "]))
    expect(readinessAreas({ connectors: [], readiness: null })[0]).toMatchObject({ depth: "Missing", src: "Not connected" })
    const html = renderToStaticMarkup(
      <DataReadinessCard readiness={{ tier: "limited", label: "Not known", summary: "" }} areas={readinessAreas({ connectors: null })} loading={false} href="/connectors" />,
    )
    expect(html).not.toContain("Connect HubSpot")
  })

  it("isn't caught up when something couldn't be checked", () => {
    const card = (unread: string[]) => renderToStaticMarkup(<AttentionCard items={[]} unread={unread} loading={false} />)
    expect(card([])).toContain("all caught up")
    expect(card(["approvals", "forecasts"])).toContain("couldn&#x27;t check approvals and forecasts")
    expect(card(["approvals"])).not.toContain("all caught up")
  })

  it("doesn't say nothing was learned", () => {
    const page = (unavailable: string[]) =>
      renderToStaticMarkup(<LearningStage {...({ pageContext: context(unavailable), loadState: "READY", enabled: false, view: "graph", onViewChange: () => {} } as never as Parameters<typeof LearningStage>[0])} />)
    expect(page([])).toContain("Nothing learned yet")
    expect(page(["learned patterns"])).not.toContain("Nothing learned yet")
    expect(page(["learned patterns"])).toContain("Couldn’t read what Gravitre has learned")
  })

  it("doesn't say there are no forecasts", () => {
    const page = (unavailable: string[]) =>
      renderToStaticMarkup(
        <PredictionsStage pageContext={context(unavailable)} loadState={"READY" as never} failureAlerts={[]} failureAlertsLoaded onAlertsChanged={() => {}} onScanWorkflows={() => {}} scanning={false} />,
      )
    expect(page([])).toContain("No forecasts yet")
    for (const name of ["forecasts", "workflow alerts", "suggested improvements"]) {
      expect(page([name])).not.toContain("No forecasts yet")
      expect(page([name])).not.toContain("Every forecast has a source")
    }
  })
})
