import { defineConfig, devices } from "@playwright/test"
import { mergeE2eProcessEnv } from "./e2e/load-env"

/**
 * Standing guard for the voice duplex capture regression (suspended AudioContext
 * starved the ScriptProcessor, so "listening" sent zero PCM).
 *
 * Deliberately separate from playwright.config.ts. Two transports:
 * - HTTP duplex: the harness mocks the Deepgram socket and every /api/voice fetch.
 * - Pipecat (production): the browser talks to a local server that runs the
 *   production Pipecat pipeline builder with scripted STT/TTS/LLM and an
 *   in-memory Supabase (backend/tests/e2e/pipecat_voice_harness_server.py).
 *   The full FastAPI app is not booted.
 */

const e2eEnv = mergeE2eProcessEnv()
const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3021"
const webPort = new URL(baseURL).port || "3021"
const pipecatHarnessURL = process.env.PIPECAT_HARNESS_URL ?? "http://127.0.0.1:8799"
const pipecatHarnessPort = new URL(pipecatHarnessURL).port || "8799"
const pipecatHarnessPython = process.env.PIPECAT_HARNESS_PYTHON ?? "python"
const scriptedRenderFlag = process.env.VOICE_SCRIPTED_RENDER_SMOKE === "1" ? " --scripted-render-smoke" : ""

export default defineConfig({
  testDir: "./e2e",
  testMatch: ["**/voice-duplex-browser.spec.ts", "**/voice-turn-controls.spec.ts", "**/voice-matched-comparison.spec.ts"],
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: 1,
  reporter: process.env.CI ? [["github"], ["list"]] : [["list"]],
  timeout: 120_000,
  expect: { timeout: 30_000 },
  use: {
    baseURL,
    // Signed acceptance tokens are disposable, but never record their WebSocket URL.
    trace: process.env.GRAVITRE_PCM_CORE_CHROMIUM === "1" ? "off" : "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
    launchOptions: {
      args: [
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
        "--autoplay-policy=user-gesture-required",
      ],
    },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  // PLAYWRIGHT_REUSE_SERVER targets an already-running dev server; Next refuses a
  // second instance and probing the root route can outlast the boot timeout.
  webServer:
    process.env.PLAYWRIGHT_REUSE_SERVER === "1"
      ? undefined
      : [
          {
            // The joined shortcut is deliberately private to the loopback
            // fixture. Do not enumerate or bind other host interfaces.
            command: process.env.GRAVITRE_PCM_CORE_CHROMIUM === "1"
              ? `pnpm dev --hostname 127.0.0.1 --port ${webPort}`
              : `pnpm dev --port ${webPort}`,
            cwd: "apps/web",
            url: `${baseURL}/e2e/voice-duplex`,
            timeout: 300_000,
            env: {
              ...e2eEnv,
              PORT: webPort,
              NEXT_PUBLIC_PLAYWRIGHT_E2E: "1",
              NEXT_PUBLIC_VOICE_WS_BASE: pipecatHarnessURL,
              PLAYWRIGHT_E2E: "1",
            },
          },
          ...(process.env.GRAVITRE_PCM_CORE_CHROMIUM === "1" ? [] : [{
            command: `${pipecatHarnessPython} -m tests.e2e.pipecat_voice_harness_server --port ${pipecatHarnessPort}${scriptedRenderFlag}`,
            cwd: "backend",
            url: `${pipecatHarnessURL}/health`,
            timeout: 120_000,
            env: { PYTHONPATH: ".", VOICE_BROWSER_LIVE_PROVIDER: process.env.VOICE_BROWSER_LIVE_PROVIDER ?? "0",
              VOICE_BROWSER_ACCEPTANCE_KEY: process.env.VOICE_BROWSER_ACCEPTANCE_KEY ?? "",
              VOICE_BROWSER_CANDIDATE_ID: process.env.VOICE_BROWSER_CANDIDATE_ID ?? "",
              VOICE_BROWSER_MODEL: process.env.VOICE_BROWSER_MODEL ?? "" },
          }]),
        ],
})
