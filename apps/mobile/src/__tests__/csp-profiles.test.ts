/// <reference types="vite/client" />
import { describe, expect, it } from "vitest"
// @ts-expect-error plain ESM build script without type declarations
import { qaCsp } from "../../qa/qa-csp.mjs"

/**
 * FRONT-007: the production phone app reaches only Gravitre's own origins (no localhost), `tauri dev`
 * keeps localhost through devCsp, and a QA build names exactly its two disposable QA origins.
 */
const configs = import.meta.glob("../../src-tauri/tauri*.conf.json", { query: "?raw", import: "default", eager: true }) as Record<string, string>
const config = JSON.parse(configs["../../src-tauri/tauri.conf.json"])
const qaConfig = JSON.parse(configs["../../src-tauri/tauri.qa.conf.json"])
const productionCsp = () => config.app.security.csp as string
const directive = (csp: string, name: string) =>
  csp.split(";").map((d) => d.trim()).find((d) => d.startsWith(`${name} `))?.split(/\s+/).slice(1) ?? []
const QA = { VITE_GRAVITRE_QA_APP_BASE: "https://qa.gravitre.test", VITE_GRAVITRE_QA_API_BASE: "https://qa-api.gravitre.test/" }

describe("phone CSP profiles", () => {
  it("production allows no localhost, plain http, ws or wildcard: only Gravitre's exact origins (CSP D-2)", () => {
    const csp: string = config.app.security.csp
    expect(csp).not.toMatch(/localhost|127\.0\.0\.1|http:|ws:|\*/)
    expect(directive(csp, "connect-src")).toEqual(["'self'", "https://gravitre.app", "https://www.gravitre.app", "https://gravitre-saas-backend-production.up.railway.app"])
  })

  it("localhost stays for `tauri dev` only, through devCsp, with every other directive unchanged", () => {
    const dev: string = config.app.security.devCsp
    expect(directive(dev, "connect-src")).toEqual([...directive(config.app.security.csp, "connect-src"), "http://localhost:*", "ws://localhost:*"])
    const others = (csp: string) => csp.split(";").map((d) => d.trim()).filter((d) => !d.startsWith("connect-src "))
    expect(others(dev)).toEqual(others(config.app.security.csp))
  })

  it("the QA config sets no CSP of its own: without the generated policy a QA build reaches no QA origin", () => {
    expect(qaConfig.app?.security).toBeUndefined()
  })

  it("a QA build's connect-src is exactly 'self' and its two QA origins, nothing from production or localhost", () => {
    const result = qaCsp(QA, productionCsp())
    expect(result).not.toHaveProperty("error")
    expect(directive(result.csp, "connect-src")).toEqual(["'self'", "https://qa.gravitre.test", "https://qa-api.gravitre.test"])
    expect(result.csp).not.toMatch(/gravitre\.app|railway|localhost/)
    expect(directive(result.csp, "media-src")).toEqual(directive(config.app.security.csp, "media-src"))
  })

  it.each([
    ["missing origins", {}],
    ["plain http", { ...QA, VITE_GRAVITRE_QA_API_BASE: "http://qa-api.gravitre.test" }],
    ["the production API", { ...QA, VITE_GRAVITRE_QA_API_BASE: "https://gravitre-saas-backend-production.up.railway.app" }],
    ["the production app", { ...QA, VITE_GRAVITRE_QA_APP_BASE: "https://www.gravitre.app" }],
    ["credentials in the URL", { ...QA, VITE_GRAVITRE_QA_APP_BASE: "https://user:pw@qa.gravitre.test" }],
  ])("refuses a QA policy for %s", (_label, env) => {
    expect(qaCsp(env, productionCsp())).toHaveProperty("error")
  })
})
