// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot } from "react-dom/client"

const ent = vi.hoisted(() => ({ tier: "node", loading: false }))
const swr = vi.hoisted(() => ({ keys: [] as unknown[], fetchers: [] as Array<() => unknown> }))
const meson = vi.hoisted(() => ({ nodeReliability: vi.fn(async () => ({ nodes: [], crossWorkflow: [] })) }))

vi.mock("swr", () => ({
  default: (key: unknown, fetcher: () => unknown) => {
    swr.keys.push(key)
    if (key) { swr.fetchers.push(fetcher); void fetcher() }
    return { data: undefined }
  },
}))
vi.mock("@/lib/api", () => ({ mesonApi: meson }))
vi.mock("@/lib/entitlements-context", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/entitlements-context")>()),
  useEntitlements: () => ent,
}))

import { useNodeReliability } from "@/lib/workflows/node-reliability"
import { tierAtLeast } from "@/lib/entitlements-context"

function mount(canPersist = true) {
  function Probe() { useNodeReliability("wf_1", canPersist); return null }
  const host = document.createElement("div")
  act(() => createRoot(host).render(<Probe />))
}

describe("Builder node reliability follows the Control-tier entitlement (backend require_tier('control'))", () => {
  beforeEach(() => { swr.keys = []; swr.fetchers = []; meson.nodeReliability.mockClear(); ent.loading = false })

  it.each(["free", "node", "unknown-tier"])("a %s workspace is never asked for the panel (no 403, no console error)", (tier) => {
    ent.tier = tier
    mount()
    expect(swr.keys.every((k) => k === null)).toBe(true)
    expect(meson.nodeReliability).not.toHaveBeenCalled()
  })

  it.each(["control", "command"])("a %s workspace still reads it", (tier) => {
    ent.tier = tier
    mount()
    expect(swr.keys.at(-1)).toBe("meson-node-reliability-wf_1")
    expect(meson.nodeReliability).toHaveBeenCalledWith("wf_1")
  })

  it("asks nothing while entitlements are loading, or for a workflow that can't persist", () => {
    ent.tier = "control"
    ent.loading = true
    mount()
    ent.loading = false
    mount(false)
    expect(meson.nodeReliability).not.toHaveBeenCalled()
  })

  it("ranks tiers like the backend", () => {
    expect([tierAtLeast("free", "control"), tierAtLeast("node", "control"), tierAtLeast("control", "control"), tierAtLeast("command", "control")]).toEqual([false, false, true, true])
    expect(tierAtLeast(undefined, "node")).toBe(false)
  })
})

describe("Builder wiring", () => {
  it("reads node reliability only through the tier-gated hook", async () => {
    const { readFileSync } = await import("node:fs")
    const { resolve } = await import("node:path")
    const src = readFileSync(resolve(__dirname, "../../app/(app)/workflows/[id]/builder/page.tsx"), "utf8")
    expect(src).toContain("useNodeReliability(id, canPersist)")
    expect(src).not.toContain("mesonApi.nodeReliability")
  })
})
