/// <reference types="vite/client" />
import { describe, expect, it } from "vitest"

/** The QA lifecycle harness (qa/) must never reach a phone build: nothing the app ships imports it. */
const sources = import.meta.glob(["../**/*.{ts,tsx,css}", "!../__tests__/**", "!../**/*.test.*"], { query: "?raw", import: "default", eager: true }) as Record<string, string>
const entry = import.meta.glob("../../index.html", { query: "?raw", import: "default", eager: true }) as Record<string, string>
const tauri = import.meta.glob("../../src-tauri/tauri*.conf.json", { query: "?raw", import: "default", eager: true }) as Record<string, string>

describe("QA harness isolation", () => {
  it("no shipped source file imports the qa/ harness", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(20)
    const offenders = Object.entries(sources).filter(([, text]) => /["'`][^"'`\n]*\bqa\/native-lifecycle/.test(text)).map(([path]) => path)
    expect(offenders).toEqual([])
  })

  it("the app entry and the native bundle configs don't reference it", () => {
    expect(Object.values(entry)).toHaveLength(1)
    for (const text of Object.values(entry)) expect(text).not.toMatch(/qa\//)
    expect(Object.keys(tauri).length).toBe(2)
    for (const text of Object.values(tauri)) expect(text).not.toMatch(/native-lifecycle|"qa\//)
  })
})
