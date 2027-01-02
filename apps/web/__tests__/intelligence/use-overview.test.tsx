// @vitest-environment jsdom
import { act, useEffect } from "react"
import { createRoot } from "react-dom/client"
import { SWRConfig } from "swr"
import { describe, expect, it, vi } from "vitest"

const overview = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", () => ({ intelligenceApi: { overview } }))

import { useOverview } from "@/components/intelligence/overview/use-overview"
import type { IntelligenceOverviewSweep } from "@/lib/api"
import { ApiError } from "@/lib/fetcher"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
const at = (id: string, status: string, hour = 10) => ({ latest_sweep: { id, status, created_at: `2027-01-01T${hour}:00:00+00:00` } })
const DOWN = new Error("one refresh failed")

/** What the page shows at the end, and how often it asked. Each answer is one refresh; the last one repeats. */
async function follow(answers: unknown[], asked: IntelligenceOverviewSweep | null, ms = 400) {
  let n = 0
  overview.mockReset().mockImplementation(async () => {
    const answer = answers[Math.min(n++, answers.length - 1)]
    if (answer instanceof Error) throw answer
    return answer
  })
  let shown: string | undefined
  function Page() {
    const { data } = useOverview(["overview", "o"], asked, 10)
    useEffect(() => {
      shown = data?.latest_sweep?.status
    })
    return null
  }
  const root = createRoot(document.createElement("div"))
  await act(async () => root.render(<SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}><Page /></SWRConfig>))
  await act(async () => void (await new Promise((done) => setTimeout(done, ms))))
  const calls = n
  await act(async () => void (await new Promise((done) => setTimeout(done, 100))))
  await act(async () => root.unmount())
  return { shown, settled: n === calls }
}

describe("following a briefing that is being written", () => {
  it("carries on after a refresh that failed, and stops once it's done", async () => {
    expect(await follow([at("b", "running"), at("b", "running"), DOWN, DOWN, at("b", "running"), at("b", "completed")], null)).toEqual({ shown: "completed", settled: true })
  })

  it("keeps looking for the one just asked for while an earlier one is still shown", async () => {
    expect(await follow([at("a", "completed", 9), DOWN, at("a", "completed", 9), at("b", "running"), at("b", "partial")], at("b", "queued").latest_sweep)).toEqual({ shown: "partial", settled: true })
  })

  it("gets past a sign-in turned away for a moment, but not past a refusal", async () => {
    const [signIn, refused] = [new ApiError("signed out", 401), new ApiError("not yours", 403)]
    expect(await follow([at("b", "running"), signIn, signIn, at("b", "running"), at("b", "completed")], null)).toEqual({ shown: "completed", settled: true })
    expect(await follow([at("b", "running"), refused, at("b", "completed")], null)).toMatchObject({ shown: "running" })
    expect(await follow([at("b", "running"), signIn], null)).toEqual({ shown: "running", settled: true })
  })

  it("asks once when nothing is being written", async () => {
    await follow([at("a", "completed")], null)
    expect(overview).toHaveBeenCalledTimes(1)
  })
})
