/** @type {import('next').NextConfig} */

import bundleAnalyzer from "@next/bundle-analyzer"

const withBundleAnalyzer = bundleAnalyzer({
  enabled: process.env.ANALYZE === "true",
})

const securityHeaders = [
  { key: "X-DNS-Prefetch-Control", value: "on" },
  {
    key: "Strict-Transport-Security",
    value: "max-age=63072000; includeSubDomains; preload",
  },
  { key: "X-Frame-Options", value: "SAMEORIGIN" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(self), geolocation=()",
  },
  {
    key: "Content-Security-Policy",
    value: [
      "default-src 'self'",
      // Stripe.js + marketing GTM/GA + Plaid Link must be allowed to load/execute.
      "script-src 'self' 'unsafe-eval' 'unsafe-inline' https://js.stripe.com https://*.js.stripe.com https://cdn.plaid.com https://www.googletagmanager.com https://www.google-analytics.com https://*.googletagmanager.com https://*.google-analytics.com",
      "style-src 'self' 'unsafe-inline'",
      "img-src 'self' data: https:",
      "font-src 'self' data:",
      // connect-src already allows https:; sandbox/production Plaid APIs covered.
      "connect-src 'self' https: wss:",
      // Stripe Payment Element + Plaid Link frames + GTM noscript iframe + Nango hosted Connect UI
      // (Freshservice API key entry: the key is typed there, never in a Gravitre form).
      "frame-src 'self' https://js.stripe.com https://*.js.stripe.com https://hooks.stripe.com https://m.stripe.network https://cdn.plaid.com https://*.plaid.com https://www.googletagmanager.com https://connect.nango.dev",
      "frame-ancestors 'none'",
    ].join("; "),
  },
]

