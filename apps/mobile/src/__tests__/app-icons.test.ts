/// <reference types="vite/client" />
import { describe, expect, it } from "vitest"

// Store and launcher icons (FRONT-007 store prep, "Store icons"). The tracked Android project used to carry
// Tauri's default launcher artwork and the bundle pointed at a 128 px desktop icon. These checks keep the
// Gravitre set in place: a 1024 px opaque source, the iOS set without an alpha channel (App Store Connect
// refuses one), and an Android adaptive icon on the brand colour.
const text = import.meta.glob(
  ["../../src-tauri/tauri.conf.json", "../../src-tauri/icons/*.svg", "../../src-tauri/gen/android/app/src/main/res/{mipmap-anydpi-v26,values}/ic_launcher*.xml"],
  { query: "?raw", import: "default", eager: true },
) as Record<string, string>
const images = import.meta.glob(
  ["../../src-tauri/icons/**/*.png", "../../src-tauri/gen/android/app/src/main/res/mipmap-*/ic_launcher*.png"],
  { query: "?inline", import: "default", eager: true },
) as Record<string, string>
const TAURI = "../../src-tauri/"
const RES = `${TAURI}gen/android/app/src/main/res/`

/** Width, height and colour type (2 = RGB, 6 = RGBA) from a PNG header. */
function png(path: string) {
  const data = images[path]
  expect(data, path).toBeTruthy()
  const bytes = Uint8Array.from(atob(data.slice(data.indexOf(",") + 1)), (c) => c.charCodeAt(0))
  expect(String.fromCharCode(...bytes.slice(1, 4))).toBe("PNG")
  const view = new DataView(bytes.buffer)
  return { width: view.getUint32(16), height: view.getUint32(20), colorType: bytes[25] }
}

describe("app icons", () => {
  it("the bundle uses the phone app's own icon, from a 1024 px source kept with its vector", () => {
    expect(JSON.parse(text[`${TAURI}tauri.conf.json`]).bundle.icon).toEqual(["icons/icon.png"])
    // The app is compiled with this one built in, and Tauri refuses a picture without an alpha channel. No store sees it.
    expect(png(`${TAURI}icons/icon.png`)).toEqual({ width: 512, height: 512, colorType: 6 })
    expect(png(`${TAURI}icons/app-icon-1024.png`)).toEqual({ width: 1024, height: 1024, colorType: 2 })
    expect(text[`${TAURI}icons/app-icon.svg`]).toContain('fill="#16a374"')
  })

  it("every iOS icon is opaque, and the App Store icon is 1024 px", () => {
    const files = Object.keys(images).filter((f) => f.startsWith(`${TAURI}icons/ios/`))
    expect(files.length).toBeGreaterThanOrEqual(18)
    for (const f of files) expect(png(f).colorType, f).toBe(2)
    expect(png(`${TAURI}icons/ios/AppIcon-512@2x.png`)).toMatchObject({ width: 1024, height: 1024 })
  })

  it("Android has an adaptive icon: the mark on the brand colour, at every density", () => {
    const adaptive = text[`${RES}mipmap-anydpi-v26/ic_launcher.xml`]
    expect(adaptive).toContain('<foreground android:drawable="@mipmap/ic_launcher_foreground"/>')
    expect(adaptive).toContain('<background android:drawable="@color/ic_launcher_background"/>')
    expect(text[`${RES}values/ic_launcher_background.xml`]).toContain("#16A374")
    const sizes: Record<string, [number, number]> = { mdpi: [48, 108], hdpi: [72, 162], xhdpi: [96, 216], xxhdpi: [144, 324], xxxhdpi: [192, 432] }
    for (const [density, [legacy, foreground]] of Object.entries(sizes)) {
      expect(png(`${RES}mipmap-${density}/ic_launcher.png`).width, density).toBe(legacy)
      expect(png(`${RES}mipmap-${density}/ic_launcher_round.png`).width, density).toBe(legacy)
      // The foreground keeps its transparency: the system draws the brand colour behind it.
      expect(png(`${RES}mipmap-${density}/ic_launcher_foreground.png`), density).toEqual({ width: foreground, height: foreground, colorType: 6 })
    }
  })
})
