#!/usr/bin/env node
/**
 * Playback-continuity harness for streamed voice PCM (SYNTHETIC).
 *
 * Feeds a synthetic speech-like 24 kHz stream through the real player code in
 * headless Chromium, with Pipecat pacing (40 ms chunks sent every 20 ms),
 * 0..300 ms per-message delivery jitter, optional odd-length messages, and a
 * mid-stream flush (barge-in) followed by a second reply. The output is
 * recorded with an AudioWorklet tap and scanned for discontinuities.
 *
 * Usage (from apps/web):
 *   node scripts/voice-playback-continuity/run.mjs [--out results.json] [--quick] [--enforce]
 * Env: PLAYWRIGHT_MODULE (path to a playwright / @playwright/test package),
 *      CHROMIUM_PATH (browser executable; default: Playwright's bundled one).
 */
import { createServer } from "node:http"
import { readFile, writeFile } from "node:fs/promises"
import { createRequire } from "node:module"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { continuityViolations } from "./standing-gate.mjs"
import { analyse } from "./analyse.mjs"
import { pairedMatrixOptions } from "./jitter-profile.mjs"

const here = path.dirname(fileURLToPath(import.meta.url))
const webRoot = path.resolve(here, "../..")
const require = createRequire(import.meta.url)
const args = process.argv.slice(2)
const outPath = args.includes("--out") ? args[args.indexOf("--out") + 1] : null
const quick = args.includes("--quick")
const enforce = args.includes("--enforce")
const { jitterProfile, seeds } = pairedMatrixOptions(args, { quick, enforce })
const reserveCandidate = args.includes("--reserve-candidate")
const adaptiveRecovery = args.includes("--adaptive-recovery")
if (adaptiveRecovery && (!enforce || reserveCandidate)) throw new Error("Adaptive recovery requires isolated unchanged standing gate")
if (reserveCandidate && !enforce) throw new Error("The reserve candidate requires the unchanged standing gate")
if (args.includes("--compare-policies") || process.env.VOICE_COMPARISON_SEED !== undefined) {
  throw new Error("Buffer-policy comparison is a separate Voice acceptance gate")
}
if (enforce && process.env.SCENARIO_FILTER) throw new Error("Enforced matrix cannot be filtered")

const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "@playwright/test")
function loadEsbuild() {
  // esbuild is not a direct dependency; reach it through vitest -> vite.
  try {
    return require("esbuild")
  } catch {
    const viaVitest = createRequire(require.resolve("vitest/package.json"))
    return createRequire(viaVitest.resolve("vite/package.json"))("esbuild")
  }
}
const esbuild = loadEsbuild()

const bundle = await esbuild.build({
  entryPoints: [path.join(here, "page.ts")],
  bundle: true,
  write: false,
  format: "esm",
  target: "es2020",
  tsconfig: path.join(webRoot, "tsconfig.json"),
  logLevel: "warning",
  // Next inlines these; the harness never reads them.
  define: { "process.env": "{}", "process.env.NODE_ENV": "\"production\"" },
})
const pageJs = bundle.outputFiles[0].text
const html = `<!doctype html><meta charset="utf-8"><title>continuity</title><script type="module" src="/harness.js"></script>`

const server = createServer(async (req, res) => {
  const url = new URL(req.url, "http://x")
  if (url.pathname === "/") return res.writeHead(200, { "content-type": "text/html" }).end(html)
  if (url.pathname === "/harness.js") return res.writeHead(200, { "content-type": "text/javascript" }).end(pageJs)
  if (url.pathname.startsWith("/voice-worklets/")) {
    try {
      const body = await readFile(path.join(webRoot, "public", url.pathname))
      return res.writeHead(200, { "content-type": "text/javascript" }).end(body)
    } catch {
      /* fall through */
    }
  }
  res.writeHead(404).end()
})
await new Promise((r) => server.listen(0, "127.0.0.1", r))
const base = `http://127.0.0.1:${server.address().port}/`

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH || undefined,
  args: ["--autoplay-policy=no-user-gesture-required"],
})
const page = await browser.newPage()
page.on("pageerror", (e) => console.error("[pageerror]", e.message))
page.on("console", (m) => {
  if (m.type() === "error" || m.type() === "warning") console.error("[page]", m.text())
})
await page.goto(base)
await page.waitForFunction(() => window.harnessReady === true)

const matrix = []
for (const pacing of [2, 1])
  for (const ctxRate of [48000, 44100])
    for (const oddSplit of [false, true])
      for (const seed of seeds)
        for (const impl of enforce ? ["after"] : ["before", "after"])
          matrix.push({ impl, ctxRate, seed, oddSplit, pacing, jitterProfile, startupReserve: reserveCandidate, adaptiveRecovery, replyS: 6, flushAtS: 3.2, secondReplyDelayS: 0.4, secondReplyS: 2.5, jitterMaxMs: 300 })

const results = []
const label = (sc) => `${sc.impl} x${sc.pacing} ${sc.ctxRate} ${sc.oddSplit ? "odd" : "even"} seed=${sc.seed}`
const filter = process.env.SCENARIO_FILTER ? new RegExp(process.env.SCENARIO_FILTER) : null
for (const sc of matrix) {
  if (filter && !filter.test(label(sc))) continue
  const raw = await page.evaluate((s) => window.runScenario(s), sc)
  const metrics = analyse(raw)
  results.push({ scenario: sc, playerKind: raw.playerKind, recordedS: +(raw.samples.length / raw.sampleRate).toFixed(2), metrics, arrivals: raw.arrivals })
  console.log(
    `${label(sc)} [${results.length}/${matrix.length}] [${raw.playerKind}]`,
    `jumps=${metrics.totals.jumps} hardGapEdges=${metrics.totals.hardGapEdges} gaps=${metrics.totals.gaps} gapMs=${metrics.totals.gapMs}`,
    `flushJumps=${metrics.flush.jumps} flushMax=${metrics.flush.maxJump} startupMs=${metrics.firstStartupMs}/${metrics.secondStartupMs} replyGapMs=${metrics.reply1.gapMs}/${metrics.reply2.gapMs}`,
  )
}
await browser.close()
server.close()
const violations = enforce ? continuityViolations(results, matrix) : []
if (outPath) await writeFile(outPath, JSON.stringify({
  synthetic: true, enforced: enforce, reserveCandidate, adaptiveRecovery, jitterProfile, sourceSha: process.env.VOICE_DUPLEX_SOURCE_SHA ?? null,
  violations, generatedAt: new Date().toISOString(), results,
}, null, 2))
if (violations.length) {
  console.error(JSON.stringify(violations))
  process.exitCode = 1
}
