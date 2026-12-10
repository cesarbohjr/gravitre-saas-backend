/**
 * App zoom (Ctrl/Cmd + and −, Ctrl/Cmd 0 to reset; founder decision 2026-12-10). The desktop app's
 * styles are in px, so zoom scales the whole window's content, like a browser's page zoom.
 * In the desktop app it is the webview's own zoom (Tauri `setZoom`), which also shrinks the CSS
 * viewport, so the layout reflows as it would in a smaller window. In a plain browser (the dev
 * harness) the root element's CSS `zoom` stands in for it.
 */
export const ZOOM_STEPS = [0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2] as const
export const ZOOM_MIN = ZOOM_STEPS[0]
export const ZOOM_MAX = ZOOM_STEPS[ZOOM_STEPS.length - 1]

/** A stored value back to a known step (nearest one); anything unreadable is 100%. */
export function normalizeZoom(value: unknown): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return 1
  return ZOOM_STEPS.reduce((best, s) => (Math.abs(s - value) < Math.abs(best - value) ? s : best), 1 as number)
}

export function zoomIn(z: number): number {
  const cur = normalizeZoom(z)
  return ZOOM_STEPS.find((s) => s > cur) ?? ZOOM_MAX
}

export function zoomOut(z: number): number {
  const cur = normalizeZoom(z)
  return [...ZOOM_STEPS].reverse().find((s) => s < cur) ?? ZOOM_MIN
}

export function zoomLabel(z: number): string {
  return `${Math.round(normalizeZoom(z) * 100)}%`
}

export type ZoomKey = "in" | "out" | "reset"

/**
 * Ctrl (Windows, Linux) or Cmd (macOS) with +, = (the + key without Shift), −, _ or 0, on the main
 * keyboard or the number pad. Other modifiers (Alt) are left alone.
 */
export function zoomKeyOf(e: Pick<KeyboardEvent, "key" | "code" | "metaKey" | "ctrlKey" | "altKey">): ZoomKey | null {
  if (!(e.metaKey || e.ctrlKey) || e.altKey) return null
  if (e.key === "+" || e.key === "=" || e.code === "NumpadAdd") return "in"
  if (e.key === "-" || e.key === "_" || e.code === "NumpadSubtract") return "out"
  if (e.key === "0" || e.code === "Numpad0") return "reset"
  return null
}

export function nextZoom(z: number, key: ZoomKey): number {
  return key === "in" ? zoomIn(z) : key === "out" ? zoomOut(z) : 1
}

const inTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window

/** Applies the zoom to this window. Never throws: a failed zoom leaves the window as it was. */
export async function applyZoom(z: number): Promise<void> {
  const factor = normalizeZoom(z)
  if (inTauri()) {
    try {
      const { getCurrentWebview } = await import("@tauri-apps/api/webview")
      await getCurrentWebview().setZoom(factor)
    } catch {
      /* zoom unavailable: the window keeps its size */
    }
    return
  }
  document.documentElement.style.setProperty("zoom", factor === 1 ? "" : String(factor))
}
