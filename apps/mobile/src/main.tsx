import { StrictMode, useMemo } from "react"
import { createRoot } from "react-dom/client"
import { App } from "./App"
import { createSessionKeeper } from "./lib/session-keeper"
import { BUILD_PROFILE, PHONE_IDENTIFIERS, type PhoneProfile } from "./lib/profile"
import { StartupGate } from "./screens/StartupGate"
import { Splash } from "./ui/Splash"
import { inTauri, memorySecureStore, nativeSecureStore } from "./lib/secure-store"
import * as biometric from "@tauri-apps/plugin-biometric"
import { nativeDeviceLock, NO_DEVICE_LOCK } from "./lib/approval-lock"
import { applyTheme, readTheme } from "./lib/theme"
import { createVerifierVault } from "./lib/handoff"
import { applyPlatform } from "./lib/platform"
import "./styles.css"

applyPlatform()


async function openWeb(url: string): Promise<boolean> {
  try {
    if (inTauri()) {
      const { openUrl } = await import("@tauri-apps/plugin-opener")
      await openUrl(url)
    } else {
      window.open(url, "_blank", "noopener")
    }
    return true
  } catch {
    return false
  }
}

function listenForLinks(handle: (url: string) => void): () => void {
  if (!inTauri()) return () => {}
  let stop: (() => void) | null = null
  let cancelled = false
  void import("@tauri-apps/plugin-deep-link").then(async ({ getCurrent, onOpenUrl }) => {
    const first = await getCurrent().catch(() => null)
    first?.forEach(handle)
    const unlisten = await onOpenUrl((urls) => urls.forEach(handle))
    if (cancelled) unlisten()
    else stop = unlisten
  })
  return () => {
    cancelled = true
    stop?.()
  }
}

/** One session keeper per launch, made only after the gate has accepted this build's profile. */
function Phone({ profile }: { profile: PhoneProfile }) {
  const secure = useMemo(() => (inTauri() ? nativeSecureStore() : memorySecureStore()), [])
  const keeper = useMemo(() => createSessionKeeper(secure, profile), [secure, profile])
  const vault = useMemo(() => createVerifierVault(secure), [secure])
  const deviceLock = useMemo(() => (inTauri() ? nativeDeviceLock(biometric) : NO_DEVICE_LOCK), [])
  return <App keeper={keeper} profile={profile} openWeb={openWeb} listenForLinks={listenForLinks} vault={vault} deviceLock={deviceLock} />
}

/** The identifier the app was packaged with. The browser preview has none, so it is the build's own. */
async function readIdentifier(): Promise<string> {
  if (!inTauri()) return "error" in BUILD_PROFILE ? "" : PHONE_IDENTIFIERS[BUILD_PROFILE.name]
  const { getIdentifier } = await import("@tauri-apps/api/app")
  return getIdentifier()
}

// public/theme-boot.js already did this before the first paint; this keeps the two in step.
applyTheme(readTheme())

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <StartupGate profile={BUILD_PROFILE} readIdentifier={readIdentifier}>
      {(profile) => <Phone profile={profile} />}
    </StartupGate>
    <Splash />
  </StrictMode>,
)
