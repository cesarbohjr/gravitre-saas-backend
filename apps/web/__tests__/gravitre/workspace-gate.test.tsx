// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot } from "react-dom/client"
import { expect, it, vi } from "vitest"
import { WorkspaceGate } from "@/components/gravitre/workspace-gate"

const state = vi.hoisted(() => ({ loading: false, user: "u" as string | undefined, orgId: undefined as string | null | undefined, retry: vi.fn() }))
vi.mock("@/lib/use-approval-workspace", () => ({ useApprovalWorkspace: () => ({ loading: state.loading, signedInAs: state.user }) }))
vi.mock("@/lib/use-workspace-lookup", () => ({ useWorkspaceLookup: () => ({ orgId: state.orgId, retry: state.retry }) }))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

it.each([
  ["signing in", { loading: true, user: undefined, orgId: undefined }, "Loading it"],
  ["signed out", { loading: false, user: undefined, orgId: undefined }, "Sign in to see it"],
  ["still looking", { loading: false, user: "u", orgId: undefined }, "Loading it"],
  ["just found", { loading: false, user: "u", orgId: "w" }, "Loading it"],
  ["none found", { loading: false, user: "u", orgId: null }, "No workspace found"],
])("%s", (_name, now, words) => {
  Object.assign(state, now)
  const host = document.createElement("div"); document.body.append(host); const root = createRoot(host)
  act(() => root.render(<WorkspaceGate loading={<p>Loading it</p>} signedOut="Sign in to see it" />))
  expect(host.textContent).toContain(words)
  expect(host.textContent!.includes("Loading it")).toBe(words === "Loading it")
  if (now.orgId === null) {
    act(() => [...host.querySelectorAll("button")].find((b) => b.textContent === "Try again")!.click())
    expect(state.retry).toHaveBeenCalledTimes(1)
  }
  act(() => root.unmount()); host.remove()
})
