import { useEffect, useState, type ReactNode } from "react"

import { startupBlock, type DesktopProfile } from "./lib/profile"

type Props = {
  profile: DesktopProfile | { error: string }
  /** Reads the identifier the app was packaged with (Tauri's getIdentifier). */
  readIdentifier: () => Promise<string>
  children: ReactNode
}

/**
 * Renders the app only when its build profile matches the app it was packaged as. Until then it
 * renders nothing (no store, no network, no deep links); on a mismatch it says why and stops.
 */
export function StartupGate({ profile, readIdentifier, children }: Props) {
  const [state, setState] = useState<{ checked: false } | { checked: true; block: string | null }>({ checked: false })
  useEffect(() => {
    let live = true
    readIdentifier().then(
      (id) => { if (live) setState({ checked: true, block: startupBlock(profile, id) }) },
      () => { if (live) setState({ checked: true, block: startupBlock(profile, null) }) },
    )
    return () => { live = false }
  }, [profile, readIdentifier])
  if (!state.checked) return null
  if (state.block) {
    return (
      <main style={{ padding: 32, fontFamily: "system-ui, sans-serif", maxWidth: 520 }}>
        <div role="alert">
          <h1 style={{ fontSize: 18, margin: "0 0 8px" }}>This build can't start</h1>
          <p style={{ margin: 0 }}>{state.block}</p>
        </div>
      </main>
    )
  }
  return <>{children}</>
}
