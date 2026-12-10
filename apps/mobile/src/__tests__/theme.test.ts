// @vitest-environment node
import { describe, expect, it } from "vitest"
import { preprocessCSS, resolveConfig } from "vite"
import { scopeSelector, themeChoiceCss } from "../../theme-css"
import { applyTheme, readTheme, saveTheme } from "../lib/theme"

const run = async (css: string) => {
  const config = await resolveConfig({ configFile: false, logLevel: "silent", css: { postcss: { plugins: [themeChoiceCss() as never] } } }, "serve")
  return (await preprocessCSS(css, "/x/test.css", config)).code.replace(/\s+/g, " ")
}

describe("light or dark choice", () => {
  it("puts the theme on <html>, which also carries the platform", () => {
    expect(scopeSelector(":root", "[data-theme=\"dark\"]")).toBe(":root:where([data-theme=\"dark\"])")
    expect(scopeSelector("html body", "[x]")).toBe("html:where([x]) body")
    expect(scopeSelector("[data-platform=\"android\"] .grp", "[x]")).toBe(":where(:root[x])[data-platform=\"android\"] .grp")
    expect(scopeSelector(".btn", "[x]")).toBe(":where(:root[x]) .btn")
  })

  it("adds no specificity, so an Android rule still beats a generic dark one", async () => {
    const out = await run('[data-platform="android"] .seg b { color: green; } @media (prefers-color-scheme: dark) { .seg b { color: grey; } }')
    expect(out).toContain(':where(:root:not([data-theme="light"])) .seg b { color: grey; }')
    expect(out).toContain(':where(:root[data-theme="dark"]) .seg b { color: grey; }')
  })

  it("keeps System following the phone, and makes a chosen theme win either way", async () => {
    const out = await run("@media (prefers-color-scheme: dark) { :root { --t1: #fff; } .a, .b { color: red; } } @media (prefers-color-scheme: light) { .c { color: blue; } }")
    expect(out).toContain('@media (prefers-color-scheme: dark) { :root:where(:not([data-theme="light"])) { --t1: #fff; } :where(:root:not([data-theme="light"])) .a, :where(:root:not([data-theme="light"])) .b { color: red; } }')
    expect(out).toContain(':root:where([data-theme="dark"]) { --t1: #fff; }')
    expect(out).toContain(':where(:root[data-theme="dark"]) .a, :where(:root[data-theme="dark"]) .b { color: red; }')
    expect(out).toContain(':where(:root:not([data-theme="dark"])) .c { color: blue; }')
    expect(out).toContain(':where(:root[data-theme="light"]) .c { color: blue; }')
  })

  it("refuses a media query it can't handle instead of half-applying it", async () => {
    await expect(run("@media (max-width: 300px) and (prefers-color-scheme: dark) { .a { color: red; } }")).rejects.toThrow(/mixed media query/)
  })

  it("saves the choice on this phone and System removes the override", () => {
    const m = new Map<string, string>()
    const store = { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) }
    const root = { dataset: {} as Record<string, string> } as unknown as HTMLElement
    expect(readTheme(store)).toBe("system")
    saveTheme("dark", store); applyTheme(readTheme(store), root)
    expect(readTheme(store)).toBe("dark")
    expect(root.dataset.theme).toBe("dark")
    saveTheme("system", store); applyTheme(readTheme(store), root)
    expect(readTheme(store)).toBe("system")
    expect(root.dataset.theme).toBeUndefined()
    m.set("gravitre.theme", "sepia")
    expect(readTheme(store)).toBe("system")
  })
})
