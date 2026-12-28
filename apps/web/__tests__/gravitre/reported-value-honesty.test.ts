import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { describe, expect, it } from "vitest"

const webRoot = resolve(__dirname, "../..")
const read = (relative: string) => readFileSync(resolve(webRoot, relative), "utf8")

describe("reported values stay reported", () => {
  it("metrics overview does not invent zeros for omitted payloads", () => {
    const src = read("app/(app)/metrics/page.tsx")
    expect(src).toMatch(/function parseReportedNumber/)
    expect(src).toMatch(/function normalizeOverview\(payload: unknown\): MetricsOverview \| null/)
    expect(src).toMatch(/if \(!payload \|\| typeof payload !== "object"\) return null/)
    expect(src).toMatch(/Not available/)
    expect(src).toMatch(/WorkSectionErrorCard/)
    expect(src).not.toMatch(/const empty: MetricsOverview = \{[\s\S]*totalRuns: 0/)
  })

  it("environments do not invent health, resource counts, or timestamps", () => {
    const model = read("lib/settings-api/environments.ts")
    const page = read("components/trust-safety/trust-safety-environments.tsx")
    // Counts are parsed from the payload and stay null when missing; the page shows "None yet".
    expect(model).toMatch(/workflows: count\(/)
    expect(model).toMatch(/return null/)
    expect(page).toMatch(/None yet/)
    expect(page).not.toMatch(/Not reported/)
    expect(model + page).not.toMatch(/health: 100/)
    expect(model + page).not.toMatch(/"Recently created"/)
    expect(model + page).not.toMatch(/"Just now"/)
  })

  it("play evidence does not treat missing approvals as zero", () => {
    const src = read("app/(app)/plays/[key]/results/[outcomeId]/page.tsx")
    expect(src).toMatch(/Required approvals/)
    expect(src).toMatch(/Not reported/)
    expect(src).not.toMatch(/requiredApprovals \?\? 0/)
  })
})
