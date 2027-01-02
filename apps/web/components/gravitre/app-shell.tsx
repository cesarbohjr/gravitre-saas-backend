"use client"

import { useState, useEffect, useRef } from "react"
import { AgentsSurfaceProvider } from "@/components/agents/overlays/agents-surface"
import useSWR, { mutate } from "swr"
import { mspProgramApi } from "@/lib/msp-program"
import Link from "next/link"
import { Sidebar } from "./sidebar"
import { TopBar } from "./top-bar"
import { MobileBottomNav } from "./mobile-bottom-nav"
import { CommandPalette } from "./command-palette"
import { GoalWorkflowWizard } from "./goal-workflow-wizard"
import { usePathname, useRouter } from "next/navigation"
import { useAuth } from "@/lib/auth-context"
import { clearAuthTransition } from "@/lib/auth-transition"
import { fetcher as apiFetcher } from "@/lib/fetcher"
import { useGlobalWorkShortcuts } from "@/hooks/use-global-work-shortcuts"
import { TOGGLE_NAV_EVENT } from "@/lib/work-page-shortcuts"
import { onboardingApi } from "@/lib/api"
import { APP_ROUTES } from "@/lib/app-routes"
import { CenteredLoader, LoadingIndicator } from "@/components/gravitre/gravitre-loader"
import { NucleoClose } from "@/components/icons/nucleo/semantic"
import { cn } from "@/lib/utils"
import { clearCachedBillingStatus, readCachedBillingStatus, writeCachedBillingStatus } from "@/lib/billing-status-cache"
import { familyHidesTopBar, isAiHelpRoute, resolvePageFamily } from "@/lib/page-family"
import {
  AppShellHostProvider,
  useAppShellHost,
  useAppShellOptions,
  useInsideAppShell,
} from "@/components/gravitre/app-shell-context"
import type { OnboardingProgress } from "@/types/api"
import { TrialExpiredBanner } from "@/components/billing/trial-expired-banner"
import { UpgradeModal } from "@/components/billing/upgrade-modal"
import { MesonToolbarPopup, MesonToolbarProvider } from "@/components/gravitre/meson-toolbar-popup"
import {
  PLAN_REQUIRED_EVENT,
  readStoredPlanRequired,
  clearStoredPlanRequired,
  emitPlanRequired,
  type PlanRequiredDetail,
} from "@/lib/billing-plan-required"
import {
  isBillingStatusDegraded,
  isBillingCheckoutRoute,
  isTrialExpiredState,
  resolveCanAccessApp,
  trialExpiredBannerMessage,
  type BillingStatusSnapshot,
} from "@/lib/billing-trial-state"

interface AppShellProps {
  children: React.ReactNode
  title?: string
  /** Vendor key shown beside connector detail breadcrumbs. */
  breadcrumbVendor?: string
  /**
   * Opt into the immersive, non-scrolling main region so the page owns its own
   * internal scroll containers (two-pane inspectors, split views).
   *
   * A prop rather than another `pathname === "/x"` check: the shell shouldn't
   * accumulate per-page knowledge, and this way the behaviour is reusable.
   * Defaults to false, so every existing page keeps document scrolling.
   */
  fillViewport?: boolean
}

interface BillingStatus extends BillingStatusSnapshot {
  currentPeriodEnd?: string | null
  cancelAtPeriodEnd?: boolean
}

interface MeData {
  org_id?: string
  onboarding?: {
    seeded?: boolean
    completed_at?: string | null
    checklist_dismissed?: boolean
  }
  billing?: {
    status?: string
    plan_code?: string
    can_access_app?: boolean | null
    trial_ends_at?: string | null
  }
}

// Calculate days left in trial
function daysLeft(isoDate: string): number {
  const now = new Date()
  const end = new Date(isoDate)
  const diff = end.getTime() - now.getTime()
  return Math.max(0, Math.ceil(diff / (1000 * 60 * 60 * 24)))
}

const NAV_EXPANDED_STORAGE_KEY = "gravitre-nav-expanded"

function readNavExpandedPreference(): boolean {
  if (typeof window === "undefined") return false
  // Unset: icon rail at every width so the work owns the viewport; labelled
  // navigation is an explicit pin. An explicit pin/unpin always wins.
  return localStorage.getItem(NAV_EXPANDED_STORAGE_KEY) === "true"
}

