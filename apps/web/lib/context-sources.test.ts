import { describe, expect, it } from "vitest"
import { answerSources } from "./context-sources"

const doc = (title: string, passageId: string) => ({ title, sourceId: "s1", passageId, snippet: "Said" })

describe("answerSources", () => {
  it("lists what the searches found when the answer came without a record", () => {
    const got = answerSources(null, [
      { results: [doc("Refunds", "p1"), doc("Refunds", "p2"), doc("Refunds", "p2"), { title: "Old file", sourceId: "s2", snippet: "No passage" }, { title: "Old file", sourceId: "s3" }, { ...doc("Refunds", "p3"), sourceId: "s4" }, { kind: "memory", title: "m" }, { kind: "memory", title: "n" }, {}] },
      { sources: [{ title: "Prices", url: "https://example.com/p", excerpt: "$40" }, { title: "Odd", url: "javascript:alert(1)" }, { kind: "intelligence_pack", title: "Retail", snippet: "Peak is May." }] },
    ])
    expect(got?.used).toEqual([
      { name: "Refunds", kind: "Your knowledge", passages: ["p1", "p2"] },
      { name: "Old file", kind: "Your knowledge" },
      { name: "Old file", kind: "Your knowledge" },
      { name: "Refunds", kind: "Your knowledge", passages: ["p3"] },
      { name: "Agent memory", kind: "Memory" },
      { name: "Prices", kind: "Web", texts: ["$40"], url: "https://example.com/p" },
      { name: "Retail", kind: "Intelligence pack", texts: ["Peak is May."] },
    ])
    expect(got?.usedCount).toBe(7)
  })

  it("keeps a record as sent and adds only what it lacks", () => {
    const record = { summary: "Used 1 document.", used: [{ name: "Refunds", kind: "Your knowledge", passages: ["p1"] }, { name: "Notes", kind: "Memory" }], usedCount: 12, skipped: [{ reason: "x", label: "HubSpot", count: 2 }] }
    expect(answerSources(record, [])).toMatchObject({ usedCount: 12, skipped: [{ count: 2 }] })
    const got = answerSources(record, [{ results: [doc("Refunds", "p1"), { kind: "graph", title: "g" }, { title: "Prices", url: "https://example.com/p", snippet: "$40" }] }])
    expect(got?.used.map((u) => u.name)).toEqual(["Refunds", "Notes", "Prices"])
    expect(got).toMatchObject({ summary: "Used 1 document.", usedCount: 13 })
  })

  it("says nothing when nothing was found", () => {
    expect(answerSources(null, [])).toBeNull()
    expect(answerSources(undefined, [{ results: [] }, null, "no"])).toBeNull()
  })
})
