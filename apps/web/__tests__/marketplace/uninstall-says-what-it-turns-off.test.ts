import { readFileSync } from "node:fs"
import { describe, expect, it } from "vitest"

const read = (path: string) => readFileSync(`${process.cwd()}/${path}`, "utf8")

// Core deactivates what a pack added when it is uninstalled (_deactivate_install_entities).
describe("uninstalling a Marketplace item", () => {
  it.each(["app/(app)/marketplace/installed/page.tsx", "app/(app)/marketplace/assets/[slug]/page.tsx"])("says in %s that what it added is turned off", (path) => {
    expect(read(path)).toContain("This also turns off the agents, workflows, plays and knowledge it added.")
    expect(read(path)).not.toMatch(/stay in your workspace/)
  })

  it("says a package needs approval only when Core is holding it", () => {
    expect(read("app/(app)/marketplace/capabilities/page.tsx")).toMatch(/status === "quarantined" \? "It can't be used until it is approved\."/)
  })
})