/**
 * Per-page shell declaration.
 *
 * Under `app/(app)/layout.tsx` the chrome is already mounted once by
 * `PersistentAppShell`; here we only register this page's options (title,
 * breadcrumb vendor, full-viewport mode) and render the page body, so the
 * sidebar, top bar and their fetches survive navigation and no page can render
 * a second shell. Outside a persistent host (e.g. the /e2e screenshot harness,
 * which renders real pages under its own layout) it falls back to rendering the
 * full chrome itself, exactly as before.
 */
export function AppShell({ children, title, breadcrumbVendor, fillViewport = false }: AppShellProps) {
  const insideHost = useInsideAppShell()
  useAppShellOptions({ title, breadcrumbVendor, fillViewport })
  if (insideHost) return <>{children}</>
  return (
    <AppShellFrame title={title} fillViewport={fillViewport}>
      {children}
    </AppShellFrame>
  )
}

/**
 * The signed-in chrome, mounted once for every route in the `(app)` group.
 * Pages set its options through `<AppShell …>` / `useAppShellOptions`.
 */
export function PersistentAppShell({ children }: { children: React.ReactNode }) {
  const { host, options } = useAppShellHost()
  return (
    <AppShellHostProvider host={host}>
      <AgentsSurfaceProvider>
        <AppShellFrame title={options.title} fillViewport={options.fillViewport ?? false} persistent>
          {children}
        </AppShellFrame>
      </AgentsSurfaceProvider>
    </AppShellHostProvider>
  )
}

interface AppShellFrameProps {
  children: React.ReactNode
  title?: string
  fillViewport: boolean
  /** Mounted by the route-group layout and kept across navigations. */
  persistent?: boolean
}

