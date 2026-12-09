// @vitest-environment jsdom
import { act, type ReactNode } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, describe, expect, it } from "vitest"

import { APP_IDENTIFIERS, PRODUCTION_PROFILE, desktopProfile, startupBlock } from "../lib/profile"
import { StartupGate } from "../StartupGate"

/**
 * A packaged app refuses to start unless its build profile matches the app it was packaged as. A QA
 * package (app.gravitre.desktop.qa) built without the QA profile would otherwise run with the
 * production profile and talk to production.
 */
const QA_ENV = { VITE_GRAVITRE_PROFILE: "qa", VITE_GRAVITRE_QA_APP_BASE: "https://qa.gravitre.app", VITE_GRAVITRE_QA_API_BASE: "https://gravitre-saas-backend-qa.up.railway.app" }
const qa = desktopProfile(QA_ENV)

describe("startupBlock: the build profile must match the packaged app", () => {
  it("each app with its own profile starts", () => {
    expect(startupBlock(PRODUCTION_PROFILE, APP_IDENTIFIERS.production)).toBeNull()
    expect(startupBlock(qa, APP_IDENTIFIERS.qa)).toBeNull()
  })
  it("the QA package with a missing profile (read as production) refuses to start", () => {
    expect(startupBlock(desktopProfile({}), APP_IDENTIFIERS.qa)).toMatch(/Gravitre QA.*production/)
  })
  it("the production package built with the QA profile refuses to start", () => {
    expect(startupBlock(qa, APP_IDENTIFIERS.production)).toMatch(/production.*QA/)
  })
  it("a profile error, an unknown app or an unreadable identity refuses to start", () => {
    expect(startupBlock(desktopProfile({ VITE_GRAVITRE_PROFILE: "qa" }), APP_IDENTIFIERS.qa)).toMatch(/no QA Gravitre origin/)
    expect(startupBlock(PRODUCTION_PROFILE, "com.example.other")).toMatch(/isn't a Gravitre app/)
    expect(startupBlock(PRODUCTION_PROFILE, null)).toMatch(/couldn't confirm/)
  })
})

describe("StartupGate", () => {
  let root: Root | null = null
  let host: HTMLDivElement
  afterEach(() => { act(() => root?.unmount()); host?.remove(); root = null })
  const mount = async (node: ReactNode) => {
    host = document.createElement("div")
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => { root!.render(node) })
    await act(async () => { await Promise.resolve() })
  }
  const child = <p>Gravitre app</p>
  it("renders the app only once the identity matches", async () => {
    let release: (id: string) => void = () => {}
    const pending = new Promise<string>((r) => { release = r })
    await mount(<StartupGate profile={PRODUCTION_PROFILE} readIdentifier={() => pending}>{child}</StartupGate>)
    expect(host.textContent).not.toContain("Gravitre app")
    await act(async () => { release(APP_IDENTIFIERS.production); await pending })
    expect(host.textContent).toContain("Gravitre app")
  })
  it("a QA package without its profile shows why and never renders the app", async () => {
    await mount(<StartupGate profile={desktopProfile({})} readIdentifier={async () => APP_IDENTIFIERS.qa}>{child}</StartupGate>)
    expect(host.querySelector('[role="alert"]')?.textContent).toMatch(/This build can't start/)
    expect(host.textContent).not.toContain("Gravitre app")
  })
  it("an identity that can't be read blocks too", async () => {
    await mount(<StartupGate profile={PRODUCTION_PROFILE} readIdentifier={async () => { throw new Error("no tauri") }}>{child}</StartupGate>)
    expect(host.querySelector('[role="alert"]')?.textContent).toMatch(/couldn't confirm/)
    expect(host.textContent).not.toContain("Gravitre app")
  })
})
