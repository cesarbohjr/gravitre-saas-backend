// @vitest-environment jsdom
import { describe, expect, it } from "vitest"
import { normalizeZoom, nextZoom, zoomKeyOf, zoomLabel, ZOOM_MAX, ZOOM_MIN } from "../lib/zoom"
import { loadPrefs } from "../lib/prefs"

const key = (k: string, mods: Partial<{ ctrlKey: boolean; metaKey: boolean; altKey: boolean }> = { ctrlKey: true }, code = "") =>
  zoomKeyOf({ key: k, code, ctrlKey: false, metaKey: false, altKey: false, ...mods })

describe("app zoom", () => {
  it("steps through 80% to 200% and stops at both ends", () => {
    let z = 1
    const up: string[] = []
    for (let i = 0; i < 8; i++) up.push(zoomLabel((z = nextZoom(z, "in"))))
    expect(up).toEqual(["110%", "125%", "150%", "175%", "200%", "200%", "200%", "200%"])
    expect(nextZoom(ZOOM_MIN, "out")).toBe(ZOOM_MIN)
    expect(nextZoom(1.75, "reset")).toBe(1)
    expect(ZOOM_MAX).toBe(2)
  })

  it("Ctrl or Cmd with + = − _ 0, on the main keyboard or the number pad; nothing else", () => {
    expect(key("=")).toBe("in")
    expect(key("+", { metaKey: true })).toBe("in")
    expect(key("", { ctrlKey: true }, "NumpadAdd")).toBe("in")
    expect(key("-")).toBe("out")
    expect(key("_", { metaKey: true })).toBe("out")
    expect(key("0")).toBe("reset")
    expect(key("=", {})).toBeNull()
    expect(key("=", { ctrlKey: true, altKey: true })).toBeNull()
    expect(key("k")).toBeNull()
    expect(key("1")).toBeNull()
  })

  it("a stored zoom that isn't a step is brought back to the nearest step; junk is 100%", () => {
    expect(normalizeZoom(1.3)).toBe(1.25)
    expect(normalizeZoom(9)).toBe(2)
    expect(normalizeZoom("2")).toBe(1)
    expect(normalizeZoom(Number.NaN)).toBe(1)
    localStorage.setItem("gravitre.desktop.prefs", JSON.stringify({ zoom: 7 }))
    expect(loadPrefs().zoom).toBe(2)
    localStorage.setItem("gravitre.desktop.prefs", JSON.stringify({ theme: "dark" }))
    expect(loadPrefs().zoom).toBe(1)
    localStorage.removeItem("gravitre.desktop.prefs")
  })
})
