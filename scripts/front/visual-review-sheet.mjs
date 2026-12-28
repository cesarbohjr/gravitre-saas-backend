#!/usr/bin/env node
/**
 * Builds a self-contained review sheet for candidate screenshots, each next to the reviewed picture of the same page,
 * browser and screen size, for a person to approve or reject. Nothing here becomes a baseline.
 *
 *   node scripts/front/visual-review-sheet.mjs <candidates-dir> <out.html>
 *
 * <candidates-dir> is what an FJ_CANDIDATES run wrote: <project>/<spec>/<name>.png, plus BROWSER.candidate.json and
 * reviewed-hashes.{before,after}.txt. Next to <out.html> it writes signoff-manifest.json: every image with its sha256,
 * the capture's provenance and the approved-baseline hash receipt, and one verdict per page per browser, all
 * "pending" until a person records them. The sheet only reads images; it never renders or changes one.
 */
import { createHash } from "node:crypto"
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"

const [dir, out] = process.argv.slice(2)
if (!dir || !out) {
  console.error("usage: visual-review-sheet.mjs <candidates-dir> <out.html>")
  process.exit(2)
}
const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..")
const baselines = path.join(repo, "e2e/front-journey/__screenshots__")
const spec = "visual-baselines.spec.ts"
const reviewed = JSON.parse(readFileSync(path.join(baselines, "BROWSER.json"), "utf8"))
const versions = existsSync(path.join(dir, "BROWSER.candidate.json"))
  ? JSON.parse(readFileSync(path.join(dir, "BROWSER.candidate.json"), "utf8"))
  : {}

const sha256 = (file) => createHash("sha256").update(readFileSync(file)).digest("hex")
const img = (file) => (existsSync(file) ? `<img src="data:image/png;base64,${readFileSync(file).toString("base64")}" alt="">` : "<p class=missing>missing</p>")
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c])

/** Listed first, in this order; the rest follow alphabetically. */
const first = (order) => (a, b) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99) || a.localeCompare(b)
const projects = readdirSync(dir).filter((p) => existsSync(path.join(dir, p, spec))).sort(first(["desktop-chromium", "mobile-chromium"]))
const names = [...new Set(projects.flatMap((p) => readdirSync(path.join(dir, p, spec)).filter((f) => f.endsWith(".png"))))].sort(
  first(["goal-detail.png", "approvals.png", "run-detail.png"]),
)
const savedFile = (project, name) => path.join(baselines, project, spec, name)
const savedOn = (project) => reviewed[project.split("-").pop()] ?? null
if (!projects.length || !names.length) {
  console.error(`no candidate images under ${dir}/<project>/${spec}/`)
  process.exit(1)
}

const receipt = (f) => (existsSync(path.join(dir, f)) ? sha256(path.join(dir, f)) : null)
const before = receipt("reviewed-hashes.before.txt")
const after = receipt("reviewed-hashes.after.txt")
// The approved baselines the sheet shows now must be the ones the capture hashed.
const now = existsSync(path.join(dir, "reviewed-hashes.after.txt"))
  ? readFileSync(path.join(dir, "reviewed-hashes.after.txt"), "utf8").split("\n").filter(Boolean).every((line) => {
      const [hash, rel] = line.split(/\s+/)
      const file = path.join(baselines, rel)
      return existsSync(file) && sha256(file) === hash
    })
  : false
const manifest = {
  status: "CAPTURE ONLY: not approved. No image is a baseline until a person records a verdict for every page and browser under the review procedure in e2e/front-journey/__screenshots__/REVIEW.md.",
  capture: { source: versions.source ?? null, buildId: versions.buildId ?? null, server: versions.server ?? null, reviewOnly: versions.reviewOnly === true },
  browsers: Object.fromEntries(projects.map((p) => [p, versions[p] ?? null])),
  approvedBaselines: { browser: Object.fromEntries(projects.map((p) => [p, savedOn(p)])), hashListBefore: before, hashListAfter: after, unchangedDuringCapture: before !== null && before === after, matchCurrentCheckout: now },
  pages: names.map((name) => ({
    page: name.replace(/\.png$/, ""),
    candidates: Object.fromEntries(projects.map((p) => [p, { baseline: existsSync(savedFile(p, name)) ? sha256(savedFile(p, name)) : null, sha256: existsSync(path.join(dir, p, spec, name)) ? sha256(path.join(dir, p, spec, name)) : null, verdict: "pending", reviewer: null, reason: null }])),
  })),
}
writeFileSync(path.join(path.dirname(out), "signoff-manifest.json"), JSON.stringify(manifest, null, 1) + "\n")

