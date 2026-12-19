// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const lock = vi.hoisted(() => ({ locked: false, contentMounts: 0 }))

vi.mock("@/components/gravitre/workspace-link-notice", () => ({
  useLinkedWorkspaceLock: () => lock.locked,
}))
vi.mock("@/components/gravitre/app-shell", () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))
vi.mock("@/components/assignments/assignment-create-workspace", () => ({
  NewAssignmentPageContent: () => {
    lock.contentMounts += 1
    return <button type="button">Assign work</button>
  },
}))

import NewAssignmentPage from "@/app/(app)/assignments/new/page"

let host: HTMLDivElement
let root: Root
beforeEach(() => {
  host = document.createElement("div")
  root = createRoot(host)
  lock.locked = false
  lock.contentMounts = 0
})
afterEach(() => act(() => root.unmount()))

describe("New assignment opened from Gravitre for desktop", () => {
  it("offers nothing and mounts no read or write while the link names another workspace", () => {
    lock.locked = true
    act(() => root.render(<NewAssignmentPage />))
    const notice = host.querySelector('[data-testid="assignment-new-link-locked"]')
    expect(notice?.getAttribute("role")).toBe("status")
    expect(notice?.textContent).toContain("opened for a different workspace")
    expect(notice?.textContent).toContain("Nothing has been created")
    expect(host.querySelector("button")).toBeNull()
    expect(lock.contentMounts).toBe(0)
  })

  it("opens as usual when the link matches the workspace on screen, or there is no link", () => {
    act(() => root.render(<NewAssignmentPage />))
    expect(host.querySelector("button")?.textContent).toBe("Assign work")
    expect(host.querySelector('[data-testid="assignment-new-link-locked"]')).toBeNull()
  })
})
