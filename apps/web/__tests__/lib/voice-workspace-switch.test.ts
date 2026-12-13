// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { ORG_STORAGE_KEY } from "@/lib/org-context"
import { setSelectedEnvironmentInStorage } from "@/lib/environment-context"
import { WORKSPACE_SCOPE_CHANGED } from "@/lib/request-workspace-scope"
import { VOICE_ENDED_WORKSPACE_SWITCH, watchWorkspaceSwitch } from "@/lib/voice-workspace-guard"

// Audit open item: switching workspace or environment without a reload left the live voice
// socket talking to the workspace it started in, while the screen showed the new one.
const selectOrg = (id: string) => {
  localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id, name: id }))
  window.dispatchEvent(new Event(WORKSPACE_SCOPE_CHANGED))
}

describe("voice ends when the workspace changes", () => {
  beforeEach(() => {
    localStorage.clear()
    localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id: "org-a", name: "A" }))
    setSelectedEnvironmentInStorage("production")
  })
  afterEach(() => localStorage.clear())

  it("fires once on an org switch", () => {
    const onSwitch = vi.fn()
    const stop = watchWorkspaceSwitch(onSwitch)
    selectOrg("org-b")
    selectOrg("org-c")
    expect(onSwitch).toHaveBeenCalledTimes(1)
    stop()
  })

  it("fires on an environment switch", () => {
    const onSwitch = vi.fn()
    const stop = watchWorkspaceSwitch(onSwitch)
    setSelectedEnvironmentInStorage("staging")
    expect(onSwitch).toHaveBeenCalledTimes(1)
    stop()
  })

  it("fires on a switch made in another tab", () => {
    const onSwitch = vi.fn()
    const stop = watchWorkspaceSwitch(onSwitch)
    localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id: "org-b", name: "B" }))
    window.dispatchEvent(new StorageEvent("storage", { key: ORG_STORAGE_KEY }))
    expect(onSwitch).toHaveBeenCalledTimes(1)
    stop()
  })

  it("does not fire when the same workspace is re-selected, or after unsubscribing", () => {
    const onSwitch = vi.fn()
    const stop = watchWorkspaceSwitch(onSwitch)
    selectOrg("org-a")
    setSelectedEnvironmentInStorage("production")
    expect(onSwitch).not.toHaveBeenCalled()
    stop()
    selectOrg("org-b")
    expect(onSwitch).not.toHaveBeenCalled()
  })

  it("the duplex hook stops a live session and says why", () => {
    const src = readFileSync(join(__dirname, "../../hooks/use-voice-duplex-session.ts"), "utf8")
    expect(src).toMatch(/watchWorkspaceSwitch\(/)
    expect(src).toMatch(/VOICE_ENDED_WORKSPACE_SWITCH/)
    expect(VOICE_ENDED_WORKSPACE_SWITCH).toBe("Voice ended because you switched workspace. Start it again to talk here.")
  })
})

describe("assistant Approve is held after a workspace switch", () => {
  beforeEach(() => {
    localStorage.clear()
    localStorage.setItem(ORG_STORAGE_KEY, JSON.stringify({ id: "org-a", name: "A" }))
    setSelectedEnvironmentInStorage("production")
  })

  it("holds only when the approval's workspace is no longer selected", async () => {
    const { approvalWorkspaceMoved, readSelectedWorkspace } = await import("@/lib/selected-workspace")
    const captured = readSelectedWorkspace()
    expect(approvalWorkspaceMoved(captured)).toBe(false)
    expect(approvalWorkspaceMoved(null)).toBe(false)
    setSelectedEnvironmentInStorage("staging")
    expect(approvalWorkspaceMoved(captured)).toBe(true)
    setSelectedEnvironmentInStorage("production")
    selectOrg("org-b")
    expect(approvalWorkspaceMoved(captured)).toBe(true)
  })

  it("the AI workspace checks before sending the approval", () => {
    const src = readFileSync(join(__dirname, "../../app/(app)/ai/_components/ai-workspace.tsx"), "utf8")
    const handler = src.slice(src.indexOf("const handleConfirmExecution"))
    const guard = handler.indexOf("approvalWorkspaceMoved(pendingTaskWorkspaceRef.current)")
    const send = handler.indexOf("assistantApi.executeConversationTask(")
    expect(guard).toBeGreaterThan(-1)
    expect(guard).toBeLessThan(send)
  })
})
