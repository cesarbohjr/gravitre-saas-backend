/**
 * Which phone this is, so the app can use that platform's own components (the founder's native
 * design, 2026-12-10): iOS follows Apple's Liquid Glass components, Android follows Material 3.
 * Both use the same Gravitre brand. Anything that isn't Android is drawn as iOS.
 */
export type Platform = "ios" | "android"

export function detectPlatform(ua: string = typeof navigator === "undefined" ? "" : navigator.userAgent): Platform {
  return /android/i.test(ua) ? "android" : "ios"
}

/** Sets the platform on the document once, before the first render. */
export function applyPlatform(platform: Platform = detectPlatform()): Platform {
  if (typeof document !== "undefined") document.documentElement.dataset.platform = platform
  return platform
}

export function currentPlatform(): Platform {
  if (typeof document === "undefined") return "ios"
  return document.documentElement.dataset.platform === "android" ? "android" : "ios"
}
