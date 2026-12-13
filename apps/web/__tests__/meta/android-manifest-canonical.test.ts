import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

/**
 * FRONT-007 (directives 7663263182, 7663727214): the phone's tracked Android manifest stays production-only.
 *
 * `tauri-plugin-deep-link`'s build script rewrites the block between its "DEEP LINK PLUGIN" markers with
 * the scheme of the build that ran last, so a QA build (`--config src-tauri/tauri.qa.conf.json`) leaves
 * `gravitre-qa` in the tracked file. QA builds belong in a scratch checkout. This guard lives in the web
 * suite because CI runs it (`ci.yml` → `pnpm test`); the phone suite has the same check but no CI job.
 * To fix a failure: `git checkout -- apps/mobile/src-tauri/gen/android/app/src/main/AndroidManifest.xml`.
 */
const REPO = path.resolve(__dirname, "../../../..")
const MANIFEST = path.join(REPO, "apps/mobile/src-tauri/gen/android/app/src/main/AndroidManifest.xml")
const CONFIG = path.join(REPO, "apps/mobile/src-tauri/tauri.conf.json")
const QA_CONFIG = path.join(REPO, "apps/mobile/src-tauri/tauri.qa.conf.json")
const MARKER = "<!-- DEEP LINK PLUGIN. AUTO-GENERATED. DO NOT REMOVE. -->"

const mobileSchemes = (file: string): string[] =>
  (JSON.parse(readFileSync(file, "utf8")).plugins["deep-link"].mobile as { scheme: string[] }[]).flatMap((d) => d.scheme)

const schemesIn = (xml: string) => [...xml.matchAll(/android:scheme="([^"]*)"/g)].map((m) => m[1])

/** Why a manifest is not the canonical production one, or null when it is. */
export function canonicalProblem(xml: string, production: string[]): string | null {
  const parts = xml.split(MARKER)
  if (parts.length !== 3) return `expected one deep-link block between two markers, found ${parts.length - 1} marker(s)`
  const inside = schemesIn(parts[1])
  if (JSON.stringify(inside) !== JSON.stringify(production)) return `deep-link block names ${JSON.stringify(inside)}, expected ${JSON.stringify(production)}`
  const outside = schemesIn(parts[0] + parts[2])
  if (outside.length) return `scheme(s) outside the deep-link block: ${JSON.stringify(outside)}`
  return null
}

const block = (...schemes: string[]) =>
  `<activity>\n${MARKER}\n<intent-filter>\n${schemes.map((s) => `  <data android:scheme="${s}" />`).join("\n")}\n</intent-filter>\n${MARKER}\n</activity>`

describe("phone Android manifest is production-only", () => {
  const production = mobileSchemes(CONFIG)
  const qa = mobileSchemes(QA_CONFIG)

  it("the configs the guard relies on: production gravitre, QA gravitre-qa", () => {
    expect(production).toEqual(["gravitre"])
    expect(qa).toEqual(["gravitre-qa"])
  })

  it("the tracked manifest is canonical", () => {
    expect(canonicalProblem(readFileSync(MANIFEST, "utf8"), production)).toBeNull()
  })

  it("fixture: a production block passes", () => {
    expect(canonicalProblem(block("gravitre"), production)).toBeNull()
  })

  it("fixture: a QA-built block is rejected", () => {
    expect(canonicalProblem(block(...qa), production)).toMatch(/gravitre-qa/)
  })

  it("fixture: a mixed block is rejected", () => {
    expect(canonicalProblem(block("gravitre", ...qa), production)).toMatch(/deep-link block names/)
    expect(canonicalProblem(block(...qa, "gravitre"), production)).toMatch(/deep-link block names/)
  })

  it("fixture: missing markers or a scheme outside the block is rejected", () => {
    expect(canonicalProblem(block("gravitre").replaceAll(MARKER, ""), production)).toMatch(/marker/)
    expect(canonicalProblem(`<data android:scheme="gravitre-qa" />${block("gravitre")}`, production)).toMatch(/outside/)
  })
})
