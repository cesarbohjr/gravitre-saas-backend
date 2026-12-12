import { afterEach, describe, expect, it, vi } from "vitest"
import { renderToStaticMarkup } from "react-dom/server"
import { GoogleTagManager } from "@/components/marketing/google-tag-manager"
import { marketingAnalyticsEnabled } from "@/lib/marketing-gtm"

const FLAGS = ["NEXT_PUBLIC_PLAYWRIGHT_E2E", "PLAYWRIGHT_E2E", "BILLING_ACCEPTANCE_ISOLATED"] as const

describe("Marketing analytics: ordinary configuration vs the disposable/E2E configuration", () => {
  afterEach(() => vi.unstubAllEnvs())
  const ordinary = () => { for (const f of FLAGS) vi.stubEnv(f, "") }

  it("loads GTM under the ordinary configuration, production included", () => {
    ordinary()
    vi.stubEnv("NODE_ENV", "production")
    const html = renderToStaticMarkup(<GoogleTagManager />)
    expect(html).toContain("googletagmanager.com/gtm.js")
    expect(html).toContain("GTM-P9TXQF82")
    expect(html).toContain("gtag('consent', 'default'")
    expect(html).toContain("googletagmanager.com/ns.html")
  })

  it.each(FLAGS)("renders nothing with %s=1: no consent bootstrap, no gtm.js, no noscript frame", (flag) => {
    ordinary()
    vi.stubEnv(flag, "1")
    expect(renderToStaticMarkup(<GoogleTagManager />)).toBe("")
  })

  it("only the explicit value 1 turns analytics off", () => {
    expect(marketingAnalyticsEnabled({})).toBe(true)
    expect(marketingAnalyticsEnabled({ PLAYWRIGHT_E2E: "0", BILLING_ACCEPTANCE_ISOLATED: "false", NEXT_PUBLIC_PLAYWRIGHT_E2E: "" })).toBe(true)
    expect(marketingAnalyticsEnabled({ BILLING_ACCEPTANCE_ISOLATED: "1" })).toBe(false)
  })
})
