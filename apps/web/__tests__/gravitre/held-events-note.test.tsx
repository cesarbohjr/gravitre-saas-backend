// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { HeldEventsNote } from "@/components/workflows/held-events-note"

const state = vi.hoisted(() => ({ answer: {} as { data?: unknown; error?: Error }, isAdmin: false, fetcher: vi.fn(), mutate: vi.fn() }))
vi.mock("swr", () => ({ default: () => ({ ...state.answer, mutate: state.mutate }) }))
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { id: "u" } }) }))
vi.mock("@/lib/use-org-admin", () => ({ useOrgAdmin: () => ({ isAdmin: state.isAdmin }) }))
vi.mock("@/lib/fetcher", () => ({ fetcher: state.fetcher }))

let root: Root
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  document.body.innerHTML = "<div id=app></div>"
  root = createRoot(document.getElementById("app")!)
  Object.assign(state, { answer: {}, isAdmin: false })
  state.fetcher.mockReset().mockResolvedValue({ discarded: 2 })
  state.mutate.mockReset()
})
afterEach(() => act(() => root.unmount()))

async function show(answer: typeof state.answer, isAdmin = false) {
  Object.assign(state, { answer, isAdmin })
  await act(async () => root.render(<HeldEventsNote workflowId="w 1" />))
  return document.body.textContent ?? ""
}
const button = (name: string) => [...document.querySelectorAll("button")].find((b) => b.textContent === name)

it("says nothing when nothing waits", async () => {
  expect(await show({ data: { waiting: 0, not_started: 0 } })).toBe("")
  expect(await show({})).toBe("")
})

it("says when it couldn't check, instead of looking empty", async () => {
  expect(await show({ error: new Error("x") })).toContain("Couldn't check for waiting events")
})

it("tells a member what waits and offers them nothing they can't do", async () => {
  const text = await show({ data: { waiting: 1, not_started: 2 } })
  expect(text).toContain("1 event waiting")
  expect(text).toContain("2 events couldn't start in the last 7 days")
  expect(button("Discard waiting events")).toBeUndefined()
  expect(document.querySelector("a")).toBeNull()
})

it("discards only after an admin confirms", async () => {
  await show({ data: { waiting: 2, not_started: 0 } }, true)
  await act(async () => button("Discard waiting events")!.click())
  expect(state.fetcher).not.toHaveBeenCalled()
  await act(async () => button("Discard")!.click())
  expect(state.fetcher).toHaveBeenCalledExactlyOnceWith("/api/workflows/w%201/held-events", { method: "DELETE" })
  expect(state.mutate).toHaveBeenCalledOnce()
  expect(button("Discard")).toBeUndefined()
})
