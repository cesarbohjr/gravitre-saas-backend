const { chromium } = require('playwright')
const fs = require('fs')
const AXE = fs.readFileSync('/tmp/claude-0/s/189057212450/scratchpad/tools/node_modules/axe-core/axe.min.js', 'utf8')
const OUT = '/tmp/claude-0/s/189057212450/scratchpad/checks/ledger-repair'
;(async () => {
  const browser = await chromium.launch()
  const results = []
  for (const [w, h] of [[1440, 1000], [390, 844]]) for (const scheme of ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: w, height: h }, colorScheme: scheme })
    const page = await ctx.newPage()
    const errors = []
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)) })
    page.on('pageerror', (e) => errors.push(String(e).slice(0, 200)))
    await page.addInitScript((s) => { try { localStorage.setItem('theme', s) } catch {} }, scheme)
    await page.goto('http://localhost:3101/e2e/shots/goal-detail', { waitUntil: 'networkidle', timeout: 120000 })
    await page.waitForSelector('#ledger', { timeout: 60000 })
    if (scheme === 'dark') await page.evaluate(() => document.documentElement.classList.add('dark'))
    await page.waitForTimeout(500)
    await page.addScriptTag({ content: AXE })
    const axe = await page.evaluate(async () => {
      const r = await window.axe.run(document.querySelector('.gl') || document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] })
      return r.violations.map((v) => ({ id: v.id, impact: v.impact, n: v.nodes.length, sample: v.nodes.slice(0, 3).map((n) => n.target.join(' ') + ' :: ' + (n.failureSummary || '').slice(0, 160)) }))
    })
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)
    const stats = await page.$$eval('.gl-stats div', (ds) => ds.map((d) => d.textContent))
    const kinds = await page.$$eval('.gl-entry', (es) => es.map((e) => e.getAttribute('data-kind')))
    const words = await page.evaluate(() => document.querySelector('.gl').textContent)
    const bad = /at least|minimum|no change/i.test(words)
    const file = `${OUT}/ledger-${w}-${scheme}.png`
    await page.screenshot({ path: file, fullPage: true })
    results.push({ w, scheme, axe, overflow, stats, kinds, bad, errors: errors.filter((e) => !/Missing required env|supabase/i.test(e)) })
    await ctx.close()
  }
  await browser.close()
  console.log(JSON.stringify(results, null, 1))
})()
