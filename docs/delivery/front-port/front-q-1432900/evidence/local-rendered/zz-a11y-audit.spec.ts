import { test } from "@playwright/test"
import { installOverrides, persona } from "./fixtures"

// AUDIT ONLY (not committed): heuristic accessibility/layout scan of persona routes.
const routes = ["home", "goals", "goal-detail", "plays", "play-detail", "approvals", "assignments", "assignment-detail", "workflows", "schedules", "settings-roles", "lite-tasks"]
const people = { smbMember: persona.smbMember, smbOwner: persona.smbOwner, msp: persona.mspOperatorInClient, enterprise: persona.enterpriseAdmin }
for (const [who, p] of Object.entries(people)) {
  for (const r of routes) {
    test(`${who} ${r}`, async ({ page }, info) => {
      await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (x) => x.abort("blockedbyclient"))
      await installOverrides(page, { ...p })
      await page.goto(`/e2e/shots/${r}`)
      await page.waitForLoadState("networkidle").catch(() => {})
      await page.waitForTimeout(600)
      const issues = await page.evaluate((mobile) => {
        const out: string[] = []
        const vis = (el: Element) => { const r = (el as HTMLElement).getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none" }
        const name = (el: Element) => (el.getAttribute("aria-label") || el.getAttribute("title") || (el.getAttribute("aria-labelledby") ? document.getElementById(el.getAttribute("aria-labelledby")!)?.textContent : "") || (el as HTMLElement).innerText || el.querySelector("img[alt]")?.getAttribute("alt") || el.querySelector("svg title")?.textContent || "").trim()
        const desc = (el: Element) => `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${el.className && typeof el.className === "string" ? "." + el.className.split(/\s+/).slice(0, 2).join(".") : ""} "${((el as HTMLElement).outerHTML || "").slice(0, 90)}"`
        for (const el of document.querySelectorAll("input:not([type=hidden]), select, textarea")) {
          if (!vis(el)) continue
          const id = el.id; const lab = (id && document.querySelector(`label[for="${CSS.escape(id)}"]`)) || el.closest("label")
          if (!lab && !el.getAttribute("aria-label") && !el.getAttribute("aria-labelledby") && !el.getAttribute("title")) out.push(`no-label: ${desc(el)}`)
        }
        for (const el of document.querySelectorAll("img")) if (vis(el) && !el.hasAttribute("alt")) out.push(`img-no-alt: ${desc(el)}`)
        const ids = new Map<string, number>(); for (const el of document.querySelectorAll("[id]")) ids.set(el.id, (ids.get(el.id) || 0) + 1)
        for (const [id, n] of ids) if (n > 1 && id) out.push(`dup-id: ${id} x${n}`)
        if (document.documentElement.scrollWidth > window.innerWidth + 1) out.push(`h-overflow: ${document.documentElement.scrollWidth} > ${window.innerWidth}`)
        // WCAG 2.5.8: under 24x24 fails only if a 24px circle on its centre meets another target's circle.
        const targets = [...document.querySelectorAll('button, a[href], [role="button"], [role="tab"], input[type=checkbox], input[type=radio]')].filter(vis).filter((el) => !(el as HTMLElement).closest("p, li > span, td"))
        const boxes = targets.map((el) => ({ el, r: (el as HTMLElement).getBoundingClientRect() }))
        for (const { el, r } of boxes) {
          if (r.width >= 24 && r.height >= 24) continue
          const cx = r.left + r.width / 2, cy = r.top + r.height / 2
          const clash = boxes.some((o) => o.el !== el && Math.hypot(o.r.left + o.r.width / 2 - cx, o.r.top + o.r.height / 2 - cy) < 24 && (o.r.width < 24 || o.r.height < 24))
          if (clash) out.push(`target-2.5.8 ${Math.round(r.width)}x${Math.round(r.height)}: ${desc(el)}`)
        }
        if (!document.querySelector("h1")) out.push("no-h1")
        return out
      }, info.project.name.startsWith("mobile"))
      // Keyboard: every focus stop shows a visible indicator.
      await page.locator("body").click({ position: { x: 1, y: 1 } }).catch(() => {})
      for (let i = 0; i < 25; i++) {
        await page.keyboard.press("Tab")
        const f = await page.evaluate(() => {
          const el = document.activeElement as HTMLElement | null
          if (!el || el === document.body) return null
          const s = getComputedStyle(el)
          const ring = (s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0) || (s.boxShadow && s.boxShadow !== "none")
          return ring ? null : `${el.tagName.toLowerCase()} "${el.outerHTML.slice(0, 120)}"`
        })
        if (f) issues.push(`focus-not-visible: ${f}`)
      }
      // Accessible names as Chromium computes them (CDP), not a heuristic.
      const cdp = await page.context().newCDPSession(page)
      const { nodes } = (await cdp.send("Accessibility.getFullAXTree")) as { nodes: Array<{ ignored: boolean; role?: { value: string }; name?: { value: string }; backendDOMNodeId?: number; properties?: Array<{ name: string; value: { value: unknown } }> }> }
      for (const n of nodes) {
        const role = n.role?.value
        if (n.ignored || !role || !["link", "button", "tab", "menuitem", "checkbox", "combobox", "textbox", "switch", "radio"].includes(role)) continue
        if ((n.name?.value ?? "").trim()) continue
        let html = ""
        if (n.backendDOMNodeId) {
          const { object } = (await cdp.send("DOM.resolveNode", { backendNodeId: n.backendDOMNodeId })) as { object: { objectId: string } }
          const r = (await cdp.send("Runtime.callFunctionOn", { objectId: object.objectId, functionDeclaration: "function(){return this.outerHTML.slice(0,160)}", returnByValue: true })) as { result: { value: string } }
          html = r.result.value
        }
        issues.push(`ax-no-name ${role}: ${html}`)
      }
      for (const i of issues) console.log(`AUDIT\t${info.project.name}\t${who}\t${r}\t${i}`)
    })
  }
}
