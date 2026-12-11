#!/usr/bin/env node
/**
 * Builds a self-contained review sheet for candidate screenshots (Firefox, WebKit) next to the reviewed Chromium
 * baselines, for a person to approve or reject. Nothing here becomes a baseline.
 *
 *   node scripts/front/visual-review-sheet.mjs <candidates-dir> <out.html>
 *
 * <candidates-dir> is what an FJ_CANDIDATES run wrote: <project>/<spec>/<name>.png, plus BROWSER.candidate.json.
 */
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

const img = (file) => (existsSync(file) ? `<img src="data:image/png;base64,${readFileSync(file).toString("base64")}" alt="">` : "<p class=missing>missing</p>")
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c])

const projects = readdirSync(dir).filter((p) => existsSync(path.join(dir, p, spec))).sort()
const names = [...new Set(projects.flatMap((p) => readdirSync(path.join(dir, p, spec)).filter((f) => f.endsWith(".png"))))].sort()
if (!projects.length || !names.length) {
  console.error(`no candidate images under ${dir}/<project>/${spec}/`)
  process.exit(1)
}

const rows = names
  .map((name) => {
    const cells = [
      `<figure><figcaption>desktop-chromium (reviewed baseline, ${esc(reviewed.chromium)})</figcaption>${img(path.join(baselines, "desktop-chromium", spec, name))}</figure>`,
      ...projects.map(
        (p) => `<figure><figcaption>${esc(p)} candidate${versions[p] ? `, ${esc(versions[p])}` : ""}</figcaption>${img(path.join(dir, p, spec, name))}</figure>`,
      ),
    ]
    return `<section><h2>${esc(name.replace(/\.png$/, ""))}</h2><div class=row>${cells.join("")}</div>
<p class=verdict>Verdict per engine: ☐ approve ☐ reject, reason: ____________________</p></section>`
  })
  .join("\n")

writeFileSync(
  out,
  `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Candidate screenshots for review</title>
<style>body{font:14px/1.4 system-ui,sans-serif;margin:24px;color:#111}h1{font-size:20px}h2{font-size:16px;margin:32px 0 8px}
.row{display:grid;grid-template-columns:repeat(${projects.length + 1},1fr);gap:12px}figure{margin:0}img{width:100%;border:1px solid #ccc}
figcaption{font-size:12px;color:#444;margin-bottom:4px}.missing{color:#a00}.verdict{color:#444}</style></head><body>
<h1>Candidate screenshots for review: NOT baselines</h1>
<p>Candidates rendered from <code>${esc(versions.source ?? "unknown source")}</code> by an <code>FJ_CANDIDATES</code> run. Same fixtures, clock, seed, light scheme and reduced motion as the Chromium baselines. Engines render text differently: compare layout, copy and state, not anti-aliasing. Approved images are copied into <code>e2e/front-journey/__screenshots__/&lt;project&gt;/</code>, and <code>BROWSER.json</code> and <code>REVIEW.md</code> are updated in the same commit.</p>
${rows}
</body></html>
`,
)
console.log(`${out}: ${names.length} pages × ${projects.length} candidate project(s): ${projects.join(", ")}`)
