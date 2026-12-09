import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona } from "./fixtures"

// DIAGNOSTIC ONLY (not committed): does a focus event re-read the assignment after a reload?
// "old": the pre-5fc9c1953 timing, 5.5 s counted from the reload. "new": counted from the page's read.
const JOB = "job_shot_blocked"
const READ = `GET /api/agent-jobs/${JOB}`
const job = { jobId: JOB, kind: "agent_task", status: "completed", attempts: 1, error: null, createdAt: "2026-12-08T07:00:00Z", finishedAt: "2026-12-08T07:05:00Z",
  result: { agent_name: "Deal desk agent", answer: "Three Q4 renewals are at risk.", destination: "HubSpot", requires_approval: false } }
async function firstRead(page: Page, t0: number) {
  for (;;) { if ((await calls(page, READ)) >= 1) return Date.now() - t0; await page.waitForTimeout(25) }
}
for (const mode of ["old", "new"] as const) {
  for (let i = 0; i < 3; i++) {
    test(`${mode} timing #${i + 1}`, async ({ page }, info) => {
      await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (r) => r.abort("blockedbyclient"))
      await installOverrides(page, { ...persona.smbOwner, [`/api/agent-jobs/${JOB}`]: { body: job } })
      await page.goto("/e2e/shots/assignment-detail")
      await page.getByRole("button", { name: "Push", exact: true }).waitFor()
      const t0 = Date.now()
      await page.reload()
      const reading = firstRead(page, t0) // measured concurrently in both modes
      if (mode === "new") await reading
      const waitFrom = Date.now()
      await page.waitForTimeout(5500)
      const readAt = await reading
      const focusAt = Date.now() - t0
      const before = await calls(page, READ)
      await page.evaluate(() => window.dispatchEvent(new Event("focus")))
      await page.waitForTimeout(1500)
      const after = await calls(page, READ)
      const line = `DIAG ${info.project.name} ${mode}#${i + 1}: read +${readAt}ms, focus +${focusAt}ms, gap ${focusAt - readAt}ms, reads before focus ${before}, after ${after}, revalidated=${after > before} (wait began +${waitFrom - t0}ms)`
      console.log(line)
      info.annotations.push({ type: "diag", description: line })
      expect(true).toBe(true)
    })
  }
}
