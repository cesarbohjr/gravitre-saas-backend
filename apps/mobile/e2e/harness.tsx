/**
 * Rendered-test harness for the phone app: the real App, signed in with a seeded in-memory
 * session, talking to the production API origin, which the Playwright spec answers itself.
 * Served only by the Vite dev server for e2e; `vite build` bundles index.html alone, so this
 * page is never part of the app.
 */
import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { App } from "../src/App"
import { createSessionKeeper } from "../src/lib/session-keeper"
import { PRODUCTION_PROFILE } from "../src/lib/profile"
import { memorySecureStore } from "../src/lib/secure-store"
import type { DeviceLock, LockResult } from "../src/lib/approval-lock"
import { applyTheme, readTheme } from "../src/lib/theme"

// A stand-in for Face ID: the test sets window.__lockAnswer and reads window.__lockAsked.
const w = window as unknown as { __lockAnswer?: LockResult; __lockAsked?: string[] }
w.__lockAsked = []
const fakeLock: DeviceLock = {
  async status() { return { available: true, kind: "face" } },
  async verify(reason) { w.__lockAsked!.push(reason); return w.__lockAnswer ?? "verified" },
}
applyTheme(readTheme())
import { createVerifierVault } from "../src/lib/handoff"
import { applyPlatform } from "../src/lib/platform"
import "../src/styles.css"

applyPlatform()

const secure = memorySecureStore()
// ?signedOut renders the sign-in screen: no session is seeded.
if (!new URLSearchParams(location.search).has("signedOut")) await secure.set(
  "session",
  JSON.stringify({
    accessToken: "fixture-token",
    refreshToken: "fixture-refresh",
    expiresAt: null,
    orgId: "org-a",
    environment: "production",
    apiBase: PRODUCTION_PROFILE.apiBase,
    appBase: PRODUCTION_PROFILE.appBase,
  }),
)
const keeper = createSessionKeeper(secure, PRODUCTION_PROFILE)

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App keeper={keeper} profile={PRODUCTION_PROFILE} openWeb={async () => true} listenForLinks={() => () => {}} vault={createVerifierVault(secure)} deviceLock={fakeLock} />
  </StrictMode>,
)
