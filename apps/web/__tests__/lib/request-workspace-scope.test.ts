import { describe, expect, it } from "vitest"
import { mayRecoverWorkspaceRequest, sameRequestWorkspace } from "@/lib/request-workspace-scope"

describe("workspace-bound browser requests", () => {
  it("retains stale workspace recovery for unpinned reads only", () => {
    for (const method of [undefined, "GET", "head"]) {
      expect(mayRecoverWorkspaceRequest(method, false)).toBe(true)
      expect(mayRecoverWorkspaceRequest(method, true)).toBe(false)
    }
    for (const method of ["POST", "PATCH", "PUT", "DELETE", "OPTIONS"]) {
      expect(mayRecoverWorkspaceRequest(method, false)).toBe(false)
      expect(mayRecoverWorkspaceRequest(method, true)).toBe(false)
    }
  })
  it("does not carry an approval through tenant selection or environment changes", () => {
    const scope = { orgId: "original", environment: "staging" }
    expect(sameRequestWorkspace(scope, "original", "staging")).toBe(true)
    expect(sameRequestWorkspace(scope, "replacement", "staging")).toBe(false)
    expect(sameRequestWorkspace(scope, "original", "production")).toBe(false)
    expect(sameRequestWorkspace(scope, null, "staging")).toBe(false)
  })
})
