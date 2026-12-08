import { defineConfig, devices } from "@playwright/test"

/**
 * FRONT-005/004 rendered journey on isolated local fixtures (see e2e/front-journey/).
 * No backend, no Supabase project, no live provider: the web app runs with the existing
 * /e2e/shots fixture harness and placeholder Supabase values that point at localhost only.
 * This is local evidence, not authenticated acceptance.
 */
const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3001"
const port = new URL(baseURL).port || "3001"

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
      PLAYWRIGHT_E2E: "1",
      NEXT_PUBLIC_PLAYWRIGHT_E2E: "1",
      NEXT_TELEMETRY_DISABLED: "1",
    },
  },
})
