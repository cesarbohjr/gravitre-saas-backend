// @vitest-environment jsdom
import { readFileSync } from "node:fs"
import path from "node:path"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import DeleteAccountPage from "@/app/(marketing)/delete-account/page"
import { isMarketingContentRoute } from "@/lib/is-marketing-route"
import { classifyTopLevelRoute } from "@/lib/route-root-access"

/**
 * Store prep O2 (founder decision 2026-12-13): a public page where anyone can ask for account
 * deletion, linked from the phone and desktop apps. It uses the email process the privacy policy
 * already describes and promises nothing about timing or retention (those wait on Core, O1).
 */
describe("/delete-account", () => {
  const html = renderToStaticMarkup(<DeleteAccountPage />)
  const page = document.createElement("div")
  page.innerHTML = html

  it("asks by email to privacy@gravitre.app, with a prefilled subject", () => {
    const mailto = [...page.querySelectorAll("a")].map((a) => a.getAttribute("href")).filter((h) => h?.startsWith("mailto:"))
    expect(mailto.length).toBeGreaterThan(0)
    for (const href of mailto) expect(href).toBe("mailto:privacy@gravitre.app?subject=Delete%20my%20Gravitre%20account")
  })

  it("says signing out or uninstalling doesn't delete, and links to the privacy policy", () => {
    expect(page.textContent).toContain("doesn't delete your account")
    expect([...page.querySelectorAll("a")].some((a) => a.getAttribute("href") === "/privacy")).toBe(true)
  })

  it("promises no deletion time or retention period", () => {
    expect(page.textContent).not.toMatch(/\b\d+\s*(day|days|hour|hours|week|weeks)\b|within|immediately|permanently|retain/i)
  })

  it("is reachable without signing in", () => {
    expect(classifyTopLevelRoute("/delete-account")).toBe("marketing")
    expect(isMarketingContentRoute("/delete-account")).toBe(true)
    const proxy = readFileSync(path.resolve(__dirname, "../../proxy.ts"), "utf8")
    expect(proxy).toMatch(/^\s*"\/delete-account",$/m)
  })
})
