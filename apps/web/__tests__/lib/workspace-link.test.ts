import { describe, expect, it } from "vitest"

import { linkedElsewhere, linkMismatch } from "@/lib/workspace-link"

describe("links from Gravitre for desktop (ws, env)", () => {
  it("is not elsewhere without a tag", () => {
    expect(linkedElsewhere("", "org_a", "production")).toBe(false)
    expect(linkMismatch(null, null, null, "production")).toBe(false)
  })

  it("is elsewhere for another workspace, another environment, or while the active one is unknown", () => {
    expect(linkedElsewhere("?ws=org_b&env=production", "org_a", "production")).toBe(true)
    expect(linkedElsewhere("?ws=org_a&env=staging", "org_a", "production")).toBe(true)
    expect(linkedElsewhere("?ws=org_a", null, "production")).toBe(true)
  })

  it("matches the active workspace and environment", () => {
    expect(linkedElsewhere("?ws=org_a&env=staging", "org_a", "staging")).toBe(false)
    expect(linkedElsewhere("?ws=org_a", "org_a", "staging")).toBe(false)
  })
})
