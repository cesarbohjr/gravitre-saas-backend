const { chromium } = require(process.argv[2])
;(async () => {
  const b = await chromium.launch()
  let hits = 0
  for (let i = 0; i < 8; i++) {
    for (const w of [375, 768]) {
      const p = await b.newPage({ viewport: { width: w, height: 900 } })
      await p.addInitScript(() => {
        const orig = console.error
        console.error = (...a) => {
          if (String(a[0]).includes("script tag")) orig.call(console, "STACK " + (new Error().stack || "").split("\n").slice(1, 40).join(" <- "))
          return orig.apply(console, a)
        }
      })
      p.on("console", async (m) => {
        if (m.type() === "error" && m.text().startsWith("STACK ")) { if (false) console.log(m.text().replace(/https?:\/\/localhost:3001\/_next\/static\/chunks\//g, "").slice(0, 2500)); return }
        if (m.type() !== "error" || !m.text().includes("script tag")) return
        hits++
        const args = await Promise.all(m.args().map((a) => a.evaluate((v) => String(v)).catch(() => "?")))
        if (hits <= 2) console.log("HIT", w, args.slice(1).join(" || ").replace(/\s+/g, " ").slice(0, 1200))
      })
      p.on("pageerror", (e) => console.log("PAGEERROR", w, String(e.message).slice(0, 300)))
      await p.addInitScript(() => {
        window.addEventListener("error", (e) => console.warn("WINERR " + (e.message || "").slice(0, 300)))
        const r = window.reportError
        window.reportError = (e) => { console.warn("REPORTERR " + String(e && (e.message || e)).slice(0, 400)); return r && r.call(window, e) }
      })
      p.on("console", (m) => { if (m.type() === "warning" && /REPORTERR|WINERR/.test(m.text())) console.log(w, m.text()) })
      await p.goto("http://localhost:3001/e2e/shots/outcome-states")
      await p.waitForLoadState("networkidle")
      await p.close()
    }
  }
  console.log("hits", hits, "of 16 loads")
  await b.close()
})()
