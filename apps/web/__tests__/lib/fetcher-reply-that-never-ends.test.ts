import { afterEach, describe, expect, it, vi } from "vitest"
import { fetcher } from "@/lib/fetcher"

/** A reply whose status arrives and whose content never does. */
const unfinished = (status: number) => new Response(new ReadableStream({ start: (c) => c.enqueue(new TextEncoder().encode('{"a":')) }), { status })

describe("a reply that starts and never finishes", () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it.each([200, 500])("is given up on after the request's limit (%i)", async (status) => {
    vi.useFakeTimers()
    vi.stubGlobal("fetch", vi.fn(async () => unfinished(status)))
    const failed = expect(fetcher("/api/settings/security", { timeoutMs: 1_000 })).rejects.toThrow("Request timed out after 1 seconds")
    await vi.advanceTimersByTimeAsync(1_000)
    await failed
    expect(vi.getTimerCount()).toBe(0)
  })

  it("leaves a finished reply, an empty one and an error's own words as they were", async () => {
    const replies = [new Response('{"a":1}'), new Response(""), new Response('{"detail":"Not allowed"}', { status: 403 }), new Response("<html>", { status: 502 })]
    vi.stubGlobal("fetch", vi.fn(async () => replies.shift()))
    expect(await fetcher("/x")).toEqual({ a: 1 })
    expect(await fetcher("/x")).toEqual({})
    await expect(fetcher("/x")).rejects.toThrow("Not allowed")
    await expect(fetcher("/x")).rejects.toThrow("Request failed with status 502")
  })
})
