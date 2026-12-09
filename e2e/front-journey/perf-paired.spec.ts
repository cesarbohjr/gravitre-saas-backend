import { mkdirSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { test, type Browser } from "@playwright/test"
import { enterpriseReads, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * Paired performance check, on demand (PERF_BASE_URL and PERF_HEAD_URL). Two `next start` servers,
 * each serving its own completed `next build`, are measured under matched conditions:
 * - same machine, same browser binary, same fixtures, same viewport (desktop project only);
 * - the two builds are measured alternately (A B, then B A, ...), so drift hits both equally;
 * - a fresh browser context per sample (cold HTTP cache), one page at a time, no other load;
 * - a warm-up visit per page and build before sampling, so first-request compilation and disk
 *   cache don't count.
 * It reports medians and the median paired difference per page and metric. It does not fail on
 * a difference: it is evidence, not a budget. Local loopback numbers aren't production numbers.
 */
const BASE = process.env.PERF_BASE_URL
const HEAD = process.env.PERF_HEAD_URL
const N = Number(process.env.PERF_SAMPLES ?? 9)
const OUT = process.env.PERF_OUT ?? join(__dirname, "results", "perf-paired.json")

type P = { page: string; who: keyof typeof persona; extra?: Overrides }
const PAGES: P[] = [
  { page: "home", who: "smbOwner" },
  { page: "goal-detail", who: "smbMember" },
  { page: "approvals", who: "enterpriseAdmin" },
  { page: "play-detail/pipeline_recovery", who: "smbOwner" },
  { page: "run-detail", who: "smbMember" },
  { page: "settings-enterprise?section=command-center", who: "enterpriseAdmin", extra: enterpriseReads },
]
type Sample = { ttfb: number; dcl: number; load: number; lcp: number | null; jsBytes: number }

async function sample(browser: Browser, origin: string, p: P): Promise<Sample> {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
  const page = await ctx.newPage()
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (r) => r.abort("blockedbyclient"))
  await installOverrides(page, { ...persona[p.who], ...p.extra })
  await page.addInitScript(() => {
    const w = window as unknown as { __lcp: number | null }
    w.__lcp = null
    new PerformanceObserver((list) => {
      const last = list.getEntries().at(-1)
      if (last) w.__lcp = last.startTime
    }).observe({ type: "largest-contentful-paint", buffered: true })
  })
  await page.goto(`${origin}/e2e/shots/${p.page}`, { waitUntil: "load" })
  await page.waitForLoadState("networkidle")
  const m = await page.evaluate(() => {
    const nav = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming
    const js = (performance.getEntriesByType("resource") as PerformanceResourceTiming[])
      .filter((r) => r.initiatorType === "script" || r.name.endsWith(".js"))
      .reduce((sum, r) => sum + (r.encodedBodySize || 0), 0)
    return {
      ttfb: nav.responseStart - nav.startTime,
      dcl: nav.domContentLoadedEventEnd - nav.startTime,
      load: nav.loadEventEnd - nav.startTime,
      lcp: (window as unknown as { __lcp: number | null }).__lcp,
      jsBytes: js,
    }
  })
  await ctx.close()
  return m
}

const median = (xs: number[]) => {
  const s = [...xs].sort((a, b) => a - b)
  const mid = Math.floor(s.length / 2)
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2
}

test.describe("Paired performance (on demand)", () => {
  test.skip(!BASE || !HEAD, "set PERF_BASE_URL and PERF_HEAD_URL to two next start servers")

  test("base vs head, alternating", async ({ browser }, info) => {
    test.skip(info.project.name !== "desktop-chromium", "desktop only")
    test.setTimeout(30 * 60_000)
    const report: Record<string, unknown> = { samples: N, base: BASE, head: HEAD, browser: browser.version(), pages: {} }
    for (const p of PAGES) {
      await sample(browser, BASE!, p)
      await sample(browser, HEAD!, p)
      const a: Sample[] = [], b: Sample[] = []
      for (let i = 0; i < N; i++) {
        if (i % 2 === 0) { a.push(await sample(browser, BASE!, p)); b.push(await sample(browser, HEAD!, p)) }
        else { b.push(await sample(browser, HEAD!, p)); a.push(await sample(browser, BASE!, p)) }
      }
      const metrics = ["ttfb", "dcl", "load", "lcp", "jsBytes"] as const
      const row: Record<string, unknown> = {}
      for (const k of metrics) {
        const av = a.map((s) => s[k] ?? NaN), bv = b.map((s) => s[k] ?? NaN)
        const diffs = av.map((x, i) => bv[i] - x)
        row[k] = { baseMedian: median(av), headMedian: median(bv), medianPairedDiff: median(diffs), headSlowerIn: diffs.filter((d) => d > 0).length, of: N }
      }
      ;(report.pages as Record<string, unknown>)[p.page] = row
    }
    mkdirSync(join(OUT, ".."), { recursive: true })
    writeFileSync(OUT, JSON.stringify(report, null, 2) + "\n")
  })
})
