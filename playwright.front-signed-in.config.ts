import { defineConfig, devices } from "@playwright/test"

// Front's signed-in browser assertions against a DISPOSABLE local stack only (directive 7653154301 item 1).
// Platform Integration owns the stack and fixture wiring (Auth, backend, Core's Nango stand-in); this config
// starts no server and accepts only loopback URLs, so it cannot fall back to a hosted backend or provider.
const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3000"
if (!/^http:\/\/localhost:\d+$/.test(baseURL)) throw new Error("Front signed-in checks run on localhost only")

export default defineConfig({
  testDir: "./e2e/front-signed-in",
  testMatch: "**/*.spec.ts",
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
