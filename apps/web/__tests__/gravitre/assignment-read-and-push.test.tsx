// @vitest-environment jsdom
import React, { act, type ReactNode } from "react"
import { createRoot, type Root } from "react-dom/client"
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest"
import AssignmentDetailPage from "@/app/(app)/assignments/[id]/page"
import { toast } from "sonner"
import { ApiError, WorkspaceChangedError } from "@/lib/fetcher"
import type { AgentJob } from "@/hooks/use-async-job"

const SCOPE = vi.hoisted(() => ({ orgId: "org", environment: "production" }))
const state = vi.hoisted(() => ({ query: "", data: undefined as unknown, error: undefined as unknown, mutate: vi.fn(), approve: vi.fn(), push: vi.fn(), fetchJob: vi.fn(), update: vi.fn(), keys: [] as unknown[], current: true }))
vi.mock("@/components/gravitre/ai-workspace-provider", () => ({ usePublishGravitreAISelection: vi.fn(), useOptionalGravitreAIWorkspace: () => null }))
vi.mock("@/components/intelligence/ask-gravitre-summon-button", () => ({ AskGravitreSummonButton: () => null }))
vi.mock("swr", () => ({ default: (key: unknown, fetcher?: () => unknown) => { state.keys.push(key); if (typeof key === "object" && key && (key as unknown[])[0] === "agent-job") void fetcher?.(); else if (key === "agent-job-assignment") void fetcher?.(); return { data: state.data, error: state.error, isLoading: false, mutate: state.mutate } } }))
vi.mock("next/navigation", () => ({ useParams: () => ({ id: "goal" }), useSearchParams: () => new URLSearchParams(state.query), useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }))
vi.mock("@/components/gravitre/app-shell", () => ({ AppShell: ({ children }: { children: ReactNode }) => <main>{children}</main> }))
vi.mock("@/components/gravitre/agent-identity-avatar", () => ({ AgentIdentityAvatar: () => null }))
vi.mock("@/components/intelligence/execution-mode-badge", () => ({ ExecutionModeBadge: () => null }))
vi.mock("@/components/gravitre/nodus-product", () => ({
  GravitrePageHeader: ({ title, actions, children }: { title: ReactNode; actions: ReactNode; children: ReactNode }) => <header><h1>{title}</h1>{actions}{children}</header>,
  GravitreMetric: ({ label, value }: { label: string; value: ReactNode }) => <div>{label}: {value}</div>,
  GravitreSurface: ({ children }: { children: ReactNode }) => <section>{children}</section>,
  GravitreEmpty: ({ title, action }: { title: string; action: ReactNode }) => <div>{title}{action}</div>,
}))
vi.mock("@/lib/demo-assignments", () => ({ fetchAssignmentJob: state.fetchJob, approveAssignment: state.approve, rejectAssignment: vi.fn(), pushAssignmentDeliverable: state.push, updateAssignmentDeliverable: state.update }))
const editor = vi.hoisted(() => ({ onSave: undefined as undefined | ((content: string) => Promise<void>) }))
vi.mock("@/components/assignments/deliverable-editor", () => ({ DeliverableEditorDialog: ({ onSave }: { onSave: (content: string) => Promise<void> }) => { editor.onSave = onSave; return <div>Editor open</div> } }))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() } }))
vi.mock("@/lib/use-approval-workspace", () => ({
  useApprovalWorkspace: () => ({ identity: { userId: "u", workspace: '["org","production"]', key: "k" }, loading: false, signedIn: true }),
  useActiveWorkspaceScope: () => ({ isCurrent: () => state.current, scope: SCOPE }),
}))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let container: HTMLDivElement
const params = Object.assign(Promise.resolve({ id: "assignment" }), { status: "fulfilled", value: { id: "assignment" } })
const job: AgentJob = { jobId: "assignment", kind: "operator_task", status: "completed", result: { answer: "Returned report", agent_name: "Research agent", confidence: 0 }, error: null, sessionId: null, attempts: 1, createdAt: "2026-10-04T00:00:00Z", finishedAt: "2026-10-04T00:01:00Z" }
beforeEach(() => {
  window.localStorage.clear()
  vi.clearAllMocks(); editor.onSave = undefined; state.keys.length = 0; state.current = true; state.fetchJob.mockResolvedValue(undefined); state.data = undefined; state.error = undefined; state.query = ""
  state.mutate.mockImplementation(async updated => { if (updated) state.data = updated; return state.data })
  Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: 834 })
  vi.stubGlobal("matchMedia", vi.fn(() => ({ matches: true, addEventListener() {}, removeEventListener() {} })))
  container = document.createElement("div"); document.body.append(container); root = createRoot(container)
})
afterEach(() => { act(() => root.unmount()); container.remove(); vi.unstubAllGlobals(); vi.restoreAllMocks() })
const button = (text: string) => [...container.querySelectorAll<HTMLButtonElement>("button")].find(b => b.textContent?.trim() === text)
const render = () => act(() => root.render(<AssignmentDetailPage params={params} />))
const coreError = (status: number, message: string) => new ApiError(message, status)

