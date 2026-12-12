/** Marketing Google Tag Manager + first-party Tag Gateway config. */

export const MARKETING_GTM_ID = "GTM-P9TXQF82"

/** Standard Google-hosted GTM loader (used by the marketing snippet). */
export const MARKETING_GTM_SCRIPT_SRC = `https://www.googletagmanager.com/gtm.js?id=${MARKETING_GTM_ID}`
export const MARKETING_GTM_NOSCRIPT_SRC = `https://www.googletagmanager.com/ns.html?id=${MARKETING_GTM_ID}`

/** Reserved first-party serving path (must not collide with app routes like /metrics). */
export const MARKETING_GTG_PATH = "/gtg"

/** Google FPS origin host for this GTM container (lowercase id). */
export const MARKETING_GTG_FPS_HOST = `${MARKETING_GTM_ID.toLowerCase()}.fps.goog`

type AnalyticsEnv = Partial<Record<"NEXT_PUBLIC_PLAYWRIGHT_E2E" | "PLAYWRIGHT_E2E" | "BILLING_ACCEPTANCE_ISOLATED", string | undefined>>

/**
 * Marketing analytics (GTM) loads under the ordinary configuration, production included. It stays out
 * of the explicit disposable/E2E configuration only, the same flags that already turn on the E2E
 * helpers (`PLAYWRIGHT_E2E`) and the isolated acceptance auth proxy (`BILLING_ACCEPTANCE_ISOLATED`),
 * so a deny-network browser test never sends a third-party request.
 */
export function marketingAnalyticsEnabled(env?: AnalyticsEnv): boolean {
  // Direct process.env reads, so Next inlines the NEXT_PUBLIC_ flag wherever this runs.
  const e: AnalyticsEnv = env ?? {
    NEXT_PUBLIC_PLAYWRIGHT_E2E: process.env.NEXT_PUBLIC_PLAYWRIGHT_E2E,
    PLAYWRIGHT_E2E: process.env.PLAYWRIGHT_E2E,
    BILLING_ACCEPTANCE_ISOLATED: process.env.BILLING_ACCEPTANCE_ISOLATED,
  }
  return !(e.NEXT_PUBLIC_PLAYWRIGHT_E2E === "1" || e.PLAYWRIGHT_E2E === "1" || e.BILLING_ACCEPTANCE_ISOLATED === "1")
}
