/** Settings for this computer only. Account, workspace and policies live on the web. */
import { normalizeZoom } from "./zoom"

export type ThemePick = "light" | "dark" | "system"

export type Prefs = {
  theme: ThemePick
  railWide: boolean
  notifyApprovals: boolean
  notifyDone: boolean
  notifyFailed: boolean
  /** Everything else in the shared notifications, such as a finished briefing. */
  notifyNews: boolean
  quietHours: boolean
  micId: string
  /** Show the tray / menu bar icon. */
  tray: boolean
  /** Quiet hours, as hours of the day (0-23); weekends are always quiet. */
  quietFrom: number
  quietTo: number
  /** Epoch ms until which notifications are paused (tray "Pause notifications for 1 hour"). */
  pausedUntil: number
  /** App zoom on this computer, one of lib/zoom's steps (1 = 100%). */
  zoom: number
}

const KEY = "gravitre.desktop.prefs"

export const DEFAULT_PREFS: Prefs = {
  theme: "system",
  railWide: true,
  notifyApprovals: true,
  notifyDone: false,
  notifyFailed: true,
  notifyNews: true,
  quietHours: false,
  micId: "",
  tray: true,
  quietFrom: 18,
  quietTo: 8,
  pausedUntil: 0,
  zoom: 1,
}

export function loadPrefs(): Prefs {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return DEFAULT_PREFS
    // agentId used to be one value for every workspace on this computer. It is now kept per
    // workspace (lib/agent-choice); the old value can't be assigned to a workspace, so it is dropped.
    const { agentId: _legacyAgentId, ...stored } = JSON.parse(raw) as Partial<Prefs> & { agentId?: unknown }
    void _legacyAgentId
    return { ...DEFAULT_PREFS, ...stored, zoom: normalizeZoom(stored.zoom ?? 1) }
  } catch {
    return DEFAULT_PREFS
  }
}

export function savePrefs(prefs: Prefs) {
  try {
    localStorage.setItem(KEY, JSON.stringify(prefs))
  } catch {
    /* private mode */
  }
}

/** Inside the quiet window on weekdays (6:00 PM to 8:00 AM by default), and all weekend. */
export function inQuietHours(now = new Date(), from = 18, to = 8): boolean {
  const day = now.getDay()
  if (day === 0 || day === 6) return true
  const h = now.getHours()
  return from > to ? h >= from || h < to : h >= from && h < to
}

export function hourLabel(h: number): string {
  const d = new Date(2000, 0, 1, h, 0)
  return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })
}

/** Notifications other than failures are held: quiet hours, or paused from the tray. */
export function notificationsHeld(prefs: Prefs, now = new Date()): boolean {
  if (prefs.pausedUntil > now.getTime()) return true
  return prefs.quietHours && inQuietHours(now, prefs.quietFrom, prefs.quietTo)
}
