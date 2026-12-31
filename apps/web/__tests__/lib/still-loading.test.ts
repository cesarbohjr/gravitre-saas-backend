import { describe, expect, it } from "vitest"

import { stillLoading } from "@/lib/still-loading"

describe("a list that hasn't answered", () => {
  it("is loading before it asks, while it asks, and while it tries again", () => {
    expect(stillLoading({ data: undefined, error: undefined, isLoading: false })).toBe(true)
    expect(stillLoading({ data: undefined, error: undefined, isLoading: true })).toBe(true)
    expect(stillLoading({ data: undefined, error: new Error("off"), isLoading: true })).toBe(true)
  })
  it("is not loading once it answered, even with nothing, or failed", () => {
    expect(stillLoading({ data: { items: [] }, error: undefined, isLoading: false })).toBe(false)
    expect(stillLoading({ data: undefined, error: new Error("off"), isLoading: false })).toBe(false)
    expect(stillLoading({ data: { items: [] }, error: new Error("off"), isLoading: true })).toBe(false)
  })
})
