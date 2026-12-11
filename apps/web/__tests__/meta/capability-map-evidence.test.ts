import { existsSync, readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"
import { linkedElsewhere } from "@/lib/workspace-link"

/**
 * FRONT-002's MSP Clients slice: every row is checked on its own. Its route must be a real page and use only the
 * query parameters the app reads for a workspace-tagged link (checked with the app's own parser); its evidence must
 * be exactly one `file` › “exact test title” that resolves to a declared test of the kind the row claims.
 */
const REPO = path.resolve(__dirname, "../../../..")
const MAP = path.join(REPO, "docs/delivery/FRONT_002_CAPABILITY_MAP.md")
const SLICE_HEAD = "## Slice: MSP Settings → Clients onboarding"
const APP_PAGES = path.join(REPO, "apps/web/app/(app)")
/** Query parameters a tagged web link may carry: the workspace and its environment (see lib/workspace-link). */
const LINK_PARAMS = new Set(["ws", "env"])

type Row = { line: string; route: string; role: string; gate: string; state: string; kind: string; evidence: string }

function rows(): Row[] {
  const doc = readFileSync(MAP, "utf8")
  const start = doc.indexOf(SLICE_HEAD)
  if (start === -1) throw new Error("slice heading missing")
  const end = doc.indexOf("\n## ", start + SLICE_HEAD.length)
  const table = doc
    .slice(start, end === -1 ? undefined : end)
    .split("\n")
    .filter((l) => l.startsWith("| ") && !l.startsWith("| Route ") && !l.startsWith("|---"))
  return table.map((line) => {
    const cells = line.slice(2, -2).split(" | ")
    if (cells.length !== 6) throw new Error(`row needs 6 cells: ${line}`)
    const [route, role, gate, state, kind, evidence] = cells
    return { line, route, role, gate, state, kind, evidence }
  })
}

const all = rows()
const label = (r: Row) => `${r.route} · ${r.gate}`

describe("FRONT-002 MSP Clients slice", () => {
  it("has rows, each with every cell filled", () => {
    expect(all.length).toBeGreaterThan(0)
    for (const r of all) for (const [k, v] of Object.entries(r)) expect(v.trim(), `${k} in ${r.line}`).not.toBe("")
  })

  describe.each(all.map((r) => [label(r), r] as const))("%s", (_name, r) => {
    it("names a real page, with only the parameters a tagged link uses", () => {
      const web = [...r.route.matchAll(/`(\/[^`]*)`/g)].map((m) => m[1])
      if (!web.length) {
        // Not a web route (desktop entry or shared navigation): the citation carries the evidence.
        expect(r.route).toMatch(/^(Desktop |Workspace switcher)/)
        return
      }
      for (const href of web) {
        const url = new URL(href.replace(/…/g, "x"), "https://gravitre.app")
        expect(existsSync(path.join(APP_PAGES, url.pathname, "page.tsx")), url.pathname).toBe(true)
        const keys = [...url.searchParams.keys()]
        for (const k of keys) expect(LINK_PARAMS.has(k), `query parameter "${k}" in ${href}`).toBe(true)
        if (keys.length) {
          // The app's parser must treat this link as tagged: elsewhere for another workspace, not for its own.
          const tagged = `?${keys.map((k) => `${k}=${k === "ws" ? "org_a" : "production"}`).join("&")}`
          expect(linkedElsewhere(tagged, "org_a", "production"), href).toBe(false)
          expect(linkedElsewhere(tagged, "org_b", "production"), href).toBe(true)
        }
      }
    })

    it("cites exactly one declared test of the kind it claims", () => {
      const cites = [...r.evidence.matchAll(/`([^`]+\.(?:tsx?|mjs))` › “([^”]+)”/g)]
      expect(cites.length, r.evidence).toBe(1)
      const [, file, title] = cites[0]
      expect(["U", "LR"]).toContain(r.kind)
      if (r.kind === "LR") expect(file, "rendered evidence is a journey spec").toMatch(/^e2e\/front-journey\/.+\.spec\.ts$/)
      else expect(file, "unit evidence is a vitest file").toMatch(/__tests__\/.+\.test\.tsx?$/)
      const full = path.join(REPO, file)
      expect(existsSync(full), file).toBe(true)
      const source = readFileSync(full, "utf8")
      const esc = title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
      const declared = new RegExp(`\\b(?:it|test)(?:\\.\\w+)?\\(\\s*(["'\`])${esc}\\1`).test(source)
      expect(declared, `${file} › ${title}`).toBe(true)
    })
  })
})
