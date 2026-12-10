import { defineConfig } from "@playwright/test"

/** The popup and side panel, rendered from the source files with a stand-in for chrome.* (see ui.spec.ts). */
export default defineConfig({
  testDir: ".",
  outputDir: "./results",
  timeout: 60_000,
  workers: 1,
  use: { baseURL: "http://localhost:1440", trace: "off" },
  projects: [
    { name: "chromium-light", use: { browserName: "chromium", colorScheme: "light" } },
    { name: "chromium-dark", use: { browserName: "chromium", colorScheme: "dark" } },
  ],
  webServer: { command: "python3 -m http.server 1440 --bind 127.0.0.1", cwd: "..", url: "http://localhost:1440/popup.html", reuseExistingServer: true },
})
