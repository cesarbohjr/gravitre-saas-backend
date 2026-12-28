import fs from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

const read = (p: string) => fs.readFileSync(path.join(process.cwd(), p), "utf8")

describe("Plays production acceptance", () => {
  it("keeps all six layers discoverable and linked", () => {
    const nav = read("components/gravitre/sidebar-nav-config.ts")
    const routes = read("lib/app-routes.ts")
    const page = read("app/(app)/plays/page.tsx")
    expect(routes).toMatch(/plays: "\/plays"/)
    expect(nav).toMatch(/APP_ROUTES\.plays/)
    expect(page).toMatch(/You choose the level for each play/)
  })

  it("keeps action authority in canonical workflows", () => {
    const run = read("components/plays/play-run-control.tsx")
    expect(run).toMatch(/wait in Approvals until a person approves them/)
    expect(run).toMatch(/Act within policy isn't available for this play yet/)
  })

  it("keeps outcome truth visible to users", () => {
    const results = read("components/plays/play-results.tsx")
    const dashboard = read("components/home/v3/play-outcomes.tsx")
    expect(results).toMatch(/A finished run counts as a result once the connected app confirms it/)
    expect(dashboard).toMatch(/Verified Play impact/)
  })
})
