import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"

describe("Agents page address", () => {
  it("adds the view to the address without cancelling a click that is still opening an agent", () => {
    const page = readFileSync(join(process.cwd(), "app/(app)/agents/page.tsx"), "utf8")
    // Next treats replaceState without its own state as a navigation and drops the one in progress.
    expect(page).toContain("window.history.replaceState(window.history.state,")
    expect(page).not.toMatch(/replaceState\((null|\{\})/)
  })
})