/**
 * The assignment page reads and writes in the workspace it was opened in, keeps Core's answer when
 * a read or a write fails, and never pushes a deliverable twice after a push Core didn't answer.
 */
describe("Assignment read", () => {
  it("is keyed and sent per workspace", () => {
    state.data = job; render()
    expect(state.keys).toContainEqual(["agent-job", "assignment", '["org","production"]'])
    expect(state.fetchJob).toHaveBeenCalledWith("assignment", SCOPE)
  })

  it("a 403 from Core is shown as no access, and cached content is not kept on screen", () => {
    state.data = job; state.error = coreError(403, "Not allowed"); render()
    expect(container.textContent).toContain("You don't have access to this assignment in this workspace")
    expect(container.textContent).not.toContain("Returned report")
    expect(container.textContent).not.toContain("Could not refresh assignment")
  })

  it("a 404 says it isn't in this workspace", () => {
    state.error = coreError(404, "Not found"); render()
    expect(container.textContent).toContain("Assignment not found")
    expect(container.textContent).toContain("It may belong to another workspace")
  })

  it("no answer from Core is not called missing", () => {
    state.error = new TypeError("Failed to fetch"); render()
    expect(container.textContent).toContain("Couldn't load this assignment")
    expect(container.textContent).not.toContain("Assignment not found")
    expect(button("Retry")).toBeDefined()
  })

  it("control: a failed refresh with no answer keeps the last retrieved assignment", () => {
    state.data = job; state.error = new TypeError("Failed to fetch"); render()
    expect(container.textContent).toContain("Could not refresh assignment")
    expect(container.textContent).toContain("Returned report")
  })
})

describe("Push", () => {
  it("is sent pinned to the workspace", async () => {
    state.push.mockResolvedValue({ ok: true, destination: "HubSpot" }); state.data = job; render()
    await act(async () => button("Push")!.click())
    expect(state.push).toHaveBeenCalledWith("assignment", SCOPE)
    expect(toast.success).toHaveBeenCalledWith("Pushed to HubSpot")
  })

  it("no answer from Core: said in place with focus, Push not offered again, no retry", async () => {
    state.push.mockRejectedValue(coreError(504, "Upstream timed out")); state.data = job; render()
    await act(async () => button("Push")!.click())
    const notice = [...container.querySelectorAll('[role="status"]')].find(n => n.textContent?.includes("may or may not have been delivered"))
    expect(notice).toBeDefined()
    expect(document.activeElement).toBe(notice)
    expect(button("Push")!.disabled).toBe(true)
    await act(async () => button("Push")!.click())
    expect(state.push).toHaveBeenCalledTimes(1)
    expect(toast.error).not.toHaveBeenCalled()
  })

  it("Core answered that the destination didn't confirm: held the same way, not called a failure", async () => {
    state.push.mockResolvedValue({ ok: false }); state.data = job; render()
    await act(async () => button("Push")!.click())
    expect(button("Push")!.disabled).toBe(true)
    expect(container.textContent).toContain("may or may not have been delivered")
    expect(toast.error).not.toHaveBeenCalled()
  })

  it("control: a refusal says nothing was pushed and Push stays available", async () => {
    state.push.mockRejectedValue(coreError(403, "Pushing needs an admin")); state.data = job; render()
    await act(async () => button("Push")!.click())
    expect(toast.error).toHaveBeenCalledWith("Nothing was pushed", { description: "Pushing needs an admin" })
    expect(button("Push")!.disabled).toBe(false)
  })
})

