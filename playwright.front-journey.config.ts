import path from "node:path"
import { defineConfig, devices } from "@playwright/test"

/**
 * FRONT-005/004 rendered journey on isolated local fixtures (see e2e/front-journey/).
 * No backend, no Supabase project, no live provider: the web app runs with the existing
 * /e2e/shots fixture harness and placeholder Supabase values that point at localhost only.
 * This is local evidence, not authenticated acceptance.
 */
const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3001"
const port = new URL(baseURL).port || "3001"
// Firefox and WebKit are opt-in (FJ_ENGINES=all): they need their own browser builds for the pinned
// Playwright, which a Chromium-only machine doesn't have. Their results are reported separately.
const otherEngines = process.env.FJ_ENGINES === "all"
/**
 * Candidate screenshots for review (FJ_CANDIDATES=<dir>): written there, never into the reviewed baselines. Used to
 * prepare Firefox and WebKit images for a reviewer; nothing is compared and nothing becomes a baseline until a
 * person approves the images and they are copied into __screenshots__ with BROWSER.json updated.
 */
const candidates = process.env.FJ_CANDIDATES ? path.resolve(process.env.FJ_CANDIDATES) : null
// Physically separate: outside this repository checkout, so a candidate can't land in a tracked path or a commit.
const repoRoot = path.resolve(__dirname)
if (candidates && (candidates === repoRoot || candidates.startsWith(repoRoot + path.sep))) {
  throw new Error("FJ_CANDIDATES must be outside the repository checkout (it must not share a path with the reviewed baselines)")
}

export default defineConfig({
  testDir: "./e2e/front-journey",
  testMatch: "**/*.spec.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 30_000 },
  reporter: [["list"], ["junit", { outputFile: "e2e/front-journey/results/junit.xml" }]],
  outputDir: "e2e/front-journey/results/artifacts",
  // Reviewed screenshot baselines: one directory per project, no OS suffix; they are Linux renders.
  snapshotPathTemplate: candidates
    ? `${candidates}/{projectName}/{testFilePath}/{arg}{ext}`
    : "{testDir}/__screenshots__/{projectName}/{testFilePath}/{arg}{ext}",
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    // Optional: a preinstalled Chromium when the pinned Playwright's own browser isn't installed.
    launchOptions: process.env.PW_CHROMIUM_EXECUTABLE ? { executablePath: process.env.PW_CHROMIUM_EXECUTABLE } : {},
  },
  projects: [
    { name: "desktop-chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } },
    { name: "mobile-chromium", use: { ...devices["Pixel 7"] } },
    ...(otherEngines
      ? [
          { name: "desktop-firefox", use: { ...devices["Desktop Firefox"], viewport: { width: 1280, height: 800 } } },
          { name: "desktop-webkit", use: { ...devices["Desktop Safari"], viewport: { width: 1280, height: 800 } } },
        ]
      : []),
  ],
  webServer: {
    command: `pnpm exec next dev --port ${port}`,
    cwd: "apps/web",
    url: `${baseURL}/e2e/shots/goal-detail`,
    reuseExistingServer: true,
    timeout: 240_000,
    env: {
      NEXT_PUBLIC_SUPABASE_URL: "http://127.0.0.1:54321",
      NEXT_PUBLIC_SUPABASE_ANON_KEY: "local-fixture-anon",
      NEXT_PUBLIC_APP_URL: baseURL,
      FASTAPI_BASE_URL: "http://127.0.0.1:9",
      // Loopback origin the voice harness may open; the socket itself is routed inside the browser.
      NEXT_PUBLIC_VOICE_WS_BASE: "http://127.0.0.1:8799",
      PLAYWRIGHT_E2E: "1",
      NEXT_PUBLIC_PLAYWRIGHT_E2E: "1",
      NEXT_TELEMETRY_DISABLED: "1",
    },
  },
})
