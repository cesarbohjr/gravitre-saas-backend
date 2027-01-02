/*
 * Light or dark (founder, 2026-12-10: "Setting should get light/dark picker"). System follows the
 * phone; Light and Dark override it. The choice is kept on this phone only. The stylesheet's dark
 * and light media blocks are rewritten at build time (theme-css.ts) to honour data-theme on <html>,
 * and public/theme-boot.js applies the saved choice before the first paint.
 */
export type ThemeChoice = "system" | "light" | "dark"

export const THEME_KEY = "gravitre.theme"
export const THEMES: { id: ThemeChoice; label: string }[] = [
  { id: "system", label: "System" },
  { id: "light", label: "Light" },
  { id: "dark", label: "Dark" },
]

function storage(): Storage | null {
  try { return typeof localStorage === "undefined" ? null : localStorage } catch { return null }
}

export function readTheme(store: Pick<Storage, "getItem"> | null = storage()): ThemeChoice {
  const v = store?.getItem(THEME_KEY)
  return v === "light" || v === "dark" ? v : "system"
}

/** Sets the theme on the page now. System removes the override. */
export function applyTheme(choice: ThemeChoice, root: HTMLElement | null = typeof document === "undefined" ? null : document.documentElement): void {
  if (!root) return
  if (choice === "system") delete root.dataset.theme
  else root.dataset.theme = choice
}

/** Whether the page is dark now: the choice, or the phone's own setting. */
export function darkNow(): boolean {
  const chosen = readTheme()
  return chosen === "system" ? typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches : chosen === "dark"
}

export function onDark(changed: () => void): () => void {
  if (typeof matchMedia !== "function") return () => {}
  const scheme = matchMedia("(prefers-color-scheme: dark)")
  scheme.addEventListener?.("change", changed)
  return () => scheme.removeEventListener?.("change", changed)
}

export function saveTheme(choice: ThemeChoice, store: Pick<Storage, "setItem" | "removeItem"> | null = storage()): void {
  if (choice === "system") store?.removeItem(THEME_KEY)
  else store?.setItem(THEME_KEY, choice)
  applyTheme(choice)
}
