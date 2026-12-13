// @vitest-environment jsdom
/// <reference types="vite/client" />
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  DRIVING_POLICY_MISSING,
  hasDrivingConsent,
  phoneLines,
  policyLines,
  readDrivingPolicy,
  recordDrivingConsent,
  withdrawDrivingConsent,
  type DrivingPolicy,
} from "../lib/driving-consent"
import { DrivingEntry } from "../screens/DrivingConsent"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const SOURCES = import.meta.glob(["../lib/driving-*.ts", "../screens/{Voice,Driving}.tsx", "../{App,main}.tsx"], { query: "?raw", import: "default", eager: true }) as Record<string, string>

const POLICY: DrivingPolicy = { savesConversations: true, keptForDays: 90, deletion: "in_app", export: "admin" }
const SCOPE = { userId: "u-1", apiBase: "https://api.gravitre.app", orgId: "org-a", environment: "production" }

function memory(): Storage {
  const m = new Map<string, string>()
  return {
    get length() { return m.size },
    clear: () => m.clear(),
    getItem: (k) => m.get(k) ?? null,
    key: (i) => [...m.keys()][i] ?? null,
    removeItem: (k) => void m.delete(k),
    setItem: (k, v) => void m.set(k, v),
  }
}

describe("Driving disclosure: Core's answer and the wording", () => {
  it("accepts only Core's complete answer, with valid values", () => {
    expect(readDrivingPolicy(POLICY)).toEqual(POLICY)
    expect(readDrivingPolicy({ ...POLICY, keptForDays: null })).toEqual({ ...POLICY, keptForDays: null })
    for (const bad of [
      null, "yes", {}, { ...POLICY, savesConversations: "true" }, { ...POLICY, keptForDays: 0 }, { ...POLICY, keptForDays: 2.5 },
      { ...POLICY, keptForDays: undefined }, { ...POLICY, deletion: "email" }, { ...POLICY, export: undefined },
    ]) expect(readDrivingPolicy(bad)).toBeNull()
  })

  it("says only what Core answered: saved or not, how long, where to delete and export", () => {
    expect(policyLines(null, "Acme")).toEqual([])
    expect(policyLines(POLICY, "Acme")).toEqual([
      "What you say and Gravitre's answers are saved in Ask in Acme, with the date, time and a title.",
      "They're kept for 90 days.",
      "You can delete a conversation from Ask.",
      "A workspace admin can export them.",
    ])
    expect(policyLines({ ...POLICY, keptForDays: null, deletion: "unavailable", export: "unavailable" }, "Acme").slice(1)).toEqual([
      "They're kept until they're deleted.", "They can't be deleted yet.", "They can't be exported yet.",
    ])
    expect(policyLines({ ...POLICY, savesConversations: false }, "Acme")).toEqual(["Drives aren't saved to Acme's history."])
    // Nothing on the phone's own lines asks the driver to read, tap or pick up the phone.
    for (const l of phoneLines()) expect(l).not.toMatch(/\b(tap|unlock|pick up|read)\b/i)
  })

  it("the phone's own claim holds: Talk and Driving never store audio on the phone", () => {
    // Reply playback uses an in-memory object URL; nothing is written to storage.
    const files = ["../lib/driving-session.ts", "../lib/driving-state.ts", "../screens/Voice.tsx", "../screens/Driving.tsx"]
    for (const f of files) {
      expect(SOURCES[f], f).toBeTypeOf("string")
      expect(SOURCES[f], f).not.toMatch(/localStorage|sessionStorage|indexedDB|caches\.open|secret_set|writeFile/)
    }
  })

  it("consent counts only for this account, workspace, environment, wording and answer", () => {
    const s = memory()
    expect(recordDrivingConsent(SCOPE, null, s)).toBe(false)
    expect(recordDrivingConsent({ ...SCOPE, userId: "" }, POLICY, s)).toBe(false)
    expect(recordDrivingConsent(SCOPE, POLICY, s)).toBe(true)
    expect(hasDrivingConsent(SCOPE, POLICY, s)).toBe(true)
    expect(hasDrivingConsent({ ...SCOPE, userId: "u-2" }, POLICY, s)).toBe(false)
    expect(hasDrivingConsent({ ...SCOPE, orgId: "org-b" }, POLICY, s)).toBe(false)
    expect(hasDrivingConsent({ ...SCOPE, environment: "staging" }, POLICY, s)).toBe(false)
    expect(hasDrivingConsent(SCOPE, { ...POLICY, keptForDays: 365 }, s)).toBe(false)
    expect(hasDrivingConsent(SCOPE, null, s)).toBe(false)
    withdrawDrivingConsent(SCOPE, s)
    expect(hasDrivingConsent(SCOPE, POLICY, s)).toBe(false)
    s.setItem("gravitre.driving.consent", "not json")
    expect(hasDrivingConsent(SCOPE, POLICY, s)).toBe(false)
  })
})

