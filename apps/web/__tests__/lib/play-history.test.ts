import { describe, expect, it } from "vitest"
import { PLAY_HISTORY_BADGE, playHistory, playHistoryEntry } from "@/lib/plays/play-history"

const row = (id: string, state: string | undefined, extra: Record<string, unknown> = {}, at = "2026-12-01T10:00:00Z") => ({
  id,
  created_at: at,
  metadata: { ...(state ? { verification_state: state } : {}), metric_key: "pipeline_recovered", ...extra },
})

describe("Play history", () => {
  it("gives a value only to a verified success, signed", () => {
    expect(playHistoryEntry(row("a", "VERIFIED SUCCESS", { delta_value: 1200, currency: "USD" }))?.value).toBe("+$1,200")
    expect(playHistoryEntry(row("b", "VERIFIED SUCCESS", { delta_value: -3, unit: "count" }))?.value).toMatch(/^-3/)
    // Compact currency drops a trailing ".0".
    expect(playHistoryEntry(row("k", "VERIFIED SUCCESS", { delta_value: 184000, currency: "USD" }))?.value).toBe("+$184K")
    expect(playHistoryEntry(row("l", "VERIFIED SUCCESS", { delta_value: 184500, currency: "USD" }))?.value).toBe("+$184.5K")
    expect(playHistoryEntry(row("c", "VERIFIED SUCCESS", {}))).toMatchObject({ value: null, note: "Verified, without a measured value." })
  })

  it("never turns a failure, a pending or an inconclusive result into a value or 'no change'", () => {
    for (const state of ["VERIFIED FAILURE", "ACTIONED", "INCONCLUSIVE", "RECOMMENDED", undefined]) {
      const entry = playHistoryEntry(row("x", state, { delta_value: 0 }))!
      expect(entry.value).toBeNull()
      expect(`${entry.badge} ${entry.note}`).not.toMatch(/no change|^0$/i)
    }
    expect(playHistoryEntry(row("f", "VERIFIED FAILURE"))?.badge).toBe("Verified · unsuccessful")
    expect(playHistoryEntry(row("p", "ACTIONED"))?.badge).toBe("Awaiting verification")
    expect(playHistoryEntry(row("u", "SOMETHING NEW"))?.state).toBe("not_verified")
  })

  it("keeps the newest few and drops rows without an id", () => {
    const rows = [row("old", "ACTIONED", {}, "2026-11-01T00:00:00Z"), { metadata: {} }, row("new", "ACTIONED", {}, "2026-12-05T00:00:00Z"), row("mid", "ACTIONED", {}, "2026-12-01T00:00:00Z")]
    expect(playHistory(rows, 2).map((e) => e.id)).toEqual(["new", "mid"])
    expect(playHistory(null)).toEqual([])
  })

  it("labels every state in sentence case", () => {
    for (const label of Object.values(PLAY_HISTORY_BADGE)) expect(label.charAt(0)).toBe(label.charAt(0).toUpperCase())
    expect(playHistoryEntry(row("m", "ACTIONED"))?.metric).toBe("Pipeline recovered")
  })
})
