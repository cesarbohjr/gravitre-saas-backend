import { useEffect, useRef, useState, type ReactNode } from "react"
import { currentPlatform } from "../lib/platform"
import { lockName, type LockStatus } from "../lib/approval-lock"
import { THEMES, type ThemeChoice } from "../lib/theme"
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

/** The microphone, said as a short value with a line under it when there's more to say. */
const MIC: Record<MicState, { value: string | null; sub: string }> = {
  granted: { value: "Allowed", sub: "Asked the first time you talk" },
  prompt: { value: null, sub: "Asked the first time you talk" },
  unknown: { value: null, sub: "Asked the first time you talk" },
  denied: { value: "Off", sub: "Turn it on in your phone's Settings to use Talk." },
}

type Props = {
  version: string
  profile: "production" | "qa"
  persistence: "secure" | "this_launch_only"
  microphone?: () => Promise<MicState>
  /** Face ID / screen lock before approvals. onChange answers why it didn't change, or null. */
  lock: { status: LockStatus | null; on: boolean; onChange: (on: boolean) => Promise<string | null> }
  theme: { choice: ThemeChoice; onChange: (choice: ThemeChoice) => void }
  openWeb: (path: string) => void
  onBack: () => void
}

/**
 * The phone's settings, honestly: what it does today and what is coming. Nothing here is a switch
 * for a feature the phone doesn't have; account, workspace and agent settings open the web.
 */
export function Settings({ version, profile, persistence, microphone = microphonePermission, lock, theme, openWeb, onBack }: Props) {
  const [mic, setMic] = useState<MicState | null>(null)
  const [lockNote, setLockNote] = useState<string | null>(null)
  const [changing, setChanging] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const android = currentPlatform() === "android"
  useEffect(() => heading.current?.focus(), [])
  useEffect(() => {
    let live = true
    void microphone().then((m) => { if (live) setMic(m) })
    return () => { live = false }
  }, [microphone])
  const store = android ? "Kept in Android Keystore" : "Kept in the iPhone Keychain"
  const phone = android ? "phone" : "iPhone"
  const lockTitle = `${lockName(lock.status?.kind ?? "face", android)} to approve`
  const noLock = lock.status !== null && !lock.status.available
  const toggleLock = async () => {
    if (changing) return
    setChanging(true)
    const why = await lock.onChange(!lock.on)
    setChanging(false)
    setLockNote(why)
  }

  return (
    <main className="screen">
      <div className="dnav">
        <button className="nav-btn" aria-label="Back" onClick={onBack}><Icon name="back" /></button>
      </div>
      <h2 id="settings-heading" className="d-title" ref={heading} tabIndex={-1}>Settings</h2>

      <Group title="This phone">
        <li className="srow set-row">
          <span className="set-main">
            <span className="srow-t" id="lock-title">{lockTitle}</span>
            <span className="srow-s">
              {!lock.on
                ? "Off. Approvals are sent without unlocking."
                : noLock
                  ? `This ${phone} has no ${android ? "screen lock" : "Face ID or passcode"} set up, so approvals that need it can't be sent.`
                  : "Asked for medium and high risk, or when the risk isn't known"}
            </span>
          </span>
          <button className="switch" role="switch" aria-checked={lock.on} aria-labelledby="lock-title" disabled={changing} onClick={() => void toggleLock()}>
            <span className="switch-knob" aria-hidden="true" />
          </button>
        </li>
        <Row title="Sign-in" sub={persistence === "secure" ? store : "Only until you close the app"} />
      </Group>
      {lockNote ? <p role="status" className="note">{lockNote}</p> : null}

      <Group title="Appearance">
        <li className="srow set-theme">
          <span className="srow-t" id="theme-title">{android ? "Theme" : "Light or dark"}</span>
          <span className="srow-s">{theme.choice === "system" ? `Follows your ${phone}` : theme.choice === "light" ? "Always light" : "Always dark"}</span>
          <span className="seg theme-seg" role="radiogroup" aria-labelledby="theme-title">
            {THEMES.map((t) => (
              <button key={t.id} role="radio" aria-checked={theme.choice === t.id} onClick={() => theme.onChange(t.id)}>
                {t.label}
              </button>
            ))}
          </span>
        </li>
        <Row title="Text size" sub={`Follows your ${phone}`} />
      </Group>

      <Group title="Microphone">
        <Row title="Talk" sub={mic ? MIC[mic].sub : "Checking…"} value={mic ? MIC[mic].value : null} />
      </Group>

      <Group title="Coming soon" foot="Driving mode will be hands-free and never approves anything.">
        <Row title="Notifications" sub="Until then, approvals show here when you open the app." soon />
        <Row title="Driving mode" sub={android ? "Hands-free, never approves anything" : ""} soon />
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
      <p className="foot set-ver">{profile === "qa" ? "Gravitre QA" : "Gravitre"} {version}</p>
    </main>
  )
}

function Group({ title, foot, children }: { title: string; foot?: string; children: ReactNode }) {
  const id = `set-${title.toLowerCase().replace(/[^a-z]+/g, "-")}`
  return (
    <section aria-labelledby={id}>
      <h3 id={id} className="sec-h">{title}</h3>
      <ul className="grp">{children}</ul>
      {foot ? <p className="foot">{foot}</p> : null}
    </section>
  )
}

function Row({ title, sub, value, soon }: { title: string; sub: string; value?: string | null; soon?: boolean }) {
  return (
    <li className={`srow set-row${soon ? " soon" : ""}`}>
      <span className="set-main">
        <span className="srow-t">{title}</span>
        {sub ? <span className="srow-s">{sub}</span> : null}
      </span>
      {value ? <span className="srow-v">{value}</span> : null}
      {soon ? <span className="pill">Soon</span> : null}
    </li>
  )
}
