/**
 * The light-mode action green must stay AA for normal text: white on it, and it on white and
 * on the canvas (#f4f4f1). Approved correction: #0b8a5c → #087a51 (docs/delivery/proposals).
 */
import { readFileSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

const read = (p: string) => readFileSync(path.resolve(__dirname, "../..", p), "utf8")
function luminance(hex: string) {
  const c = [0, 2, 4].map((i) => parseInt(hex.slice(1 + i, 3 + i), 16) / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4))
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
}
const ratio = (a: string, b: string) => {
  const [x, y] = [luminance(a), luminance(b)].sort((m, n) => n - m)
  return (x + 0.05) / (y + 0.05)
}
/** The first (light-scope) definition of a token in a file. */
const firstValue = (css: string, token: string) => css.match(new RegExp(`${token}:\\s*(#[0-9a-fA-F]{6})`))?.[1]

const TOKENS: Array<[string, string]> = [
  ["app/globals.css", "--color-brand"],
  ["app/globals.css", "--brand"],
  ["app/globals.css", "--g-brand"],
  ["app/globals.css", "--g-emerald"],
  ["components/settings/settings-kit.css", "--gs-green"],
  ["components/marketplace/catalog/catalog.css", "--mp-green"],
  ["components/workspace/workspace.css", "--gv-brand"],
  ["components/home/v3/home-v3.css", "--gv-brand"],
]

describe("light-mode action green meets WCAG AA", () => {
  it.each(TOKENS)("%s %s", (file, token) => {
    const value = firstValue(read(file), token)
    expect(value, `${token} in ${file}`).toBeDefined()
    expect(ratio("#ffffff", value!)).toBeGreaterThanOrEqual(4.5)
    expect(ratio(value!, "#f4f4f1")).toBeGreaterThanOrEqual(4.5)
  })

  it("hover and pressed stay darker than the base", () => {
    const css = read("app/globals.css")
    const base = luminance(firstValue(css, "--g-brand")!)
    expect(luminance(firstValue(css, "--g-brand-hover")!)).toBeLessThan(base)
    expect(luminance(firstValue(css, "--g-brand-active")!)).toBeLessThan(luminance(firstValue(css, "--g-brand-hover")!))
  })
})
