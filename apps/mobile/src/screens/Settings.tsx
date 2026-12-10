import { useEffect, useRef, useState, type ReactNode } from "react"
import { Icon } from "../ui/icons"

export type MicState = "granted" | "denied" | "prompt" | "unknown"

/** The microphone permission as the web view reports it. Unknown when it can't say. */
export async function microphonePermission(): Promise<MicState> {
  try {
    const status = await navigator.permissions?.query({ name: "microphone" as PermissionName })
    return status?.state ?? "unknown"
  } catch {
    return "unknown"
  }
}

/** What the phone can't change: the same pages desktop sends people to. */
export const WEB_LINKS: { label: string; path: string }[] = [
  { label: "Account and sign-in", path: "/settings/profile" },
  { label: "Workspace and team", path: "/settings" },
  { label: "Agents, Plays and Workflows", path: "/agents" },
  { label: "Connectors and sources", path: "/connectors" },
  { label: "Trust & Safety", path: "/trust-safety" },
]

const MIC: Record<MicState, string> = {
  granted: "Allowed",
  prompt: "Asked the first time you talk",
  unknown: "Asked the first time you talk",
  denied: "Off. Turn it on in your phone's Settings to use Talk.",
}

type Props = {
  version: string
  profile: "production" | "qa"
  persistence: "secure" | "this_launch_only"
  microphone?: () => Promise<MicState>
  openWeb: (path: string) => void
  onBack: () => void
}

/**
 * The phone's settings, honestly: what it does today and what it doesn't do yet. Nothing here is a
 * switch for a feature the phone doesn't have; account, workspace and agent settings open the web.
 */
export function Settings({ version, profile, persistence, microphone = microphonePermission, openWeb, onBack }: Props) {
  const [mic, setMic] = useState<MicState | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])
  useEffect(() => {
    let live = true
    void microphone().then((m) => { if (live) setMic(m) })
    return () => { live = false }
  }, [microphone])

  return (
    <main className="screen">
      <div className="dnav">
        <button className="nav-btn" aria-label="Back" onClick={onBack}><Icon name="back" /></button>
      </div>
      <h2 id="settings-heading" className="d-title" ref={heading} tabIndex={-1}>Settings</h2>

      <Group title="This phone">
        <Row title="Sign-in" sub={persistence === "secure" ? "Remembered securely on this phone" : "Only until you close the app"} />
        <Row title="App" sub={`${profile === "qa" ? "Gravitre QA · " : ""}Version ${version}`} />
      </Group>

      <Group title="Appearance">
        <Row title="Light or dark" sub="Follows your phone" />
        <Row title="Text size" sub="Follows your phone" />
      </Group>

      <Group title="Microphone">
        <Row title="Talk" sub={mic ? MIC[mic] : "Checking…"} />
      </Group>

      <Group title="Not on the phone yet">
        <Row title="Notifications" sub="Not on the phone yet. Approvals show here when you open the app." />
        <Row title="Driving mode" sub="Not available yet. It needs hands-free voice that never approves anything." />
      </Group>

      <Group title="Manage on web">
        {WEB_LINKS.map((w) => (
          <li key={w.label}>
            <button className="srow linkrow" onClick={() => openWeb(w.path)}>
              <span className="srow-t">{w.label}</span>
              <Icon name="ext" size={18} />
            </button>
          </li>
        ))}
      </Group>
    </main>
  )
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  const id = `set-${title.toLowerCase().replace(/[^a-z]+/g, "-")}`
  return (
    <section aria-labelledby={id}>
      <h3 id={id} className="sec-h">{title}</h3>
      <ul className="grp">{children}</ul>
    </section>
  )
}

function Row({ title, sub }: { title: string; sub: string }) {
  return (
    <li className="srow">
      <span className="srow-t">{title}</span>
      <span className="srow-s">{sub}</span>
    </li>
  )
}
