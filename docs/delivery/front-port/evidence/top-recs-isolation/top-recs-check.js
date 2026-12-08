const { chromium } = require('playwright')
const fs = require('fs')
const AXE = fs.readFileSync('/tmp/claude-0/s/189057212450/scratchpad/tools/node_modules/axe-core/axe.min.js', 'utf8')
const OUT = '/tmp/claude-0/s/189057212450/scratchpad/checks/top-recs'
;(async () => {
  const browser = await chromium.launch(); const results = []
  for (const [w, h] of [[1440, 1000], [390, 844]]) for (const scheme of ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: w, height: h }, colorScheme: scheme })
    const page = await ctx.newPage(); const errors = []
    page.on('pageerror', (e) => errors.push(String(e).slice(0, 200)))
    page.on('console', (m) => { if (m.type() === 'error' && !/vercel-scripts|script tag while rendering/.test(m.text())) errors.push(m.text().slice(0, 200)) })
    await page.goto('http://localhost:3101/e2e/shots/plays?tab=recommended', { waitUntil: 'networkidle', timeout: 120000 })
    await page.waitForSelector('.tr-feature, .tr-empty, section.tr [role=alert]', { timeout: 60000 })
    if (scheme === 'dark') await page.evaluate(() => document.documentElement.classList.add('dark'))
    await page.evaluate(() => document.querySelectorAll('section.tr details').forEach((d) => d.setAttribute('open', '')))
    await page.waitForTimeout(600)
    await page.addScriptTag({ content: AXE })
    const axe = await page.evaluate(async () => {
      const r = await window.axe.run(document.querySelector('.pl-page'), { runOnly: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] })
      return r.violations.map((v) => ({ id: v.id, n: v.nodes.length, sample: v.nodes.slice(0, 3).map((n) => n.target.join(' ') + ' :: ' + (n.failureSummary || '').slice(0, 160)) }))
    })
    const facts = await page.evaluate(() => {
      const tr = document.querySelector('section.tr')
      return {
        overflow: document.documentElement.scrollWidth > innerWidth + 1,
        selected: document.querySelector('[role=tab][aria-selected=true]')?.textContent,
        featured: document.querySelector('.tr-feature-name')?.textContent,
        groups: [...document.querySelectorAll('.tr-group')].map((g) => g.getAttribute('data-kind') + ': ' + g.querySelector('h3')?.textContent),
        bad: /nexus|can act\b|goals\/new/i.test(tr.textContent + [...tr.querySelectorAll('a')].map((a) => a.getAttribute('href')).join(' ')),
        text: tr.textContent.replace(/\s+/g, ' ').slice(0, 1600),
      }
    })
    await page.locator('section.tr').screenshot({ path: `${OUT}/top-recs-${w}-${scheme}.png` })
    results.push({ w, scheme, axe, ...facts, errors }); await ctx.close()
  }
  await browser.close(); console.log(JSON.stringify(results, null, 1))
})()
