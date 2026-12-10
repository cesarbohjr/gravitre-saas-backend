/**
 * Rendered-test harness for the desktop app: the real App in a plain browser, signed in with a
 * seeded session in the browser store (the app's own non-Tauri path), talking to the production
 * API origin, which the Playwright spec answers itself. Served only by the Vite dev server for
 * e2e; `vite build` bundles index.html alone, so this page is never part of the app. It skips
 * StartupGate, which needs Tauri's app identifier.
 */
import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import App from "../src/App"
import { PRODUCTION_PROFILE } from "../src/lib/profile"
import "../src/styles.css"

if (!new URLSearchParams(location.search).has("signedOut")) {
  localStorage.setItem(
    "gravitre.desktop.session",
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
} else localStorage.removeItem("gravitre.desktop.session")

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
