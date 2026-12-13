/// <reference types="vite/client" />
import { describe, expect, it } from "vitest"

/**
 * FRONT-007 (directive 7663263182): the tracked Android manifest is the production one.
 *
 * `tauri-plugin-deep-link`'s build script rewrites the block between its "DEEP LINK PLUGIN"
 * markers with the scheme of whichever build ran last, so a QA build (`--config
 * src-tauri/tauri.qa.conf.json`) leaves `gravitre-qa` in this tracked file. A production build
 * writes `gravitre` back. This check fails if a QA-built manifest is about to be committed:
 * run `git checkout -- apps/mobile/src-tauri/gen/android/app/src/main/AndroidManifest.xml`
 * (or a production build) and commit again.
 */
const raw = import.meta.glob("../../src-tauri/gen/android/app/src/main/AndroidManifest.xml", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>
const manifest = raw["../../src-tauri/gen/android/app/src/main/AndroidManifest.xml"]
const configs = import.meta.glob("../../src-tauri/tauri*.conf.json", { query: "?raw", import: "default", eager: true }) as Record<string, string>
const mobileSchemes = (file: string) =>
  (JSON.parse(configs[file]).plugins["deep-link"].mobile as { scheme: string[] }[]).flatMap((d) => d.scheme)

const MARKER = "<!-- DEEP LINK PLUGIN. AUTO-GENERATED. DO NOT REMOVE. -->"
const deepLinkBlock = (xml: string) => {
  const parts = xml.split(MARKER)
  return parts.length === 3 ? parts[1] : null
}
const schemes = (xml: string) => [...xml.matchAll(/android:scheme="([^"]*)"/g)].map((m) => m[1])

describe("tracked Android manifest", () => {
  it("holds exactly one deep-link block written by the plugin", () => {
    expect(manifest).toBeTypeOf("string")
    expect(deepLinkBlock(manifest)).not.toBeNull()
  })

  it("names only the production scheme, the one tauri.conf.json configures", () => {
    expect(mobileSchemes("../../src-tauri/tauri.conf.json")).toEqual(["gravitre"])
    expect(schemes(deepLinkBlock(manifest) ?? "")).toEqual(["gravitre"])
  })

  it("carries no scheme anywhere outside the plugin's block", () => {
    const outside = manifest.split(MARKER).filter((_, i) => i !== 1).join("")
    expect(schemes(outside)).toEqual([])
  })

  it("would refuse a QA-built manifest", () => {
    const qa = mobileSchemes("../../src-tauri/tauri.qa.conf.json")
    expect(qa).toEqual(["gravitre-qa"])
    const qaBuilt = manifest.replace('android:scheme="gravitre"', `android:scheme="${qa[0]}"`)
    expect(schemes(deepLinkBlock(qaBuilt) ?? "")).not.toEqual(["gravitre"])
  })
})
