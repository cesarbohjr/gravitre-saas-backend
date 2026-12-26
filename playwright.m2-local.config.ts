import { defineConfig, devices } from "@playwright/test"

// Reviewer approval and cross-surface readback for the M2 journey, on a disposable local stack only. The servers are
// started by scripts/ci/m2/, never by this config, so nothing
// here can fall back to a hosted backend or Auth project.
const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3000"
if (!/^http:\/\/localhost:\d+$/.test(baseURL)) throw new Error("M2 local journey runs on localhost only")

export default defineConfig({
  testDir: "./e2e/m2-local",
  testMatch: "**/*.spec.ts",
  fullyParallel: false,
  forbidOnly: true,
  retries: 0,
  workers: 1,
  reporter: [["list"]],
  timeout: 420_000,
  expect: { timeout: 60_000 },
  use: {
    baseURL,
    trace: "off",
    video: "off",
    screenshot: "only-on-failure",
  },
  projects: [{
    name: "chromium",
    use: {
      ...devices["Desktop Chrome"],
      // Optional override for a machine whose preinstalled Chromium differs from the pinned build.
      launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
    },
  }],
})
