import { describe, expect, it } from "vitest"
import { plainListingText } from "@/lib/marketplace-text"

describe("plainListingText", () => {
  it("replaces RAG with plain wording", () => {
    expect(plainListingText("Marketing ops, with brand RAG.")).toBe("Marketing ops, with brand knowledge.")
    expect(plainListingText("Set up. RAG source included")).toBe("Set up. Knowledge source included")
    expect(plainListingText("RAG source")).toBe("Knowledge source")
  })
  it("leaves other words and empty text alone", () => {
    expect(plainListingText("Drag and fragment")).toBe("Drag and fragment")
    expect(plainListingText(null)).toBeNull()
  })
})
