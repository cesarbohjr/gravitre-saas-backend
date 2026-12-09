const { chromium } = require('playwright')
const fs = require('fs')
const AXE = fs.readFileSync('/tmp/claude-0/s/189057212450/scratchpad/tools/node_modules/axe-core/axe.min.js', 'utf8')
const OUT = '/tmp/claude-0/s/189057212450/scratchpad/checks/my-plays'
;(async () => {
  const browser = await chromium.launch()
  const results = []
  for (const [w, h] of [[1440, 1000], [1100, 900], [390, 844]]) for (const scheme of ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: w, height: h }, colorScheme: scheme })
    const page = await ctx.newPage()
    const errors = []
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text().slice(0, 200)) })
    page.on('pageerror', (e) => errors.push(String(e).slice(0, 200)))
    await page.addInitScript((s) => { try { localStorage.setItem('theme', s) } catch {} }, scheme)
    await page.goto('http://localhost:3101/e2e/shots/plays', { waitUntil: 'networkidle', timeout: 120000 })
    await page.waitForSelector('.pl-howauth', { timeout: 60000 })
    if (scheme === 'dark') await page.evaluate(() => document.documentElement.classList.add('dark'))
    if (w >= 1024) await page.waitForSelector('.pl-latest li, .pl-latest-note + .pl-latest-note', { timeout: 30000 }).catch(() => {})
    await page.evaluate(() => document.querySelector('.pl-howauth').setAttribute('open', ''))
    await page.waitForTimeout(600)
    await page.addScriptTag({ content: AXE })
    const axe = await page.evaluate(async () => {
      const r = await window.axe.run(document.querySelector('.pl-page') || document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] })
      return r.violations.map((v) => ({ id: v.id, impact: v.impact, n: v.nodes.length, sample: v.nodes.slice(0, 3).map((n) => n.target.join(' ') + ' :: ' + (n.failureSummary || '').slice(0, 160)) }))
    })
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)
    const facts = await page.evaluate(() => {
      const side = document.querySelector('aside.pl-side')
      const visible = side && getComputedStyle(side).display !== 'none'
      return {
        sideVisible: visible,
        sticky: side ? getComputedStyle(side).position : null,
        view: document.querySelector('.pl-tbl') ? 'table' : document.querySelector('.au-cards') ? 'cards' : 'other',
        history: Array.from(document.querySelectorAll('.pl-latest li')).map((li) => li.getAttribute('data-state') + ' | ' + li.textContent.replace(/\s+/g, ' ').trim()),
        heading: side?.querySelector('.pl-latest .au-eyebrow')?.textContent ?? null,
        rungs: Array.from(document.querySelectorAll('aside.pl-side .au-rung span')).map((s) => s.textContent),
        bad: /no change|goal result|Earned\b/i.test(document.querySelector('.pl-page').textContent),
      }
    })
    await page.screenshot({ path: `${OUT}/plays-${w}-${scheme}.png`, fullPage: w !== 1440 })
    results.push({ w, scheme, axe, overflow, ...facts, errors: errors.filter((e) => !/Missing required env|supabase/i.test(e)) })
    await ctx.close()
  }
  await browser.close()
  console.log(JSON.stringify(results, null, 1))
})()
