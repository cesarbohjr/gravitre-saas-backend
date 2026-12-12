import { defineConfig, devices } from "@playwright/test"

// Integration's signed-in Goal measurement readback check against the DISPOSABLE local stack only.
// Servers (backend :8000, web :3000, Auth :54321) are started outside this config.
const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3000"
if (!/^http:\/\/localhost:\d+$/.test(baseURL)) throw new Error("Signed-in Goal readback check runs on localhost only")

export default defineConfig({
  testDir: ".",
  testMatch: "goal-readback-signed-in.spec.ts",
  fullyParallel: false,
  forbidOnly: true,
  retries: 0,
  workers: 1,
  reporter: [["list"]],
  timeout: 420_000,
  expect: { timeout: 60_000 },
  use: { baseURL, trace: "off", video: "off", screenshot: "only-on-failure" },
  projects: [{
    name: "chromium",
    use: {
      ...devices["Desktop Chrome"],
      launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
    },
  }],
})