function AppShellFrame({ children, title, fillViewport, persistent = false }: AppShellFrameProps) {
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const mainRef = useRef<HTMLElement>(null)
  const [navExpanded, setNavExpanded] = useState(false)
  const [goalWizardOpen, setGoalWizardOpen] = useState(false)
  const [trialBannerDismissed, setTrialBannerDismissed] = useState(
    () =>
      typeof window !== "undefined" &&
      sessionStorage.getItem("gravitre-trial-banner-dismissed") === "true",
  )
  const [welcomeDismissed, setWelcomeDismissed] = useState(
    () =>
      typeof window !== "undefined" &&
      localStorage.getItem("gravitre-welcome-dismissed") === "true",
  )
  // A ref: this effect can run again before a state change lands, and would ask twice.
  const bootstrapAttempted = useRef(false)
  const [upgradeModalOpen, setUpgradeModalOpen] = useState(false)
  const [planRequired, setPlanRequired] = useState<PlanRequiredDetail | null>(null)
  const router = useRouter()
  const pathname = usePathname()
  const isImmersiveChat =
    pathname === "/ai" ||
    (pathname.startsWith("/ai/") && !isAiHelpRoute(pathname)) ||
    (pathname.startsWith("/agents/") && pathname.endsWith("/chat"))
  // The Connectors hub used to be listed here as a full-height hub with its own
  // scroll region. The redesigned hub is a normal document page, so locking it
  // left everything below the first screen unreachable.
  const locksDocumentScroll = isImmersiveChat
  useEffect(() => {
    if (!locksDocumentScroll) return
    document.documentElement.classList.add("chat-immersive")
    return () => document.documentElement.classList.remove("chat-immersive")
  }, [locksDocumentScroll])
  const isAssignmentDetail =
    pathname.startsWith("/assignments/") &&
    pathname !== "/assignments" &&
    !pathname.startsWith("/assignments/new")
  const useCompactTopBar = isImmersiveChat || isAssignmentDetail
  const pageFamily = resolvePageFamily(pathname)
  const hideTopBar = familyHidesTopBar(pathname)
  const { user, loading } = useAuth()

  useGlobalWorkShortcuts()

  // The persistent shell outlives pages: close the mobile drawer and reset the
  // scroll container on a route change, as a fresh per-page shell used to.
  useEffect(() => {
    if (!persistent) return
    setSidebarOpen(false)
    mainRef.current?.scrollTo?.({ top: 0 })
  }, [pathname, persistent])

  useEffect(() => {
    setNavExpanded(readNavExpandedPreference())
  }, [])

  useEffect(() => {
    const onToggleNav = () => {
      if (typeof window !== "undefined" && window.matchMedia("(max-width: 767px)").matches) {
        setSidebarOpen((open) => !open)
        return
      }
      setNavExpanded((prev) => {
        const next = !prev
        localStorage.setItem(NAV_EXPANDED_STORAGE_KEY, String(next))
        return next
      })
    }
    window.addEventListener(TOGGLE_NAV_EVENT, onToggleNav)
    return () => window.removeEventListener(TOGGLE_NAV_EVENT, onToggleNav)
  }, [])

  const handleMenuClick = () => {
    if (typeof window !== "undefined" && window.matchMedia("(min-width: 768px)").matches) {
      setNavExpanded((prev) => {
        const next = !prev
        localStorage.setItem(NAV_EXPANDED_STORAGE_KEY, String(next))
        return next
      })
      return
    }
    setSidebarOpen(true)
  }

  // Last-known billing status for this user (read after mount to keep hydration
  // identical). Lets the shell render immediately on repeat visits while the
  // fresh status loads; first-ever visits still wait for the network.
  const [cachedBillingStatus, setCachedBillingStatus] = useState<BillingStatus | undefined>(undefined)
  useEffect(() => {
    setCachedBillingStatus(readCachedBillingStatus<BillingStatus>(user?.id))
  }, [user?.id])

  // Fetch billing status — refresh on focus so web/mobile stay aligned after expiry.
  const {
    data: freshBillingStatus,
    isLoading: billingLoading,
    error: billingError,
  } = useSWR<BillingStatus>(
    user ? "/api/billing/status" : null,
    apiFetcher,
    {
      revalidateOnFocus: true,
      revalidateOnReconnect: true,
      dedupingInterval: 30_000,
    }
  )
  const billingStatusData = freshBillingStatus ?? cachedBillingStatus

  useEffect(() => {
    if (!freshBillingStatus || isBillingStatusDegraded(freshBillingStatus)) return
    // Only remember "can access" states: a cached block must never redirect a
    // user who has since resubscribed before the fresh status arrives.
    if (freshBillingStatus.canAccessApp === true) {
      writeCachedBillingStatus(user?.id, freshBillingStatus)
    } else {
      clearCachedBillingStatus(user?.id)
    }
  }, [freshBillingStatus, user?.id])

  // Fetch auth/me for onboarding status
  const { data: meData } = useSWR<MeData>(
    user ? "/api/auth/me" : null,
    apiFetcher,
    {
      revalidateOnFocus: false,
      revalidateOnReconnect: false,
      dedupingInterval: 60_000,
    }
  )

  // A workspace its partner pays for can't buy a plan, so don't send people to one.
  const { data: billedByData, isLoading: billedByLoading } = useSWR(
    user && billingStatusData?.billingStatus === "trialing" ? "msp:program:billed-by" : null,
    () => mspProgramApi.billedBy(),
    { revalidateOnFocus: false, shouldRetryOnError: false },
  )
  const { data: onboardingProgress } = useSWR<OnboardingProgress>(
    user ? "/api/onboarding" : null,
    apiFetcher,
    {
      revalidateOnFocus: false,
      revalidateOnReconnect: false,
      dedupingInterval: 60_000,
    },
  )

  const billingAccessDenied =
    billingStatusData !== undefined && billingStatusData.canAccessApp === false
  const billingStatus = String(billingStatusData?.billingStatus ?? "inactive").toLowerCase()
  const trialEndsAt = billingStatusData?.trialEndsAt
  const requiresUpgrade = billingStatusData?.requiresUpgrade ?? false
  const trialExpired = isTrialExpiredState(billingStatusData, planRequired)
  const billingHardBlock =
    billingAccessDenied && !trialExpired
  const canAccessApp = resolveCanAccessApp(
    billingStatusData,
    meData?.billing?.can_access_app,
    planRequired,
  )

  useEffect(() => {
    setPlanRequired(readStoredPlanRequired())
    const handler = (event: Event) => {
      const detail = (event as CustomEvent<PlanRequiredDetail>).detail
      setPlanRequired(detail)
      setUpgradeModalOpen(true)
    }
    window.addEventListener(PLAN_REQUIRED_EVENT, handler)
    return () => window.removeEventListener(PLAN_REQUIRED_EVENT, handler)
  }, [])

  useEffect(() => {
    if (isBillingStatusDegraded(billingStatusData) || trialExpired) return
    if (billingStatusData?.canAccessApp !== true) return
    clearStoredPlanRequired()
    setPlanRequired(null)
  }, [billingStatusData, trialExpired])

  useEffect(() => {
    if (isBillingStatusDegraded(billingStatusData)) return
    if (!isTrialExpiredState(billingStatusData, null)) return
    emitPlanRequired(
      {
        error: "plan_required",
        subscription_status: "trial_expired",
        message: "Your 7-day trial has ended. Upgrade to continue using Gravitre.",
        upgrade_url: "/settings/billing",
      },
      { dispatchEvent: false },
    )
    setPlanRequired(readStoredPlanRequired())
  }, [billingStatusData])

  // Auto-bootstrap for OAuth users who skip /get-started
  useEffect(() => {
    if (!user || !canAccessApp || !meData || bootstrapAttempted.current) return
    if (meData.onboarding?.seeded === true) return

    bootstrapAttempted.current = true

    void (async () => {
      try {
        await onboardingApi.bootstrap()
        // Revalidate auth/me so welcome banner can read seeded: true
        mutate("/api/auth/me")
      } catch (err) {
        console.warn("Demo bootstrap failed", err)
        // Non-blocking — user still sees app
      }
    })()
  }, [user, canAccessApp, meData])

  // Handle trial banner dismiss
  const handleDismissTrialBanner = () => {
    setTrialBannerDismissed(true)
    if (typeof window !== "undefined") {
      sessionStorage.setItem("gravitre-trial-banner-dismissed", "true")
    }
  }

  // Handle welcome banner dismiss
  const handleDismissWelcome = () => {
    setWelcomeDismissed(true)
    if (typeof window !== "undefined") {
      localStorage.setItem("gravitre-welcome-dismissed", "true")
    }
  }

  // Clear OAuth transition grace period once the shell has a signed-in user.
  useEffect(() => {
    if (!user && !loading) {
      clearAuthTransition()
      return
    }
    if (user) {
      clearAuthTransition()
    }
  }, [user, loading])

  // Send unauthenticated visitors to login once (avoid infinite spinner).
  useEffect(() => {
    if (loading || user) return
    router.replace("/login?intent=login")
  }, [loading, user, router])

  // Hard redirect only for non-trial blocks (e.g. canceled). Expired trials stay in
  // the product shell so the non-dismissible banner and 402 upgrade modal can surface.
  useEffect(() => {
    if (!billingHardBlock || billingError) return
    if (pathname.startsWith("/settings/billing") || pathname.startsWith("/pricing")) return
    router.replace("/settings/billing?reason=subscription_required")
  }, [billingHardBlock, billingError, pathname, router])

  // First-run welcome flow — redirect paid/trial users until welcome is completed or skipped
  useEffect(() => {
    if (!user || !onboardingProgress) return
    if (!canAccessApp) return
    const exemptPrefixes = [
      "/welcome",
      "/login",
      "/get-started",
      "/auth/",
      "/settings/billing",
      "/pricing",
      "/onboarding",
    ]
    if (exemptPrefixes.some((prefix) => pathname.startsWith(prefix))) return
    if (onboardingProgress.welcome_completed || onboardingProgress.skipped) return
    router.replace(APP_ROUTES.welcome)
  }, [user, onboardingProgress, pathname, router, canAccessApp])

  const showTrialExpiredBanner = trialExpired && !isBillingCheckoutRoute(pathname)

  // Show loading only on the first auth/billing bootstrap — not on background revalidation.
  const awaitingInitialBilling = Boolean(user) && billingLoading && billingStatusData === undefined

  // Screenshot/E2E surfaces supply auth + billing as fixtures rather than real
  // sessions. Without this the bootstrap gates below never clear and every
  // capture silently returns the "Loading workspace" loader instead of the
  // product. Match /e2e/shots layout (allowed in non-production without the
  // PLAYWRIGHT_E2E flag) so a plain `next dev` capture isn't stuck behind
  // billing SWR while HTML still SSR'd. Never active in production builds.
  const e2eBypassBootstrap =
    process.env.NODE_ENV !== "production" &&
    (process.env.NEXT_PUBLIC_PLAYWRIGHT_E2E === "1" ||
      process.env.PLAYWRIGHT_E2E === "1" ||
      pathname.startsWith("/e2e/"))

  if (!e2eBypassBootstrap) {
    if (loading || awaitingInitialBilling) {
      return <CenteredLoader size="lg" label="Loading workspace" fill="viewport" />
    }

    if (!user) {
      return <CenteredLoader size="lg" label="Loading workspace" fill="viewport" />
    }

    if (billingHardBlock && !billingError && !pathname.startsWith("/settings/billing") && !pathname.startsWith("/pricing")) {
      return <CenteredLoader size="lg" label="Loading workspace" fill="viewport" />
    }
  }

  // If billing API errored, log warning but allow through (fail open)
  if (billingError) {
    console.warn("Billing API error, allowing access:", billingError)
  }

  return (
    <MesonToolbarProvider>
    <div
      className="flex h-screen supports-[height:100dvh]:h-dvh overflow-hidden bg-[color:var(--g-frame)] text-foreground"
      data-page-family={pageFamily}
    >
        {/* First tab stop: lets a keyboard user pass the sidebar and top bar (WCAG 2.4.1). Hidden until focused. */}
        <a
          href="#main-content"
          onClick={(event) => {
            event.preventDefault()
            mainRef.current?.focus()
          }}
          className="sr-only focus-visible:not-sr-only focus-visible:fixed focus-visible:left-3 focus-visible:top-3 focus-visible:z-[1000] focus-visible:rounded-md focus-visible:bg-background focus-visible:px-3 focus-visible:py-2 focus-visible:text-sm focus-visible:font-medium focus-visible:text-foreground focus-visible:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          Skip to main content
        </a>
        <Sidebar
          isOpen={sidebarOpen}
          onClose={() => setSidebarOpen(false)}
          navExpanded={navExpanded && pageFamily !== "immersive"}
          onToggleExpanded={handleMenuClick}
        />
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          <div className={cn("shrink-0", hideTopBar && "md:hidden")}>
            <TopBar title={title} onMenuClick={handleMenuClick} compact={useCompactTopBar || hideTopBar} />
          </div>

          <div
            data-gravitre-workspace-panel=""
            className={cn(
              "relative flex min-h-0 flex-1 flex-col overflow-hidden bg-background",
            )}
          >
          {showTrialExpiredBanner && (
            <TrialExpiredBanner
              message={trialExpiredBannerMessage(planRequired)}
              upgradeUrl={planRequired?.upgrade_url ?? "/settings/billing"}
              onUpgradeClick={() => setUpgradeModalOpen(true)}
            />
          )}
          
          {/* Trial Banner (active trial only — not after expiry) */}
          {billingStatus === "trialing" && !billedByLoading && !billedByData?.billed_by && !trialExpired && !trialBannerDismissed && (() => {
            const days = trialEndsAt ? daysLeft(trialEndsAt) : null
            const urgent = days !== null && days <= 3
            const warning = days !== null && days <= 7
            const bannerClass = urgent
              ? "border-l-destructive"
              : warning
                ? "border-l-warning"
                : "border-l-[color:var(--g-brand)]"
            return (
            <div className={cn("flex min-h-9 items-center justify-between border-b border-l-2 border-[color:var(--g-border-subtle)] bg-background px-4 py-1.5 text-[13px] text-foreground", bannerClass)} data-testid="active-trial-banner">
              <span>
                You&apos;re on a free trial.
                {days !== null && ` ${days} day${days === 1 ? "" : "s"} left.`}
                {" "}
                {urgent ? (
                  <Link href="/pricing" className="underline font-semibold hover:opacity-80">
                    Upgrade now
                  </Link>
                ) : (
                  <Link href="/pricing" className="underline font-medium hover:opacity-80">
                    View plans
                  </Link>
                )}
              </span>
              <button 
                onClick={handleDismissTrialBanner} 
                aria-label="Dismiss trial banner"
                className="p-1 hover:bg-foreground/5 rounded transition-colors"
              >
                <NucleoClose size={16} />
              </button>
            </div>
            )
          })()}

          {/* Upgrade Nudge for past_due users */}
          {requiresUpgrade && canAccessApp && billingStatus === "past_due" && (
            <div className="border-b border-warning/30 bg-warning/10 px-4 py-2 text-sm text-foreground flex items-center justify-between">
              <span>
                Your payment needs attention.{" "}
                <Link href="/settings/billing" className="underline font-medium hover:opacity-80">
                  Update billing
                </Link>
                {" "}to avoid interruption.
              </span>
            </div>
          )}

          {/* Welcome Banner (after bootstrap) */}
          {meData?.onboarding?.seeded && !welcomeDismissed && (
            <div data-testid="welcome-banner" className="flex min-h-9 items-center justify-between gap-3 border-b border-success/30 bg-success/10 px-4 py-1.5 text-[13px] text-foreground">
              <span>
                <span className="font-medium">Welcome to Gravitre.</span>{" "}
                <span className="hidden sm:inline">Your starter agents are ready.{" "}</span>
                <Link href="/agents" className="font-medium underline hover:opacity-80">See your agents</Link>
              </span>
              <button
                type="button"
                onClick={handleDismissWelcome}
                aria-label="Dismiss welcome banner"
                className="shrink-0 rounded p-1 transition-colors hover:bg-success/20"
              >
                <NucleoClose size={16} />
              </button>
            </div>
          )}

          <main
            ref={mainRef}
            id="main-content"
            tabIndex={-1}
            className={cn(
              // Focused only by the skip link; the container itself shows no ring.
              "outline-none",
              // min-w-0 + overflow-x-hidden stop any wide inner child (tables,
              // flex rows, charts) from forcing the whole viewport wider than
              // the screen on mobile. Wide data views own their own x-scroll.
              "flex min-h-0 min-w-0 flex-1 flex-col",
              // Auto margins beat align-stretch in a flex column, so a page root like
              // `mx-auto max-w-7xl` would shrink to its content instead of filling up to its cap.
              "[&>*]:w-full",
              locksDocumentScroll || fillViewport
                ? cn(
                    "overflow-hidden",
                    // Only the mobile bottom nav is cleared. The Ask Gravitre launcher is a
                    // corner card that floats over the panes; reserving a band for it
                    // painted an empty bar across the bottom of every full-height page.
                    pathname.includes("/builder") ? "pb-0" : "pb-16 md:pb-0",
                  )
                : cn(
                    "overflow-y-auto overflow-x-hidden",
                    // Clears the mobile bottom nav.
                    pathname.includes("/builder") ? "pb-4" : "pb-16 md:pb-0",
                    // Room at the end of a scrolling page, so its last lines can scroll clear of
                    // the Ask Gravitre card. It scrolls with the page. Full-height pages own their
                    // scrolling, and workspace pages (.gv-page) already end with this room.
                    !pathname.includes("/builder") &&
                      // shrink-0: a page squeezed to one screen would leave the room lying over its own
                      // buttons and taking their clicks.
                      "[&>.gv-ws]:shrink-0 after:pointer-events-none after:block after:h-[72px] after:shrink-0 after:content-[''] md:after:h-[88px] [&:has(.gv-page)]:after:hidden [&:has(>.h-full)]:after:hidden [&:has(>.flex-1)]:after:hidden",
                    // Invisible: keyboard focus scrolls clear of the floating launcher
                    // (WCAG 2.4.11/2.4.12). Mirrors the launcher's own bottom offsets
                    // plus its 60px height and an 8px gap; no band is painted.
                    "scroll-pb-[calc(56px+env(safe-area-inset-bottom)+12px+68px)] md:scroll-pb-[88px]",
                    "max-md:[:root:has([data-gravitre-mobile-action-dock])_&]:scroll-pb-[calc(56px+env(safe-area-inset-bottom)+76px+68px)]",
                    "max-lg:[:root:has([data-testid=approval-mobile-actions])_&]:scroll-pb-[calc(56px+env(safe-area-inset-bottom)+142px+68px)]",
                  ),
            )}
          >
            {children}
          </main>
          </div>
          <MobileBottomNav />
        </div>
      
      {/* Command Palette - accessible via Cmd+K */}
      <CommandPalette onCreateFromGoal={() => setGoalWizardOpen(true)} />

      {/* Goal Workflow Wizard */}
      <GoalWorkflowWizard
        open={goalWizardOpen}
        onOpenChange={setGoalWizardOpen}
      />
      <UpgradeModal
        open={upgradeModalOpen && !isBillingCheckoutRoute(pathname)}
        onOpenChange={setUpgradeModalOpen}
        subscriptionStatus={planRequired?.subscription_status ?? billingStatusData?.billingState}
      />
      <MesonToolbarPopup />
    </div>
    </MesonToolbarProvider>
  )
}
