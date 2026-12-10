/**
 * Dev-only page for the Driving mode layout (native design slice 6). The app has no way to open
 * Driving mode until the Voice engine publishes its hands-free contract (FRONT-007.D1), so the
 * rendered checks and screenshots draw it here with fixed values. `vite build` bundles index.html
 * alone, so this page is never part of the app.
 * Query: ?state=listening|answering|paused&waiting=3&saved=1
 */
import { StrictMode, useState } from "react"
import { createRoot } from "react-dom/client"
import { Driving, type DrivingState } from "../src/screens/Driving"
import { applyPlatform } from "../src/lib/platform"
import "../src/styles.css"

applyPlatform()

const q = new URLSearchParams(location.search)
const start = (q.get("state") ?? "listening") as DrivingState
const waiting = q.has("waiting") ? Number(q.get("waiting")) : null

function Page() {
  const [state, setState] = useState<DrivingState>(start)
  const [muted, setMuted] = useState(false)
  const [ended, setEnded] = useState(false)
  if (ended) return <p role="status">Driving mode ended</p>
  return (
    <Driving
      state={state}
      workspace="Acme Inc."
      waiting={waiting}
      muted={muted}
      saved={q.get("saved") === "1"}
      onMute={() => setMuted((m) => !m)}
      onStop={() => setState("listening")}
      onResume={() => setState("listening")}
      onEnd={() => setEnded(true)}
    />
  )
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Page />
  </StrictMode>,
)