describe("Driving disclosure: the screen", () => {
  let host: HTMLDivElement
  let root: Root
  let mic: ReturnType<typeof vi.fn>
  beforeEach(() => {
    host = document.createElement("div")
    document.body.append(host)
    root = createRoot(host)
    mic = vi.fn()
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: mic } })
  })
  afterEach(() => {
    act(() => root.unmount())
    host.remove()
  })
  const render = (policy: DrivingPolicy | null, s: Storage, onDecline = () => {}, scope = SCOPE) =>
    act(async () => root.render(
      <DrivingEntry scope={scope} workspace="Acme" policy={policy} storage={s} onDecline={onDecline}>
        <p id="driving">driving</p>
      </DrivingEntry>,
    ))
  const button = (label: string) => [...host.querySelectorAll("button")].find((b) => b.textContent === label) as HTMLButtonElement | undefined

  it("without Core's answer: says so, offers only Not now, and stores nothing", async () => {
    const s = memory()
    const onDecline = vi.fn()
    await render(null, s, onDecline)
    expect(document.activeElement?.id).toBe("drive-consent-heading")
    expect(host.textContent).toContain(DRIVING_POLICY_MISSING)
    for (const l of phoneLines()) expect(host.textContent).toContain(l)
    expect(button("Turn on Driving mode")).toBeUndefined()
    expect(host.querySelector("#driving")).toBeNull()
    await act(async () => button("Not now")!.click())
    expect(onDecline).toHaveBeenCalledTimes(1)
    expect(s.length).toBe(0)
    expect(mic).not.toHaveBeenCalled()
  })

  it("with Core's answer: shows it, and only an explicit tap turns Driving on; a changed answer asks again", async () => {
    const s = memory()
    await render(POLICY, s)
    expect(host.textContent).toContain("They're kept for 90 days.")
    expect(host.querySelector("#driving")).toBeNull()
    expect(s.length).toBe(0)
    await act(async () => button("Turn on Driving mode")!.click())
    expect(host.querySelector("#driving")).not.toBeNull()
    expect(mic).not.toHaveBeenCalled()

    await render({ ...POLICY, keptForDays: 30 }, s)
    expect(host.querySelector("#driving")).toBeNull()
    expect(host.textContent).toContain("They're kept for 30 days.")

    // Another account on this phone is asked for itself.
    await render(POLICY, s, () => {}, { ...SCOPE, userId: "u-2" })
    expect(host.querySelector("#driving")).toBeNull()
    await render(POLICY, s)
    expect(host.querySelector("#driving")).not.toBeNull()
  })

  it("Not now leaves Driving off and records nothing", async () => {
    const s = memory()
    const onDecline = vi.fn()
    await render(POLICY, s, onDecline)
    await act(async () => button("Not now")!.click())
    expect(onDecline).toHaveBeenCalledTimes(1)
    expect(hasDrivingConsent(SCOPE, POLICY, s)).toBe(false)
  })

  it("is not reachable from the app: nothing imports it outside tests", () => {
    expect(SOURCES["../App.tsx"]).toBeTypeOf("string")
    for (const f of ["../App.tsx", "../main.tsx"]) if (SOURCES[f]) expect(SOURCES[f], f).not.toMatch(/DrivingConsent|DrivingEntry|driving-consent/)
  })
})
