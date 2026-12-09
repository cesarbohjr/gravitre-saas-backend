import { readdirSync, readFileSync, statSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

/**
 * A test file outside vitest's `include` is never collected, so it can't fail. Five such files
 * (among them the DEC-016/DEC-017 voice proxy audit the remediation register cites) sat outside
 * `__tests__/**` and had never run. Every *.test.ts(x) in this app must be matched by `include`.
 */
const ROOT = path.resolve(__dirname, "../..")
const SKIP = new Set(["node_modules", ".next", "dist", "coverage", "playwright-report", "test-results"])

function testFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (SKIP.has(name) || name.startsWith(".")) continue
    const full = path.join(dir, name)
    if (statSync(full).isDirectory()) testFiles(full, out)
    else if (/\.test\.tsx?$/.test(name)) out.push(path.relative(ROOT, full).split(path.sep).join("/"))
  }
  return out
}

function includeGlobs(): RegExp[] {
  const config = readFileSync(path.join(ROOT, "vitest.config.ts"), "utf8")
  const list = /include:\s*\[([^\]]*)\]/.exec(config)?.[1] ?? ""
  return [...list.matchAll(/"([^"]+)"/g)].map(([, glob]) => {
    const re = glob
      .replace(/[.+^$()|]/g, "\\$&")
      .replace(/\{([^}]+)\}/g, (_, alts: string) => `(?:${alts.split(",").join("|")})`)
      .replace(/\*\*\//g, "(?:.*/)?")
      .replace(/\*/g, "[^/]*")
    return new RegExp(`^${re}$`)
  })
}

describe("vitest collects every test file in apps/web", () => {
  it("no *.test.ts(x) sits outside the include globs", () => {
    const globs = includeGlobs()
    expect(globs.length).toBeGreaterThan(0)
    const orphans = testFiles(ROOT).filter((file) => !globs.some((g) => g.test(file)))
    expect(orphans).toEqual([])
  })
})
