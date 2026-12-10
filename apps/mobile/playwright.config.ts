import { defineConfig, devices } from "@playwright/test"

/**
 * FRONT-007: the phone app rendered in real browser engines, on the dev-only harness page
 * (e2e/harness.html) with Core answered by the spec. WebKit stands in for iOS WKWebView and
 * Chromium for the Android WebView: closer than jsdom, but not a device and not Tauri.
 * Run with the pinned browsers: PLAYWRIGHT_BROWSERS_PATH holding chromium-1228 and webkit-2311.
 */
export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.spec.ts",
  workers: 1,
  retries: 0,
  timeout: 60_000,
  reporter: [["list"]],
  outputDir: "e2e/results",
  use: { baseURL: "http://localhost:1430", trace: "retain-on-failure" },
  projects: [
    { name: "iphone-webkit", use: { ...devices["iPhone 13"] } },
    { name: "android-chromium", use: { ...devices["Pixel 7"] } },
    // 320 CSS px wide: WCAG 1.4.10 reflow, the narrowest phone still in use.
    { name: "small-webkit", use: { ...devices["iPhone SE"] } },
    // The app follows the phone's light or dark setting (native design, 2026-12-10).
    { name: "iphone-webkit-dark", use: { ...devices["iPhone 13"], colorScheme: "dark" } },
    { name: "android-chromium-dark", use: { ...devices["Pixel 7"], colorScheme: "dark" } },
  ],
  webServer: {
    command: "pnpm exec vite --port 1430 --strictPort",
    url: "http://localhost:1430/e2e/harness.html",
    reuseExistingServer: true,
    timeout: 120_000,
  },
})