const short = (h) => (h ? `<code title="${h}">${h.slice(0, 12)}…</code>` : "<span class=missing>none</span>")
const rows = manifest.pages
  .map(({ page, candidates }) => {
    const name = `${page}.png`
    const pairs = projects
      .map((p) => {
        const c = candidates[p]
        const same = c.baseline && c.baseline === c.sha256 ? " (identical)" : ""
        return `<h3>${esc(p)}${same}</h3><div class="row${p.startsWith("mobile") ? " phone" : ""}">
<figure><figcaption>Saved picture${savedOn(p) ? `, ${esc(savedOn(p))}` : ""} ${short(c.baseline)}</figcaption>${img(savedFile(p, name))}</figure>
<figure><figcaption>New build${versions[p] ? `, ${esc(versions[p])}` : ""} ${short(c.sha256)}</figcaption>${img(path.join(dir, p, spec, name))}</figure></div>`
      })
      .join("")
    const verdicts = projects
      .map((p) => `<tr><td>${esc(p)}</td><td>${short(candidates[p].sha256)}</td><td>☐ approve ☐ reject</td><td>reason: ______________</td><td>reviewer, date: ______________</td></tr>`)
      .join("")
    return `<section><h2>${esc(page)}</h2>${pairs}
<table class=verdict><tr><th>Browser</th><th>Image</th><th>Verdict</th><th>Reason</th><th>Signed</th></tr>${verdicts}</table></section>`
  })
  .join("\n")
const header = `<table class=meta>
<tr><th>Status</th><td><strong>Capture only, not approved.</strong> Every verdict below is pending.</td></tr>
<tr><th>Source</th><td><code>${esc(versions.source ?? "unknown")}</code>, build <code>${esc(versions.buildId ?? "unknown")}</code>, served by <code>next start</code> (${esc(versions.server ?? "unknown")})</td></tr>
<tr><th>Browsers</th><td>${projects.map((p) => `${esc(p)}: ${esc(versions[p] ?? "unknown")}`).join("; ")}</td></tr>
<tr><th>Approved baselines</th><td>${projects.map((p) => `${esc(p)}: ${esc(savedOn(p) ?? "none")}`).join("; ")}; hash list before ${short(before)}, after ${short(after)}: ${before && before === after ? "unchanged during the capture" : "<span class=missing>CHANGED or missing</span>"}; ${now ? "match the files shown here" : "<span class=missing>do not match the files shown here</span>"}</td></tr>
<tr><th>Manifest</th><td><code>signoff-manifest.json</code> (same folder): image sha256s and one verdict per page per browser</td></tr>
</table>`

writeFileSync(
  out,
  `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Candidate screenshots for review</title>
<style>body{font:14px/1.4 system-ui,sans-serif;margin:24px;color:#111}h1{font-size:20px}h2{font-size:16px;margin:32px 0 8px}
.row{display:grid;grid-template-columns:1fr 1fr;gap:12px}.phone{max-width:860px}h3{font-size:13px;margin:16px 0 4px}figure{margin:0}img{width:100%;border:1px solid #ccc}
figcaption{font-size:12px;color:#444;margin-bottom:4px}.missing{color:#a00}table{border-collapse:collapse;margin:8px 0}td,th{border:1px solid #ccc;padding:4px 8px;text-align:left;font-size:13px}.meta th{width:11em}</style></head><body>
<h1>Candidate screenshots for review: NOT baselines</h1>
${header}
<p>Candidates rendered from <code>${esc(versions.source ?? "unknown source")}</code> by an <code>FJ_CANDIDATES</code> run. Same fixtures, clock, seed, light scheme and reduced motion as the saved pictures. Compare layout, copy and state, not anti-aliasing. Approved images are copied into <code>e2e/front-journey/__screenshots__/&lt;project&gt;/</code>, and <code>BROWSER.json</code> and <code>REVIEW.md</code> are updated in the same commit.</p>
${rows}
</body></html>
`,
)
console.log(`${out}: ${names.length} pages × ${projects.length} candidate project(s): ${projects.join(", ")}`)
