// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { GravitreAIAuthGate } from "@/components/gravitre/ai-auth-gate"

const auth = vi.hoisted(() => ({ user: null as { id: string } | null, loading: true }))
const setFloatWorkspaceOpen = vi.hoisted(() => vi.fn())
vi.mock("@/lib/auth-context", () => ({ useAuth: () => auth }))
vi.mock("@/components/gravitre/ai-workspace-provider", () => ({
  useGravitreAIWorkspace: () => ({ floatWorkspaceOpen: true, setFloatWorkspaceOpen }),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let container: HTMLDivElement
const show = () => act(() => root.render(<GravitreAIAuthGate><p>the chat</p></GravitreAIAuthGate>))

describe("a chat opened by a link", () => {
  beforeEach(() => { container = document.createElement("div"); document.body.append(container); root = createRoot(container) })
  afterEach(() => { act(() => root.unmount()); container.remove(); setFloatWorkspaceOpen.mockClear(); Object.assign(auth, { user: null, loading: true }) })

  it("stays open while the session is read, unseen until it is known", () => {
    show()
    expect(container.textContent).toBe("")
    expect(setFloatWorkspaceOpen).not.toHaveBeenCalled()
    Object.assign(auth, { user: { id: "u" }, loading: false })
    show()
    expect(container.textContent).toBe("the chat")
    expect(setFloatWorkspaceOpen).not.toHaveBeenCalled()
  })

  it("is closed for a visitor without a session, and after signing out", () => {
    show()
    auth.loading = false
    show()
    expect(container.textContent).toBe("")
    expect(setFloatWorkspaceOpen).toHaveBeenLastCalledWith(false)
    setFloatWorkspaceOpen.mockClear()
    Object.assign(auth, { user: { id: "u" } })
    show()
    Object.assign(auth, { user: null })
    show()
    expect(container.textContent).toBe("")
    expect(setFloatWorkspaceOpen).toHaveBeenLastCalledWith(false)
  })
})