describe("Deliverable edit", () => {
  const openEditor = async () => { state.data = job; render(); await act(async () => button("Edit")!.click()); expect(editor.onSave).toBeDefined() }

  it("is sent pinned to the workspace and closes on success", async () => {
    state.update.mockResolvedValue(job); await openEditor()
    await act(async () => { await editor.onSave!("New text") })
    expect(state.update).toHaveBeenCalledWith("assignment", "New text", SCOPE)
    expect(toast.success).toHaveBeenCalledWith("Deliverable updated")
    expect(container.textContent).not.toContain("Editor open")
  })

  it("no answer from Core: says it may have saved and keeps the draft open", async () => {
    state.update.mockRejectedValue(new TypeError("Failed to fetch")); await openEditor()
    await expect(act(async () => { await editor.onSave!("New text") })).rejects.toThrow("We couldn't confirm whether this was saved")
    expect(container.textContent).toContain("Editor open")
    expect(toast.success).not.toHaveBeenCalled()
  })

  it("control: a refusal says nothing was changed", async () => {
    state.update.mockRejectedValue(coreError(403, "Editing needs an admin")); await openEditor()
    await expect(act(async () => { await editor.onSave!("New text") })).rejects.toThrow("Editing needs an admin. Nothing was changed.")
  })

  it("not sent when the workspace changed", async () => {
    await openEditor(); state.current = false
    await expect(act(async () => { await editor.onSave!("New text") })).rejects.toThrow("Nothing was sent")
    expect(state.update).not.toHaveBeenCalled()
  })
})