const nextConfig = {
  // Compile-time gate: normal production functions do not need desktop or
  // extension preview files. Explicit E2E builds keep the existing preview.
  env: {
    GRAVITRE_STATIC_PREVIEW_ENABLED:
      process.env.NODE_ENV !== "production" ||
      process.env.NEXT_PUBLIC_PLAYWRIGHT_E2E === "1" ||
      process.env.PLAYWRIGHT_E2E === "1" ? "1" : "0",
  },
  // Type errors now fail the build (tsc is clean). Keep it that way via CI + typecheck.
  // The dev-tools "N" badge sits over the sidebar and AI dock in dev captures; it never ships.
  devIndicators: false,
  // Barrel-heavy packages imported across the shell; neither is on Next's
  // default optimizePackageImports list, so whole-package imports could pull
  // unused icons/modules into shared chunks.
  experimental: {
    optimizePackageImports: ["@phosphor-icons/react", "framer-motion"],
  },
  images: {
    unoptimized: true,
  },
  async headers() {
    return [{ source: "/(.*)", headers: securityHeaders }]
  },
  // Proxy unmatched /api/* to FastAPI. Use `fallback` so App Router route handlers
  // (e.g. /api/agents, /api/agents/[id]) run first with Supabase BFF logic.
  async rewrites() {
    const raw = (process.env.FASTAPI_BASE_URL || "")
      .trim()
      .replace(/[\r\n]+/g, "")
      .replace(/\/+$/, "")
    const backendUrl =
      raw && !raw.includes("api.gravitre.app")
        ? raw
        : "https://gravitre-saas-backend-production.up.railway.app"
    // The same rule as refuseOwnAddress in lib/public-urls.ts (DEC-017).
    if (process.env.VERCEL_ENV && /^(https?:)?\/*(localhost|127\.[\d.]+|0\.0\.0\.0|\[::1?\])(?=[:/]|$)/i.test(backendUrl)) {
      throw new Error("FASTAPI_BASE_URL points at this machine on a hosted site. Set it to the API's address, or remove it.")
    }
    const resolvedBackendUrl = backendUrl || "http://localhost:8000"

    const supabaseProject =
      (process.env.SUPABASE_PROJECT_URL || process.env.SUPABASE_URL || process.env.NEXT_PUBLIC_SUPABASE_URL || "")
        .trim()
        .replace(/[\r\n]+/g, "")
        .replace(/\/+$/, "")

    const beforeFiles = []
    // Exercise same-origin Auth under the unchanged CSP in disposable dev acceptance.
    const localAcceptanceAuthProxy =
      process.env.NODE_ENV === "development" &&
      process.env.BILLING_ACCEPTANCE_ISOLATED === "1" &&
      /^http:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?$/.test(supabaseProject)
    if (supabaseProject.includes(".supabase.co") || localAcceptanceAuthProxy) {
      // Same-origin auth proxy: browser uses gravitre.app/auth/v1/* instead of *.supabase.co
      beforeFiles.push({
        source: "/auth/v1/:path*",
        destination: `${supabaseProject}/auth/v1/:path*`,
      })
    }

    return {
      beforeFiles,
      fallback: [
        {
          source: "/api/:path*",
          destination: `${resolvedBackendUrl}/api/:path*`,
        },
      ],
    }
  },
  async redirects() {
    return [
      {
        source: "/:path*",
        has: [{ type: "host", value: "www.gravitre.app" }],
        destination: "https://gravitre.app/:path*",
        permanent: true,
      },
      { source: "/docs/quickstart", destination: "/docs/getting-started/quickstart", permanent: true },
      { source: "/docs/ai-operator", destination: "/docs/guides/how-to/ai-operator", permanent: true },
      { source: "/docs/workflows", destination: "/docs/guides/how-to/workflows", permanent: true },
      { source: "/docs/connectors", destination: "/docs/guides/how-to/connectors", permanent: true },
      { source: "/docs/introduction", destination: "/docs/concepts/introduction", permanent: true },
      { source: "/docs/architecture", destination: "/docs/concepts/platform-overview", permanent: true },
      { source: "/docs/authentication", destination: "/docs/concepts/authentication", permanent: true },
      { source: "/docs/workspaces", destination: "/docs/concepts/environments", permanent: true },
      { source: "/docs/security", destination: "/docs/concepts/security", permanent: true },
      { source: "/docs/api/reference", destination: "/docs/api/swagger", permanent: true },
      // Legacy marketing hub slugs (bookmarks + external links) → canonical docs
      { source: "/support/getting-started", destination: "/docs/getting-started/quickstart", permanent: true },
      { source: "/guides/create-your-first-ai-agent", destination: "/docs/guides/how-to/agents", permanent: true },
      {
        source: "/docs/guides/how-to-create-your-first-agent",
        destination: "/docs/guides/how-to/agents",
        permanent: true,
      },
      { source: "/docs/sdk/node", destination: "/docs/api/quickstart", permanent: true },
      { source: "/docs/sdk/python", destination: "/docs/api/quickstart", permanent: true },
      { source: "/docs/sdk/go", destination: "/docs/api/quickstart", permanent: true },
      { source: "/docs/sdk/:lang", destination: "/docs/api/quickstart", permanent: true },
      { source: "/chat", destination: "/search", permanent: true },
      { source: "/operator", destination: "/ai", permanent: true },
      { source: "/command-center", destination: "/ai", permanent: true },
      { source: "/assistant", destination: "/ai", permanent: true },
      { source: "/agents/swarm", destination: "/multi-agent-run", permanent: true },
      { source: "/tasks", destination: "/activity", permanent: true },
      { source: "/systems", destination: "/connectors", permanent: true },
      { source: "/intelligence/models", destination: "/models/built-in", permanent: true },
      { source: "/intelligence/models/:name", destination: "/models/built-in/:name", permanent: true },
      // Frontend IA consolidation — retired top-level destinations
      { source: "/outcomes", destination: "/activity", permanent: true },
      { source: "/settings/billing-usage", destination: "/settings/billing", permanent: true },
      { source: "/runs", destination: "/activity", permanent: false },
      { source: "/workflows/failure-predictions", destination: "/activity?tab=failures", permanent: false },
      { source: "/intelligence/agents", destination: "/agents", permanent: true },
      { source: "/intelligence/agents/:id", destination: "/agents/:id", permanent: true },
      { source: "/marketplace/analytics/roi", destination: "/intelligence/reports", permanent: true },
      // GIBE + Governance now live on the Technology tab.
      { source: "/technology", destination: "/features/technology", permanent: true },
      { source: "/features/intelligence", destination: "/features/technology", permanent: true },
      { source: "/features/governance", destination: "/features/technology", permanent: true },
      { source: "/features/gibe", destination: "/features/technology", permanent: true },
      // Retired split sub-pages now fold back into the single Features page.
      { source: "/features/agents", destination: "/features", permanent: true },
      { source: "/features/workflows", destination: "/features", permanent: true },
      { source: "/features/meson", destination: "/features", permanent: true },
      { source: "/features/gravitre-ai", destination: "/features", permanent: true },
      { source: "/features/how-it-works", destination: "/features", permanent: true },
      { source: "/features/integrations", destination: "/features", permanent: true },
      { source: "/features/insights", destination: "/features", permanent: true },
    ]
  },
}

export default withBundleAnalyzer(nextConfig)
