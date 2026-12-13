import { NextResponse, type NextRequest } from "next/server"

import { clickupRootOAuthRedirect } from "@/lib/clickup-oauth-callback"
import { usesMarketingProviderTree } from "@/lib/is-marketing-route"
import { APP_ROUTES } from "@/lib/app-routes"
import { classifyTopLevelRoute } from "@/lib/route-root-access"
import { redirectToLogin, updateSession } from "@/lib/supabase/middleware"

function withRouteKind(
  response: NextResponse,
  request: NextRequest,
  pathname: string,
): NextResponse {
  // Shared with MarketingProviders' mismatch guard — see
  // usesMarketingProviderTree for why the two must not drift.
  const isMarketing = usesMarketingProviderTree(pathname)

  const requestHeaders = new Headers(request.headers)
  requestHeaders.set("x-pathname", pathname)
  if (isMarketing) {
    requestHeaders.set("x-gravitre-marketing", "1")
  }

  const enriched = NextResponse.next({
    request: { headers: requestHeaders },
  })

  response.cookies.getAll().forEach((cookie) => {
    enriched.cookies.set(cookie.name, cookie.value, cookie)
  })

  enriched.headers.set("x-pathname", pathname)
  if (isMarketing) {
    enriched.headers.set("x-gravitre-marketing", "1")
  }

  return enriched
}

export async function proxy(request: NextRequest) {
  const pathname = request.nextUrl.pathname

  const clickupRedirect = clickupRootOAuthRedirect(request)
  if (clickupRedirect) {
    return clickupRedirect
  }

  if (pathname === "/assistant" || pathname.startsWith("/assistant/")) {
    const url = request.nextUrl.clone()
    url.pathname = APP_ROUTES.gravitreAi
    if (!url.searchParams.get("mode")) {
      url.searchParams.set("mode", "chat")
    }
    return NextResponse.redirect(url)
  }

  // API route handlers and the /auth/v1 proxy authenticate each request
  // themselves (bearer token / Supabase), and the user lookup below was only
  // used to gate pages. Skipping it here removes a Supabase Auth round trip
  // from every API call (~20 per page load; production middleware p75 ~150ms).
  if (pathname.startsWith("/api/") || pathname.startsWith("/auth/v1/")) {
    return withRouteKind(NextResponse.next({ request }), request, pathname)
  }

  const { response: supabaseResponse, user } = await updateSession(request)

  const publicPaths = [
    "/",
    "/login",
    "/get-started",
    "/auth",
    // Public marketing pages — must stay in sync with app/(marketing) so they
    // remain reachable by anonymous visitors and search crawlers.
    "/pricing",
    "/features",
    "/about",
    "/docs",
    "/blog",
    "/contact",
    "/careers",
    "/changelog",
    "/guides",
    "/roadmap",
    "/support",
    // Desktop companion marketing + release manifest (anonymous downloads)
    "/download",
    "/desktop",
    // Phone app sign-in bridge: shows the phone's code and its own "Sign in" link, which keeps
    // the code (a login redirect would drop it). It reads no workspace data.
    "/mobile/connect",
    // Unlisted seed pitch deck — link-shared, not in nav, reachable anonymously
    "/deck",
    "/api",
    "/forgot-password",
    "/privacy",
    // Account deletion requests (store prep O2): public so stores and people without the app reach it
    "/delete-account",
    "/terms",
    "/security",
    "/api/auth",
    "/_next",
    "/favicon",
    "/robots.txt",
    "/sitemap",
    // First-party Google Tag Gateway (must be anonymous; browsers load /gtg without a session)
    "/gtg",
    // Playwright ExecutionResult harness (page itself 404s unless PLAYWRIGHT_E2E=1)
    "/e2e",
    // Internal design exploration (noindex). Must be reachable without a session
    // so Cesar can review UX Reset 2.0 concepts without a product login.
    "/dev",
  ]

  const isPublicPath = publicPaths.some(
    (p) =>
      pathname === p ||
      pathname.startsWith(`${p}/`) ||
      (p !== "/" && pathname.startsWith(p))
  )

  const routeKind = classifyTopLevelRoute(pathname)
  if (isPublicPath || routeKind === "marketing") {
    return withRouteKind(supabaseResponse, request, pathname)
  }

  // Unknown URLs must reach the Next.js router and receive its real HTTP 404.
  // Only registered private route roots should trigger a login redirect.
  if (routeKind === "unknown") {
    return withRouteKind(supabaseResponse, request, pathname)
  }

  if (!user) {
    const oauthReturn = request.nextUrl.searchParams.get("oauth")
    // Connector Google OAuth shares the login GCP client. Returning from consent
    // can briefly fail getUser(); wiping cookies turns that into a logout loop.
    if (
      pathname.startsWith("/connectors") &&
      (oauthReturn === "success" || oauthReturn === "error")
    ) {
      return withRouteKind(supabaseResponse, request, pathname)
    }
    const hadSupabaseSession = request.cookies
      .getAll()
      .some((c) => c.name.startsWith("sb-") || c.name.includes("supabase-auth-token"))
    return redirectToLogin(request, { staleSession: hadSupabaseSession })
  }

  return withRouteKind(supabaseResponse, request, pathname)
}

export const config = {
  matcher: [
    // NOTE: `avif` was missing here — any .avif asset (e.g. the homepage/about
    // dashboard screenshot) was falling through to auth-gating and 307'ing
    // anonymous visitors to /login instead of serving the static image.
    "/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|avif|ico|css|js)$).*)",
  ],
}
