const { chromium } = require('playwright')
const fs = require('fs')
const AXE = fs.readFileSync('/tmp/claude-0/s/189057212450/scratchpad/tools/node_modules/axe-core/axe.min.js', 'utf8')
const OUT = '/tmp/claude-0/s/189057212450/scratchpad/checks/goals-overview'
fs.mkdirSync(OUT, { recursive: true })
async function axe(page, selector) {
  await page.addScriptTag({ content: AXE })
  return page.evaluate(async (sel) => {
    const r = await window.axe.run(document.querySelector(sel) || document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] })
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, n: v.nodes.length, sample: v.nodes.slice(0, 3).map((n) => n.target.join(' ') + ' :: ' + (n.failureSummary || '').slice(0, 160)) }))
  }, selector)
}
;(async () => {
  const browser = await chromium.launch()
  const results = []
  for (const [w, h] of [[1440, 1000], [390, 844]]) for (const scheme of ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: w, height: h }, colorScheme: scheme })
    const page = await ctx.newPage()
    const errors = []
    page.on('pageerror', (e) => errors.push(String(e).slice(0, 200)))
    await page.goto('http://localhost:3101/e2e/shots/goals', { waitUntil: 'networkidle', timeout: 120000 })
    await page.waitForSelector('.go-row', { timeout: 60000 })
    if (scheme === 'dark') await page.evaluate(() => document.documentElement.classList.add('dark'))
    await page.waitForTimeout(600)
    const overview = await axe(page, '.gv-ws')
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)
    const stats = await page.$$eval('.go-stats > div', (ds) => ds.map((d) => d.querySelector('dt').textContent + '=' + d.querySelector('dd').firstChild.textContent))
    const rows = await page.$$eval('.go-row', (rs) => rs.map((r) => r.querySelector('h3').textContent + ' -> ' + (r.querySelector('.go-next-a')?.textContent || '')))
    await page.screenshot({ path: `${OUT}/goals-${w}-${scheme}.png`, fullPage: false })
    // Drafts tab, then the promotion dialog.
    await page.locator('nav[aria-label="Goal status"] button', { hasText: 'Draft' }).click()
    await page.locator('.go-next-a', { hasText: 'Make it measurable' }).click()
    await page.waitForSelector('[role="dialog"]')
    await page.waitForFunction(() => /New-hire access provisioning/.test(document.querySelector('[role="dialog"]')?.textContent || ''), null, { timeout: 30000 })
    await page.waitForTimeout(800)
    const dialog = await axe(page, '[role="dialog"]')
    const dialogText = await page.$eval('[role="dialog"]', (d) => d.textContent)
    await page.screenshot({ path: `${OUT}/promote-${w}-${scheme}.png`, fullPage: false })
    results.push({ w, scheme, overview, dialog, overflow, stats, rows, dialogHasConfirm: /Make it measurable/.test(dialogText), errors })
    await ctx.close()
  }
  await browser.close()
  console.log(JSON.stringify(results, null, 1))
})()
