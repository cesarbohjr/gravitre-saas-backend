import { existsSync, readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

/**
 * FRONT-002's MSP Clients slice cites each piece of evidence as `file` › “exact test title”. A renamed or deleted
 * test would leave the map claiming coverage that no longer exists, so every citation must resolve to a test.
 */
const REPO = path.resolve(__dirname, "../../../..")
const MAP = path.join(REPO, "docs/delivery/FRONT_002_CAPABILITY_MAP.md")
const SLICE_HEAD = "## Slice: MSP Settings → Clients onboarding"

function citations(): Array<{ file: string; title: string }> {
  const doc = readFileSync(MAP, "utf8")
  const start = doc.indexOf(SLICE_HEAD)
  expect(start, "slice heading").toBeGreaterThan(-1)
  const end = doc.indexOf("\n## ", start + SLICE_HEAD.length)
  const slice = doc.slice(start, end === -1 ? undefined : end)
  return [...slice.matchAll(/`([^`]+\.(?:tsx?|mjs))` › “([^”]+)”/g)].map(([, file, title]) => ({ file, title }))
}

describe("FRONT-002 MSP Clients slice evidence", () => {
  const cited = citations()

  it("cites evidence for every row", () => {
    expect(cited.length).toBeGreaterThanOrEqual(15)
  })

  it.each(cited)("$file has a test titled “$title”", ({ file, title }) => {
    const full = path.join(REPO, file)
    expect(existsSync(full), file).toBe(true)
    const source = readFileSync(full, "utf8")
    const quoted = [`"${title}"`, `'${title}'`, `\`${title}\``]
    const declared = quoted.some((q) => new RegExp(`\\b(?:it|test)(?:\\.\\w+)?\\(\\s*${q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`).test(source))
    expect(declared, `${file} › ${title}`).toBe(true)
  })
})