describe("Push hold across reloads", () => {
  const HOLDS = "gravitre:assignment-push-holds:v1:k"
  const reload = () => { act(() => root.unmount()); root = createRoot(container); render() }
  const withResult = (extra: Record<string, unknown>): AgentJob => ({ ...job, result: { ...(job.result as Record<string, unknown>), destination: "HubSpot", ...extra } })
  const notice = () => [...container.querySelectorAll('[role="status"]')].find(n => n.textContent?.includes("may or may not have been delivered"))

  it("a push with no answer stays held after a reload, without taking focus on load", async () => {
    state.push.mockRejectedValue(new TypeError("Failed to fetch")); state.data = withResult({}); render()
    await act(async () => button("Push")!.click())
    reload()
    expect(button("Push")!.disabled).toBe(true)
    expect(notice()).toBeDefined()
    expect(document.activeElement).not.toBe(notice())
    await act(async () => button("Push")!.click())
    expect(state.push).toHaveBeenCalledTimes(1)
  })

  it("the hold is written before the push is sent, so a reload mid-flight keeps it", async () => {
    state.push.mockReturnValue(new Promise(() => {})); state.data = withResult({}); render()
    await act(async () => button("Push")!.click())
    expect(JSON.parse(window.localStorage.getItem(HOLDS)!)).toHaveProperty("assignment")
    reload()
    expect(button("Push")!.disabled).toBe(true)
    expect(notice()).toBeDefined()
  })

  it("Core's own outcome_uncertain record holds Push with nothing remembered in this browser", () => {
    state.data = withResult({ push_status: "outcome_uncertain", push_attempted_at: "2026-12-08T07:10:00Z" }); render()
    expect(button("Push")!.disabled).toBe(true)
    expect(notice()?.textContent).toContain("Check HubSpot for it. Push stays off here so it can't be sent twice.")
  })

  it("a later delivery Core records is shown, but the held push stays held: it can't be tied to this push", async () => {
    state.push.mockRejectedValue(coreError(504, "Upstream timed out")); state.data = withResult({ push_status: "sent", pushed_at: "2026-12-01T07:00:00Z" }); render()
    await act(async () => button("Push")!.click())
    reload()
    expect(button("Push")!.disabled).toBe(true)
    state.data = withResult({ push_status: "sent", pushed_at: "2026-12-08T07:10:00Z", push_destination: "HubSpot" }); reload()
    expect(button("Push")!.disabled).toBe(true)
    expect(notice()).toBeDefined()
    expect(container.textContent).toMatch(/Gravitre recorded a delivery to HubSpot on .+\. It can't tell whether that was this push\./)
    expect(container.textContent).not.toContain("Last pushed to")
    expect(window.localStorage.getItem(HOLDS)).not.toBeNull()
    expect(state.push).toHaveBeenCalledTimes(1)
  })

  it("control: Core's record unchanged since the held push keeps it held", async () => {
    state.push.mockRejectedValue(coreError(504, "Upstream timed out")); state.data = withResult({ push_status: "sent", pushed_at: "2026-12-01T07:00:00Z" }); render()
    await act(async () => button("Push")!.click())
    reload(); reload()
    expect(button("Push")!.disabled).toBe(true)
  })

  it("a delivery time from Core older than, or the same instant as, the held push keeps it held", async () => {
    state.push.mockRejectedValue(coreError(504, "Upstream timed out")); state.data = withResult({ push_status: "sent", pushed_at: "2026-12-05T07:00:00Z" }); render()
    await act(async () => button("Push")!.click())
    state.data = withResult({ push_status: "sent", pushed_at: "2026-12-01T07:00:00Z" }); reload()
    expect(button("Push")!.disabled).toBe(true)
    state.data = withResult({ push_status: "sent", pushed_at: "2026-12-05T09:00:00+02:00" }); reload()
    expect(button("Push")!.disabled).toBe(true)
    expect(notice()).toBeDefined()
    expect(container.textContent).not.toContain("Last pushed to")
    expect(window.localStorage.getItem(HOLDS)).not.toBeNull()
  })

  it("a 409 for a push Core recorded as outcome_uncertain is held, not called nothing pushed", async () => {
    state.push.mockRejectedValue(coreError(409, "The push to HubSpot may have gone through before the connection dropped."))
    state.fetchJob.mockResolvedValue(withResult({ push_status: "outcome_uncertain", push_attempted_at: "2026-12-08T07:10:00Z" }))
    state.data = withResult({}); render()
    await act(async () => button("Push")!.click())
    expect(toast.error).not.toHaveBeenCalled()
    expect(button("Push")!.disabled).toBe(true)
    expect(document.activeElement).toBe(notice())
  })

  it("control: a 409 Core blocked the push for says nothing was pushed and releases the hold", async () => {
    state.push.mockRejectedValue(coreError(409, "Approve this output before pushing it."))
    state.fetchJob.mockResolvedValue(withResult({}))
    state.data = withResult({}); render()
    await act(async () => button("Push")!.click())
    expect(toast.error).toHaveBeenCalledWith("Nothing was pushed", { description: "Approve this output before pushing it." })
    expect(button("Push")!.disabled).toBe(false)
    expect(window.localStorage.getItem(HOLDS)).toBeNull()
  })

  it("a 409 whose record can't be read is held", async () => {
    state.push.mockRejectedValue(coreError(409, "Conflict"))
    state.fetchJob.mockRejectedValue(new TypeError("Failed to fetch"))
    state.data = withResult({}); render()
    await act(async () => button("Push")!.click())
    expect(toast.error).not.toHaveBeenCalled()
    expect(button("Push")!.disabled).toBe(true)
  })

  it("a hold made in another tab reaches this one", () => {
    state.data = withResult({}); render()
    expect(button("Push")!.disabled).toBe(false)
    window.localStorage.setItem(HOLDS, JSON.stringify({ assignment: { baselinePushedAt: null, heldAt: "2026-12-08T07:10:00Z" } }))
    act(() => { window.dispatchEvent(new StorageEvent("storage", { key: HOLDS })) })
    expect(button("Push")!.disabled).toBe(true)
  })

  it("control: a confirmed push leaves nothing held", async () => {
    state.push.mockResolvedValue({ ok: true, destination: "HubSpot" }); state.data = withResult({}); render()
    await act(async () => button("Push")!.click())
    reload()
    expect(button("Push")!.disabled).toBe(false)
    expect(window.localStorage.getItem(HOLDS)).toBeNull()
  })
})

describe("Push safeguard: nothing is sent unless the hold is saved", () => {
  const HOLDS = "gravitre:assignment-push-holds:v1:k"
  const SAFEGUARD = "Nothing was sent. This browser couldn't save the delivery safeguard."
  const notSent = () => [...container.querySelectorAll('[role="status"]')].find(n => n.textContent?.startsWith("Nothing was sent"))
  const pushWith = async () => { state.data = { ...job, result: { ...(job.result as Record<string, unknown>), destination: "HubSpot" } }; render(); await act(async () => button("Push")!.click()) }

  it("control: with working storage the hold is saved before the one POST", async () => {
    let heldWhenSent: string | null = null
    state.push.mockImplementation(async () => { heldWhenSent = window.localStorage.getItem(HOLDS); return { ok: true, destination: "HubSpot" } })
    await pushWith()
    expect(state.push).toHaveBeenCalledTimes(1)
    expect(JSON.parse(heldWhenSent!)).toHaveProperty("assignment")
    expect(notSent()).toBeUndefined()
  })

  it("denied storage: zero POSTs, said in place with focus, no toast", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("The operation is insecure.", "SecurityError") })
    await pushWith()
    expect(state.push).not.toHaveBeenCalled()
    expect(notSent()?.textContent).toBe(SAFEGUARD)
    expect(document.activeElement).toBe(notSent())
    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.success).not.toHaveBeenCalled()
    expect(button("Push")!.disabled).toBe(false)
  })

  it("a quota error: zero POSTs and the same notice", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("Quota exceeded", "QuotaExceededError") })
    await pushWith()
    expect(state.push).not.toHaveBeenCalled()
    expect(notSent()?.textContent).toBe(SAFEGUARD)
  })

  it("a store that silently drops the write: zero POSTs", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => undefined)
    await pushWith()
    expect(state.push).not.toHaveBeenCalled()
    expect(notSent()?.textContent).toBe(SAFEGUARD)
  })

  it("a workspace switch before send: zero POSTs, nothing held, said in place", async () => {
    state.data = { ...job }; render(); state.current = false
    await act(async () => button("Push")!.click())
    expect(state.push).not.toHaveBeenCalled()
    expect(notSent()?.textContent).toBe("Nothing was sent, because your workspace or environment changed.")
    expect(window.localStorage.getItem(HOLDS)).toBeNull()
  })

  it("a workspace change caught at send (nothing left the browser): hold released, said in place", async () => {
    state.push.mockRejectedValue(new WorkspaceChangedError(false))
    await pushWith()
    expect(state.push).toHaveBeenCalledTimes(1)
    expect(window.localStorage.getItem(HOLDS)).toBeNull()
    expect(notSent()?.textContent).toBe("Nothing was sent, because your workspace or environment changed.")
    expect(toast.error).not.toHaveBeenCalled()
  })

  it("a workspace change after the request left: held, not called not sent", async () => {
    state.push.mockRejectedValue(new WorkspaceChangedError(true))
    await pushWith()
    expect(JSON.parse(window.localStorage.getItem(HOLDS)!)).toHaveProperty("assignment")
    expect(notSent()).toBeUndefined()
    expect(toast.error).not.toHaveBeenCalled()
    expect(toast.success).not.toHaveBeenCalled()
  })
})
