// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest"

const apiFetch = vi.hoisted(() => vi.fn())
vi.mock("@/lib/fetcher", () => ({ apiFetch }))
vi.mock("@/lib/api", () => ({ notificationsApi: { streamUrl: () => "/api/notifications/stream" } }))
import { listenForNotifications } from "@/lib/notification-stream"

type Open = { say: (text: string) => void; end: () => void; signal: AbortSignal }
let open: Open[] = []
let stop: (() => void) | undefined
const seen = (state: string) => {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state })
  document.dispatchEvent(new Event("visibilitychange"))
}
const settle = () => vi.advanceTimersByTimeAsync(200)

beforeEach(() => {
  vi.useFakeTimers()
  vi.spyOn(Math, "random").mockReturnValue(0.5)
  open = []
  seen("visible")
  apiFetch.mockReset().mockImplementation(async (_url: string, init: { signal: AbortSignal }) => {
    let controller!: ReadableStreamDefaultController<Uint8Array>
    const body = new ReadableStream<Uint8Array>({ start: (c) => { controller = c } })
    init.signal.addEventListener("abort", () => controller.error(new DOMException("stopped", "AbortError")))
    open.push({ say: (text) => controller.enqueue(new TextEncoder().encode(text)), end: () => controller.close(), signal: init.signal })
    return new Response(body, { status: 200 })
  })
})
afterEach(() => { stop?.(); stop = undefined; vi.restoreAllMocks(); vi.useRealTimers() })

it("reads the list again once for changes that come together, even when a message arrives in pieces", async () => {
  const changed = vi.fn()
  stop = listenForNotifications(changed)
  await settle()
  open[0].say("event: connected\ndata: {}\n\n: keepalive\n\n")
  await settle()
  expect(changed).not.toHaveBeenCalled()
  open[0].say("event: notifi")
  open[0].say('cation\ndata: {"id":"n-1","change":"read"}\n\nevent: notification\ndata: {}\n\n')
  await settle()
  expect(changed).toHaveBeenCalledTimes(1)
})

it("connects again after a drop and reads what it may have missed", async () => {
  const changed = vi.fn()
  stop = listenForNotifications(changed)
  await settle()
  open[0].say("event: connected\ndata: {}\n\n")
  await settle()
  open[0].end()
  await vi.advanceTimersByTimeAsync(1_000)
  expect(open).toHaveLength(2)
  open[1].say("event: connected\ndata: {}\n\n")
  await settle()
  expect(changed).toHaveBeenCalledTimes(1)
})

it("holds no connection while the page is hidden, and one when it shows again", async () => {
  stop = listenForNotifications(vi.fn())
  await settle()
  seen("hidden")
  await vi.advanceTimersByTimeAsync(120_000)
  expect(open).toHaveLength(1)
  expect(open[0].signal.aborted).toBe(true)
  seen("visible")
  await settle()
  expect(open).toHaveLength(2)
})

it("gives up a connection that went silent, and keeps one that only says it is alive", async () => {
  stop = listenForNotifications(vi.fn())
  await settle()
  for (let i = 0; i < 6; i++) {
    open[0].say(": keepalive\n\n")
    await vi.advanceTimersByTimeAsync(25_000)
  }
  expect(open).toHaveLength(1)
  await vi.advanceTimersByTimeAsync(40_000)
  expect(open[0].signal.aborted).toBe(true)
  expect(open).toHaveLength(2)
})

it.each([["removed", () => Promise.resolve(new Response("no", { status: 403 }))], ["signed out", () => Promise.reject(Object.assign(new Error("Session expired"), { status: 401 }))]])(
  "stops asking once %s, and asks less often while the server is down", async (_why, answer) => {
  apiFetch.mockImplementation(answer)
  stop = listenForNotifications(vi.fn())
  await vi.advanceTimersByTimeAsync(600_000)
  expect(apiFetch).toHaveBeenCalledTimes(1)
  stop()
  apiFetch.mockReset().mockRejectedValue(new Error("down"))
  stop = listenForNotifications(vi.fn())
  await vi.advanceTimersByTimeAsync(63_000)
  expect(apiFetch).toHaveBeenCalledTimes(7)
})
