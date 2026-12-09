import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { App } from "./App"
import { createSessionKeeper } from "./lib/session-keeper"
import { inTauri, memorySecureStore, nativeSecureStore } from "./lib/secure-store"
import "./styles.css"

const keeper = createSessionKeeper(inTauri() ? nativeSecureStore() : memorySecureStore())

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

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App keeper={keeper} openWeb={openWeb} listenForLinks={listenForLinks} />
  </StrictMode>,
)
