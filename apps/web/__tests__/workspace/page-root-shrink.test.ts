import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { describe, expect, it } from "vitest"

describe("workspace page root", () => {
  it("never shrinks, so the shell's end spacer can't cover its buttons", () => {
    const css = readFileSync(resolve(process.cwd(), "components/workspace/workspace.css"), "utf8")
    const root = css.match(/^\.gv-ws \{[^}]*\}/m)?.[0] ?? ""
    expect(root).toContain("min-height: 100%")
    expect(root).toContain("flex-shrink: 0")
  })
})
