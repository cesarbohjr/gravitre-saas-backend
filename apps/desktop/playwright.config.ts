import { defineConfig } from "@playwright/test"

/**
 * FRONT-006: the desktop app rendered in the engines its window uses (WebKit for macOS WKWebView,
 * Chromium for Windows WebView2), on the dev-only harness page (e2e/harness.html) with Core
 * answered by the spec. Closer than jsdom, but not Tauri and not a packaged build.
 * Size: the window's minimum, 960 × 640 (tauri.conf.json). The webview's zoom keys are off (Tauri's
 * default), so a larger OS text scale reaches the app as a larger window, not as CSS zoom.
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
  use: { baseURL: "http://localhost:1420", trace: "retain-on-failure" },
  projects: [
    { name: "mac-webkit-min", use: { browserName: "webkit", viewport: { width: 960, height: 640 } } },
    { name: "windows-chromium-min", use: { browserName: "chromium", viewport: { width: 960, height: 640 } } },
    // The app follows the system theme unless the person picks one.
    { name: "mac-webkit-dark", use: { browserName: "webkit", viewport: { width: 960, height: 640 }, colorScheme: "dark" } },
    { name: "windows-chromium-dark", use: { browserName: "chromium", viewport: { width: 960, height: 640 }, colorScheme: "dark" } },
  ],
  webServer: {
    command: "pnpm exec vite --port 1420 --strictPort",
    url: "http://localhost:1420/e2e/harness.html",
    reuseExistingServer: true,
    timeout: 120_000,
  },
})
