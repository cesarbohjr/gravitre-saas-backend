import { existsSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { expect, test, type Page } from "@playwright/test"
import { enterpriseReads, installOverrides, persona, type Overrides } from "./fixtures"

/**
 * FRONT-001 annotated comparisons for the three contrast fixes in 28d470bed. On demand only
 * (FRONT001_SHOTS=1): this writes evidence, it doesn't gate anything.
 *
 * "After" is the page as built from this source. "Before" is the same rendered page with the
 * 28d470bed pre-image value put back on the same elements (the commit changed only these colors),
 * not a build of its parent. axe-core's color-contrast rule measures both, so the ratios come from
 * the browser, not from hand arithmetic. Design approval of the new values is separate and pending.
 */
const OUT = join(__dirname, "..", "..", "docs", "delivery", "front-001-contrast")

type Finding = {
  id: string
  page: string
  who: keyof typeof persona
  extra?: Overrides
  selector: string
  /** The 28d470bed pre-image value for `color`. */
  before: string
  beforeLabel: string
  afterLabel: string
}

const FINDINGS: Finding[] = [
  {
    id: "1-amber-pending-pill",
    page: "play-detail/pipeline_recovery",
    who: "smbOwner",
    selector: '[class*="g-approval-bright"]',
    before: "var(--g-approval)",
    beforeLabel: "text: --g-approval on its 12% tint",
    afterLabel: "text: --g-approval-bright on the same tint",
  },
  {
    id: "2-run-none-recorded",
    page: "run-detail",
    who: "smbMember",
    selector: 'text="None recorded"',
    before: "color-mix(in oklab, var(--muted-foreground) 70%, transparent)",
    beforeLabel: "text: muted-foreground at 70%",
    afterLabel: "text: muted-foreground",
  },
  {
    id: "3-enterprise-small-text",
    page: "settings-enterprise?section=command-center",
    who: "enterpriseAdmin",
    extra: enterpriseReads,
    selector: ".ent-updated",
    before: "var(--gs-faint)",
    beforeLabel: "text: --gs-faint",
    afterLabel: "text: --gs-muted",
  },
]

/** The same axe-core copy as accessibility-axe.spec.ts: apps/web → eslint-config-next → eslint-plugin-jsx-a11y → axe-core. */
function axePath(): string {
  const sibling = (pkgDir: string, name: string) => realpathSync(join(realpathSync(pkgDir), "..", name))
  const next = join(__dirname, "..", "..", "apps", "web", "node_modules", "eslint-config-next")
  const file = join(sibling(sibling(next, "eslint-plugin-jsx-a11y"), "axe-core"), "axe.min.js")
  if (!existsSync(file)) throw new Error(`axe-core not found at ${file}`)
  return file
}

/** axe color-contrast on the marked element only: its measured ratio and verdict. */
async function contrast(page: Page): Promise<{ ratio: number | null; fg: string | null; bg: string | null; verdict: string }> {
  return page.evaluate(async () => {
    type Node = { any: Array<{ data?: { contrastRatio?: number; fgColor?: string; bgColor?: string } }> }
    type Res = { violations: Array<{ nodes: Node[] }>; passes: Array<{ nodes: Node[] }>; incomplete: Array<{ nodes: Node[] }> }
    const w = window as unknown as { axe: { run: (ctx: unknown, opts: unknown) => Promise<Res> } }
    const r = await w.axe.run({ include: [["[data-front001]"]] }, { runOnly: { type: "rule", values: ["color-contrast"] } })
    for (const [verdict, list] of [["fails AA", r.violations], ["passes AA", r.passes], ["needs review", r.incomplete]] as const) {
      const d = list[0]?.nodes[0]?.any[0]?.data
      if (d) return { ratio: d.contrastRatio ?? null, fg: d.fgColor ?? null, bg: d.bgColor ?? null, verdict }
    }
    return { ratio: null, fg: null, bg: null, verdict: "not measured" }
  })
}

test.describe("FRONT-001 contrast comparisons (on demand)", () => {
  test.skip(!process.env.FRONT001_SHOTS, "set FRONT001_SHOTS=1 to write the comparison evidence")

  for (const f of FINDINGS) {
    test(f.id, async ({ page }, info) => {
      await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" })
      await installOverrides(page, { ...persona[f.who], ...f.extra })
      await page.goto(`/e2e/shots/${f.page}`)
      await page.waitForLoadState("networkidle")
      const el = page.locator(f.selector).first()
      await expect(el).toBeVisible()
      await el.scrollIntoViewIfNeeded()
      await el.evaluate((n) => n.setAttribute("data-front001", ""))
      await page.addScriptTag({ path: axePath() })

      // The element plus some of its surroundings, so the reviewer sees it in place.
      const box = await el.boundingBox()
      if (!box) throw new Error("no box")
      const vp = page.viewportSize() ?? { width: 1280, height: 800 }
      const pad = 48
      const x = Math.max(0, box.x - pad), y = Math.max(0, box.y - pad)
      const clip = { x, y, width: Math.min(vp.width - x, box.width + pad * 2 + 240), height: Math.min(vp.height - y, box.height + pad * 2) }

      const dir = join(OUT, info.project.name)
      mkdirSync(dir, { recursive: true })
      const after = await contrast(page)
      await page.screenshot({ path: join(dir, `${f.id}-after.png`), clip, animations: "disabled" })
      await el.evaluate((n, c) => { (n as HTMLElement).style.setProperty("color", c, "important") }, f.before)
      const before = await contrast(page)
      await page.screenshot({ path: join(dir, `${f.id}-before.png`), clip, animations: "disabled" })

      const record = { id: f.id, page: `/e2e/shots/${f.page}`, persona: f.who, selector: f.selector, project: info.project.name,
        viewport: vp, before: { value: f.before, label: f.beforeLabel, ...before }, after: { label: f.afterLabel, ...after } }
      writeFileSync(join(dir, `${f.id}.json`), JSON.stringify(record, null, 2) + "\n")

      // Annotated board: before and after side by side, each with its value, colors and axe ratio.
      const img = (name: string) => `data:image/png;base64,${readFileSync(join(dir, name)).toString("base64")}`
      const side = (title: string, file: string, label: string, m: typeof after) => `
        <figure><figcaption><b>${title}</b> · ${label}<br>
        axe color-contrast: <b>${m.ratio ?? "?"}:1</b> (${m.verdict}; AA needs 4.5:1) · fg ${m.fg} on bg ${m.bg}</figcaption>
        <img src="${img(file)}"></figure>`
      await page.setViewportSize({ width: 1400, height: 900 })
      await page.setContent(`<!doctype html><html><body style="margin:0;padding:20px;font:14px/1.45 system-ui,sans-serif;color:#111;background:#fff">
        <h1 style="font-size:17px;margin:0 0 4px">FRONT-001 · ${f.id} · ${info.project.name}</h1>
        <p style="margin:0 0 14px;color:#333">${record.page} as ${f.who}. Fixed in 28d470bed. "Before" puts the pre-image value back on the same
        rendered element; it is not a build of the parent commit. Design approval of the new value: <b>PENDING</b> (separate).</p>
        <div style="display:flex;gap:20px;align-items:flex-start">${side("Before", `${f.id}-before.png`, `${f.beforeLabel} (${f.before})`, before)}
        ${side("After", `${f.id}-after.png`, f.afterLabel, after)}</div>
        <style>figure{margin:0;flex:1;border:1px solid #ccc;padding:10px}figcaption{margin-bottom:8px}img{max-width:100%;border:1px dashed #999}</style>
        </body></html>`)
      await page.locator("body").screenshot({ path: join(dir, `${f.id}-annotated.png`) })
      expect(before.verdict).toBe("fails AA")
      expect(after.verdict).toBe("passes AA")
    })
  }
})
