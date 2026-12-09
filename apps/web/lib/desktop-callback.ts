/**
 * The scheme /desktop/connect hands the desktop sign-in back on. It is set per deployment, never
 * per link, so a crafted URL can't send a session to another app: a QA deployment sets
 * NEXT_PUBLIC_DESKTOP_CALLBACK_SCHEME=gravitre-qa, and anything else is the production app's.
 */
export function desktopCallbackScheme(configured: string | undefined): "gravitre" | "gravitre-qa" {
  return configured?.trim() === "gravitre-qa" ? "gravitre-qa" : "gravitre"
}

/**
 * The scheme /mobile/connect hands the phone sign-in back on, by the same rule: a QA deployment sets
 * NEXT_PUBLIC_MOBILE_CALLBACK_SCHEME=gravitre-qa (the Gravitre QA phone app); anything else is production.
 */
export function mobileCallbackScheme(configured: string | undefined): "gravitre" | "gravitre-qa" {
  return desktopCallbackScheme(configured)
}
