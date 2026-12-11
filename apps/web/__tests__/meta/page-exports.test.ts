import { readdirSync, readFileSync, statSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

/**
 * `next build` type-checks every page module and rejects any export Next doesn't know: a page that also exported
 * its inner component (app/desktop/connect, app/mobile/connect) passed `tsc` and every unit test, then failed the
 * production build with TS2344. Components live in their own modules; a page exports only what Next reads.
 */
const APP = path.resolve(__dirname, "../../app")
const ALLOWED = new Set([
  "default", "metadata", "generateMetadata", "viewport", "generateViewport", "generateStaticParams",
  "revalidate", "dynamic", "dynamicParams", "fetchCache", "preferredRegion", "runtime", "maxDuration",
  "experimental_ppr", "unstable_prefetch",
])

function pages(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name)
    if (statSync(full).isDirectory()) pages(full, out)
    else if (/^page\.(t|j)sx?$/.test(name)) out.push(full)
  }
  return out
}

function exportedNames(source: string): string[] {
  const names = [...source.matchAll(/^export\s+(?:async\s+)?(?:function\*?|const|let|var|class|type|interface|enum)\s+([A-Za-z_$][\w$]*)/gm)]
    .map((m) => m[1])
  for (const m of source.matchAll(/^export\s+(?:type\s+)?\{([^}]*)\}/gm)) {
    for (const part of m[1].split(",")) {
      const alias = part.trim().split(/\s+as\s+/).pop()
      if (alias) names.push(alias)
    }
  }
  if (/^export\s+default\b/m.test(source)) names.push("default")
  return names
}

describe("page modules export only what Next reads", () => {
  const all = pages(APP)
  it("finds the app's pages", () => expect(all.length).toBeGreaterThan(50))
  it.each(all.map((p) => path.relative(APP, p)))("%s", (rel) => {
    const extra = exportedNames(readFileSync(path.join(APP, rel), "utf8")).filter((n) => !ALLOWED.has(n))
    expect(extra, `move ${extra.join(", ")} out of app/${rel}`).toEqual([])
  })
})
