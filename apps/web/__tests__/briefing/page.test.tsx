// @vitest-environment jsdom
import { act, type ReactNode } from "react"
import { createRoot, type Root } from "react-dom/client"
import { SWRConfig } from "swr"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

const { overview, org } = vi.hoisted(() => ({ overview: vi.fn(), org: { id: "org-a" } }))
vi.mock("@/lib/api", () => ({ intelligenceApi: { overview, requestOverviewSweep: vi.fn() } }))
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), useSearchParams: () => new URLSearchParams() }))
vi.mock("@/components/gravitre/app-shell", () => ({ AppShell: ({ children }: { children: ReactNode }) => <main>{children}</main> }))
vi.mock("@/components/gravitre/ai-workspace-provider", () => ({ useGravitreAIWorkspace: () => ({ summonWorkspace: vi.fn() }) }))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { id: "u" } }) }))
vi.mock("@/lib/use-org-admin", () => ({ useOrgAdmin: () => ({ isWorkspaceAdmin: true, loading: false }) }))
vi.mock("@/lib/org-context", async (real) => ({ ...(await real<object>()), getQuickOrgId: () => org.id }))

import BusinessBriefingPage from "@/app/(app)/intelligence/briefing/page"
import sample from "./sample.json"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
const sweep = (id: string, status: string) => ({ id, status, created_at: `2027-01-01T0${id}:00:00Z`, results: { progress: { reading: "HubSpot", done: 1, total: 3 } } })
const ready = { connector_count: 6 }
let host: HTMLDivElement
let root: Root
const page = () => <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}><BusinessBriefingPage /></SWRConfig>
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

beforeEach(() => { vi.useFakeTimers(); org.id = "org-a"; host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
afterEach(() => { act(() => root.unmount()); host.remove(); vi.useRealTimers() })

/** Each answer is one refresh; the last one repeats. */
async function open(...answers: object[]) {
  let n = 0
  overview.mockReset().mockImplementation(async () => answers[Math.min(n++, answers.length - 1)])
  await act(async () => root.render(page()))
  await wait(50)
}

it("ends on the finished briefing when the apps couldn't be loaded as it finished", async () => {
  await open({ briefing: sample, latest_sweep: sweep("2", "running"), readiness: ready }, { briefing: null, latest_sweep: sweep("2", "completed"), readiness: null }, { briefing: { ...sample, findings: [] }, latest_sweep: sweep("2", "completed"), readiness: ready })
  expect(host.textContent).toContain("Reading again.")
  await wait(4_100)
  expect(host.textContent).toContain("4 things need your attention")
  await wait(4_100)
  expect(host.textContent).toContain("Nothing stood out in what was read")
  expect(host.textContent).not.toContain("Reading again.")
  const asked = overview.mock.calls.length
  await wait(20_000)
  expect(overview.mock.calls.length).toBe(asked)
})

it("keeps the earlier briefing when the apps can't be loaded while another is read", async () => {
  await open({ briefing: sample, latest_sweep: sweep("2", "running"), readiness: ready }, { briefing: null, latest_sweep: sweep("2", "running"), readiness: null })
  await wait(4_100)
  expect(host.textContent).toContain("4 things need your attention")
})

it("says it couldn't load rather than that there is no briefing", async () => {
  await open({ briefing: null, latest_sweep: sweep("2", "completed"), readiness: null })
  expect(host.textContent).toContain("Couldn’t load the briefing")
})

it("never shows the workspace left behind", async () => {
  await open({ briefing: sample, latest_sweep: sweep("2", "completed"), readiness: ready }, { briefing: null, latest_sweep: null, readiness: null })
  expect(host.textContent).toContain("4 things need your attention")
  org.id = "org-b"
  await act(async () => root.render(page()))
  await wait(50)
  expect(host.textContent).not.toContain("4 things")
})
