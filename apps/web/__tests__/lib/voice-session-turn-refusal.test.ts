import { beforeEach, describe, expect, it, vi } from "vitest"

// Core 66074dc41: an unknown or unreadable agent voice is now 404/503 "Agent voice unavailable"
// instead of a silent default voice. The turn's raw JSON body went straight to a toast.
const mocks = vi.hoisted(() => ({ apiFetch: vi.fn() }))
vi.mock("@/lib/fetcher", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  apiFetch: mocks.apiFetch,
}))
import { streamVoiceSessionTurn, VOICE_AGENT_UNAVAILABLE } from "@/lib/tier1-voice-client"

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })

beforeEach(() => mocks.apiFetch.mockReset())

describe("streamVoiceSessionTurn: refused turns show customer copy, never Core's JSON", () => {
  it("404 Agent voice unavailable names the agent's voice, with no 'try again'", async () => {
    mocks.apiFetch.mockResolvedValue(json(404, { detail: { message: "Agent voice unavailable", error_class: "validation" } }))
    const r = await streamVoiceSessionTurn({ text: "hi", agentId: "missing" })
    expect(r.ok).toBe(false)
    expect(r.error).toBe(VOICE_AGENT_UNAVAILABLE)
  })
  it("503 service failure is the calm voice-unavailable line", async () => {
    mocks.apiFetch.mockResolvedValue(json(503, { detail: { message: "Agent voice unavailable", error_class: "service_failure" } }))
    const r = await streamVoiceSessionTurn({ text: "hi" })
    expect(r.error).toBe("Voice unavailable right now. Try again in a moment.")
    expect(r.error).not.toContain("{")
  })
  it("402 keeps the billing message", async () => {
    mocks.apiFetch.mockResolvedValue(json(402, { detail: { error_class: "billing" } }))
    expect((await streamVoiceSessionTurn({ text: "hi" })).error).toBe("Voice paused — credits or payment needed")
  })
  it("a non-JSON body never reaches the user", async () => {
    mocks.apiFetch.mockResolvedValue(new Response("Internal Server Error <html>", { status: 500 }))
    expect((await streamVoiceSessionTurn({ text: "hi" })).error).toBe("Voice unavailable right now. Try again in a moment.")
  })
})
