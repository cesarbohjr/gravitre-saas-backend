import { useEffect, useState, type ReactNode } from "react"
import { phoneStartupBlock, type PhoneProfile } from "../lib/profile"

/**
 * Renders the app only when this build's profile matches the app it was packaged as. Until that is
 * checked nothing renders: no secure-store read, no request, no sign-in link handled.
 */
export function StartupGate(props: {
  profile: PhoneProfile | { error: string }
  readIdentifier: () => Promise<string>
  children: (profile: PhoneProfile) => ReactNode
}) {
  const { profile, readIdentifier } = props
  const [block, setBlock] = useState<string | null | undefined>(undefined)
  useEffect(() => {
    let live = true
    readIdentifier().then(
      (id) => { if (live) setBlock(phoneStartupBlock(profile, id)) },
      () => { if (live) setBlock(phoneStartupBlock(profile, null)) },
    )
    return () => { live = false }
  }, [profile, readIdentifier])
  if (block === undefined) return null
  if (block || "error" in profile) {
    return (
      <main className="screen">
        <div role="alert">
          <h1>This build can't start</h1>
          <p>{block ?? (profile as { error: string }).error}</p>
        </div>
      </main>
    )
  }
  return <>{props.children(profile)}</>
}
