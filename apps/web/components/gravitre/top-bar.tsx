"use client"

import { useEffect, useMemo, useState } from "react"
import useSWR from "swr"
import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import { fetcher as apiFetcher } from "@/lib/fetcher"
import { organizationsApi } from "@/lib/api"
import type { Organization } from "@/types/api"
import { toast } from "@/components/agents/overlays/toast"
import { useTheme } from "next-themes"
import { Button } from "@/components/ui/button"
import { GlobalCommandBar } from "./global-command-bar"
import { NotificationCenter } from "./notification-center"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { MesonToolbarTrigger } from "@/components/gravitre/meson-toolbar-popup"
import { ShellOperatingPulse } from "@/components/gravitre/shell-operating-pulse"
import { cn } from "@/lib/utils"
import { TOUCH_ICON_BUTTON } from "@/lib/design-system"
import { Icon } from "@/lib/icons"
import { UserAccountAvatar } from "@/components/gravitre/user-account-avatar"
import { OrgMonogram } from "@/components/gravitre/organization-logo"
import { useMspOverview } from "@/lib/use-msp-overview"
import { linkedElsewhere } from "@/lib/workspace-link"
import { useViewMode } from "@/lib/view-mode-context"
import { useAuth } from "@/lib/auth-context"
import {
  getSelectedEnvironmentFromStorage,
  setSelectedEnvironmentInStorage,
  type AppEnvironment,
} from "@/lib/environment-context"
import {
  ensureSelectedOrg,
  getSelectedOrgFromStorage,
  WORKSPACE_RENAMED,
  invalidateOrgCache,
  setSelectedOrgInStorage,
} from "@/lib/org-context"
import { formatPlanPrice, getPlan } from "@/lib/plans"
import { pausedRuns } from "@/lib/paused-runs"

interface TopBarProps {
  title?: string
  onMenuClick?: () => void
  /** Slim bar for chat, assignments, and other work surfaces. */
  compact?: boolean
}

const TOPBAR_MINIMIZED_KEY = "gravitre-topbar-minimized"

export function TopBar({ title, onMenuClick, compact = false }: TopBarProps) {
  const router = useRouter()
  const pathname = usePathname()
  // Server-safe defaults; storage values are applied after mount to keep hydration stable.
  const [environment, setEnvironment] = useState<AppEnvironment>("production")
  const [org, setOrg] = useState("Organization")
  const [orgId, setOrgId] = useState<string | null>(null)
  const [isSwitchingOrg, setIsSwitchingOrg] = useState(false)
  const [minimized, setMinimized] = useState(false)
  const { mode, setMode, isLite } = useViewMode()
  const { user, signOut } = useAuth()
  const { resolvedTheme, setTheme } = useTheme()

  useEffect(() => {
    try {
      setMinimized(localStorage.getItem(TOPBAR_MINIMIZED_KEY) === "true")
    } catch {
      /* ignore */
    }
  }, [])

  function toggleMinimized() {
    setMinimized((prev) => {
      const next = !prev
      try {
        localStorage.setItem(TOPBAR_MINIMIZED_KEY, String(next))
      } catch {
        /* ignore */
      }
      return next
    })
  }

  const chromeQuiet = compact || minimized

  const switchMode = (next: "admin" | "lite") => {
    setMode(next)
    if (next === "lite" && !pathname.startsWith("/lite")) {
      router.push("/lite")
      return
    }
    if (next === "admin" && pathname.startsWith("/lite")) {
      router.push("/home")
    }
  }

  // Live profile stats (real data, no mocks). Falls back to "—" while loading/unavailable.
  const { data: overviewData } = useSWR<{ activeWorkflows?: number; successRate?: number }>(
    user ? "/api/metrics/overview" : null,
    apiFetcher,
    { revalidateOnFocus: false, refreshInterval: 60_000 },
  )
  const { data: approvalsData } = useSWR<{ approvals?: unknown[] } | unknown[]>(
    user ? "/api/approvals" : null,
    apiFetcher,
    { revalidateOnFocus: false, refreshInterval: 60_000 },
  )
  const { data: billingStatus } = useSWR<{
    planCode?: string | null
    billingStatus?: string
    billingKnown?: boolean
    _auth_degraded?: boolean
  }>(user ? "/api/billing/status" : null, apiFetcher, {
    revalidateOnFocus: false,
    refreshInterval: 120_000,
  })

  // Platform operators get links to the admin-only pages (each page and API
  // also enforces require_platform_admin server-side).
  const { data: meData } = useSWR<{ platformAdmin?: boolean }>(
    user ? "/api/auth/me" : null,
    apiFetcher,
    { revalidateOnFocus: false },
  )
  const isPlatformAdmin = meData?.platformAdmin === true

  // Real org-switcher membership list — the same organizationsApi.list() call
  // that already correctly powers /settings/organizations and the current-org
  // label below. Previously this dropdown rendered two hardcoded demo orgs
  // ("Acme Corp" / "Gravitre Labs") that were never wired to any API, so any
  // real user who clicked one would switch their session's x-org-id to a
  // legacy demo org they aren't a member of and get 403s app-wide.
  const { data: orgsData } = useSWR(
    user ? "organizations:list" : null,
    () => organizationsApi.list(),
    { revalidateOnFocus: false },
  )
  const memberOrgs = (orgsData?.organizations as Organization[] | undefined) ?? []

  const planCodeKnown = Boolean(
    billingStatus?.planCode && billingStatus.billingKnown !== false && !billingStatus._auth_degraded,
  )
  const currentPlan = planCodeKnown ? getPlan(billingStatus?.planCode) : null
  const planPriceLabel = !currentPlan
    ? "—"
    : currentPlan.price === null
      ? "Custom"
      : currentPlan.price === 0
        ? "Free"
        : `${formatPlanPrice(currentPlan)}/mo`

  const activeWorkflows =
    typeof overviewData?.activeWorkflows === "number" ? overviewData.activeWorkflows : null
  const successRate =
    typeof overviewData?.successRate === "number" ? overviewData.successRate : null
  const pendingApprovals = Array.isArray((approvalsData as { approvals?: unknown[] })?.approvals)
    ? (approvalsData as { approvals: unknown[] }).approvals.length + pausedRuns(approvalsData).length
    : Array.isArray(approvalsData)
      ? approvalsData.length
      : null

  // Derive user info from auth context
  const userEmail = user?.email ?? ""
  const userName = 
    (user?.user_metadata?.full_name as string | undefined) ||
    (user?.user_metadata?.name as string | undefined) ||
    userEmail.split("@")[0]

  useEffect(() => {
    const initialOrg = getSelectedOrgFromStorage()
    if (initialOrg?.name) setOrg(initialOrg.name)
    if (initialOrg?.id) setOrgId(initialOrg.id)
    void ensureSelectedOrg().then((resolvedOrgId) => {
      const stored = getSelectedOrgFromStorage()
      if (stored?.name) setOrg(stored.name)
      else if (resolvedOrgId) setOrg("Organization")
      setOrgId(stored?.id ?? resolvedOrgId ?? null)
    })
    setEnvironment(getSelectedEnvironmentFromStorage())
    const onEnvChange = (event: Event) => {
      const detail = (event as CustomEvent<AppEnvironment>).detail
      if (detail) setEnvironment(detail)
    }
    const onRenamed = () => {
      const name = getSelectedOrgFromStorage()?.name
      if (name) setOrg(name)
    }
    window.addEventListener("gravitre:environment-changed", onEnvChange)
    window.addEventListener(WORKSPACE_RENAMED, onRenamed)
    return () => {
      window.removeEventListener("gravitre:environment-changed", onEnvChange)
      window.removeEventListener(WORKSPACE_RENAMED, onRenamed)
    }
  }, [])

  const selectEnvironment = (next: AppEnvironment) => {
    setEnvironment(next)
    setSelectedEnvironmentInStorage(next)
  }

  const handleOrgChange = async (nextOrgId: string, nextOrgName: string) => {
    if (nextOrgId === orgId || isSwitchingOrg) return
    setIsSwitchingOrg(true)
    try {
      // Real backend switch (STA-72 multi-org) — same call already proven at
      // /settings/organizations. Persisting to localStorage afterwards keeps
      // every org-scoped fetch's `x-org-id` header (lib/fetcher.ts) in sync.
      await organizationsApi.switch(nextOrgId)
      setOrg(nextOrgName)
      setSelectedOrgInStorage({ id: nextOrgId, name: nextOrgName })
      invalidateOrgCache()
      window.location.reload()
    } catch (error) {
      console.error("Failed to switch organization", error)
      toast.error(error instanceof Error ? error.message : "Failed to switch organization")
      setIsSwitchingOrg(false)
    }
  }

  const userInitials = useMemo(() => {
    const clean = userName.trim()
    if (!clean) return "U"
    const parts = clean.split(/\s+/).filter(Boolean)
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase()
  }, [userName])

  const handleSignOut = () => {
    signOut()
  }

  return (
    <TooltipProvider delayDuration={300}>
      <header
        data-testid="app-top-bar"
        className={cn(
          // Graphite command frame: workspace → environment → page left, command centre, account right.
          "dark relative flex items-center justify-between bg-[color:var(--g-frame)] px-3 text-foreground sm:px-4 md:pl-1 md:pr-3",
          chromeQuiet ? "h-10 sm:h-10" : "h-12",
        )}
      >
        {/* Left side - Menu + (mobile) Org + Environment + Page title */}
        {/* lg+: left and right clusters share the remaining width equally, so the
            live-state + command group stays centred without overlapping either side. */}
        <div className="flex min-w-0 flex-1 items-center gap-2 overflow-hidden sm:gap-2.5">
          {/* Nav toggle — mobile drawer; tablet+ expands icon rail to labels */}
          <Button
            variant="ghost"
            size="icon"
            className={TOUCH_ICON_BUTTON}
            data-testid="nav-toggle"
            onClick={onMenuClick}
          >
            <Icon name="menu" size="lg" />
            <span className="sr-only">Toggle navigation</span>
          </Button>

          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="hidden h-8 w-8 shrink-0 md:inline-flex"
            onClick={toggleMinimized}
            aria-pressed={minimized}
            aria-label={minimized ? "Expand top menu" : "Minimize top menu"}
            title={minimized ? "Expand top menu" : "Minimize top menu"}
          >
            <Icon name={minimized ? "chevronDown" : "chevronUp"} size="sm" />
          </Button>

          {!chromeQuiet ? (
            <>
          {/* Org Selector */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="sm"
                // From sm up, a long workspace name wraps to two lines (full name on hover and in the switcher), so the
                // environment control beside it is never clipped by the centre cluster. On phones
                // the button is an icon-only touch target and keeps its size.
                className="h-11 gap-1.5 rounded-[4px] px-2.5 text-sm font-medium hover:bg-accent sm:h-8 sm:min-w-0 sm:shrink sm:px-2 sm:text-[13px]"
                aria-label={`${org}, switch organization`}
                title={org}
                data-testid="workspace-identity"
              >
                <Icon name="company" size="md" className="text-muted-foreground sm:hidden" />
                <span className="hidden min-w-0 max-w-[200px] whitespace-normal text-left text-xs font-semibold leading-[1.2] sm:block 2xl:max-w-[280px]">
                  <span className="line-clamp-2 break-words">{org}</span>
                </span>
                <Icon name="caretDown" size="sm" className="text-muted-foreground sm:hidden" />
                <Icon
                  name="caretDown"
                  size="xs"
                  className="hidden text-muted-foreground sm:block"
                />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-52">
              {memberOrgs.length > 0 ? (
                memberOrgs.map((memberOrg) => (
                  <DropdownMenuItem
                    key={memberOrg.id}
                    onClick={() => void handleOrgChange(memberOrg.id, memberOrg.name)}
                    disabled={isSwitchingOrg}
                    className="gap-2.5"
                  >
                    <OrgMonogram name={memberOrg.name} size="sm" />
                    <span className="min-w-0 flex-1 break-words">{memberOrg.name}</span>
                    {memberOrg.id === orgId ? (
                      <Icon name="check" size="sm" className="text-primary" />
                    ) : null}
                  </DropdownMenuItem>
                ))
              ) : (
                <DropdownMenuItem disabled className="gap-2.5 text-muted-foreground">
                  {org}
                </DropdownMenuItem>
              )}
              <DropdownMenuSeparator />
              {user ? <SwitcherClientsLink orgId={orgId} environment={environment} /> : null}
              <DropdownMenuItem className="gap-2 text-muted-foreground cursor-pointer" asChild>
                <Link href="/settings/organizations">
                  <Icon name="settings" size="sm" />
                  Manage organizations
                </Link>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>

          <span className="hidden shrink-0 text-muted-foreground/50 sm:inline" aria-hidden>/</span>

          {/* Environment — part of the workspace path, not a separate control cluster */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="sm"
                className="hidden h-8 shrink-0 gap-1.5 rounded-[4px] px-2 text-xs font-medium text-muted-foreground hover:bg-accent hover:text-foreground sm:flex"
                aria-label={`Environment: ${environment}. Switch environment`}
              >
                <span
                  aria-hidden
                  className={cn(
                    "h-1.5 w-1.5 rounded-full",
                    environment === "production" ? "bg-[color:var(--g-brand)]" : "bg-warning",
                  )}
                />
                {/* Production compresses to its dot on narrow frames; staging always names itself. */}
                <span className={cn("capitalize", environment === "production" && "hidden xl:inline")}>
                  {environment}
                </span>
                <Icon name="caretDown" size="xs" className="text-muted-foreground" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-40">
              <DropdownMenuItem onClick={() => selectEnvironment("production")} className="gap-2">
                <Icon name="production" size="sm" className="text-success" />
                Production
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => selectEnvironment("staging")} className="gap-2">
                <Icon name="staging" size="sm" className="text-warning" />
                Staging
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>

          {title && !chromeQuiet ? (
            <>
              {/* On phones and at lg the page's own H1 carries the name; the crumb shows where the path has room. */}
              <span className="hidden text-muted-foreground/50 md:inline lg:hidden 2xl:inline" aria-hidden>/</span>
              <span
                className="hidden max-w-[280px] truncate pl-1 text-[13px] font-semibold text-foreground md:block lg:hidden 2xl:block"
                aria-current="page"
              >
                {title}
              </span>
            </>
          ) : null}
            </>
          ) : title ? (
            <span
              className="line-clamp-2 max-w-[12rem] break-words text-sm font-semibold leading-tight text-foreground"
              aria-current="page"
            >
              {title}
            </span>
          ) : null}
        </div>

        {/* Centre — live operating state (xl+) beside the command bar */}
        <div className="flex shrink-0 items-center gap-2">
          {!chromeQuiet ? (
            <ShellOperatingPulse
              pendingApprovals={pendingApprovals}
              activeWorkflows={activeWorkflows}
              className="hidden xl:flex"
            />
          ) : null}
          <GlobalCommandBar />
        </div>

        {/* Right side - Controls */}
        <div className="flex items-center gap-1 sm:gap-1.5 lg:flex-1 lg:justify-end">

          {/* Admin/Lite Mode Toggle */}
          {!chromeQuiet ? (
          <div className="mr-1 hidden items-center gap-px rounded-[4px] bg-foreground/[0.04] p-0.5 sm:flex">
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={() => switchMode("admin")}
                  className={cn(
                    "rounded-[2px] px-2 py-0.5 text-xs font-medium transition-colors duration-150",
                    mode === "admin"
                      ? "bg-foreground/[0.12] text-foreground"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  Admin
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom" className="text-xs">
                Full access to training, workflows, and system configuration
              </TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={() => switchMode("lite")}
                  className={cn(
                    "rounded-[2px] px-2 py-0.5 text-xs font-medium transition-colors duration-150",
                    mode === "lite"
                      ? "bg-foreground/[0.12] text-foreground"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  Lite
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom" className="text-xs">
                Simplified view for assigning work and viewing results
              </TooltipContent>
            </Tooltip>
          </div>
          ) : null}

          {/* B1: Meson build chrome is full-seat only — Lite uses assigned workflows, not the builder. */}
          {!chromeQuiet && !isLite ? <MesonToolbarTrigger /> : null}

          {/* Notifications */}
          <NotificationCenter />

          <span aria-hidden className="mx-1 hidden h-5 w-px bg-[color:var(--g-frame-rule)] sm:block" />

          {/* User Avatar */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" className="group relative h-[44px] w-[44px] rounded-full p-0 hover:bg-accent sm:h-8 sm:w-8" data-testid="account-identity">
                {/* Named by text, not aria-label: the initials are decorative (WCAG 2.5.3, 4.1.2). */}
                <span className="sr-only">Account menu</span>
                <span aria-hidden className="contents">
                  <UserAccountAvatar
                    useCurrentUser
                    size="md"
                    className="relative ring-1 ring-[color:var(--g-frame-rule)] transition-colors group-hover:ring-foreground/40 sm:h-7 sm:w-7"
                  />
                </span>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-[calc(100vw-2rem)] sm:w-72 max-w-72 overflow-hidden border-divide p-0 shadow-aceternity">
              {/* Profile header with gradient */}
              <div className="relative overflow-hidden border-b border-divide bg-[color:var(--g-background)] px-4 py-4">
                <div className="relative flex items-center gap-3">
                  <div className="relative">
                    <UserAccountAvatar useCurrentUser size="xl" />
                    <div className="absolute -bottom-0.5 -right-0.5 h-3.5 w-3.5 rounded-full bg-success ring-2 ring-background" />
                  </div>
                  <div className="flex flex-col">
                    <span className="text-sm font-semibold text-foreground">{userName}</span>
                    <span className="text-xs text-muted-foreground">{userEmail}</span>
                    <span className="text-[10px] text-muted-foreground mt-0.5 flex items-center gap-1">
                      <span className="h-1.5 w-1.5 rounded-full bg-success" />
                      Active now
                    </span>
                  </div>
                </div>
              </div>
              
              {/* Quick stats */}
              <div className="grid grid-cols-3 divide-x divide-divide border-b border-divide">
                <div className="px-3 py-2.5 text-center">
                  <p className="text-lg font-semibold text-foreground">
                    {activeWorkflows ?? "—"}
                  </p>
                  <p className="text-[10px] text-muted-foreground">Workflows</p>
                </div>
                <div className="px-3 py-2.5 text-center">
                  <p className="text-lg font-semibold text-foreground">
                    {pendingApprovals ?? "—"}
                  </p>
                  <p className="text-[10px] text-muted-foreground">Approvals</p>
                </div>
                <div className="px-3 py-2.5 text-center">
                  <p className="text-lg font-semibold text-foreground">
                    {successRate !== null ? `${Math.round(successRate)}%` : "—"}
                  </p>
                  <p className="text-[10px] text-muted-foreground">Success</p>
                </div>
              </div>
              
              <div className="p-1.5">
                <DropdownMenuItem className="gap-3 cursor-pointer rounded-lg px-3 py-2.5 transition-colors" asChild>
                  <Link href="/settings/profile">
                    <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/10">
                      <Icon name="user" size="sm" className="text-primary" />
                    </div>
                    <div>
                      <p className="text-sm font-medium">Edit profile</p>
                      <p className="text-[10px] text-muted-foreground">Manage your personal info</p>
                    </div>
                  </Link>
                </DropdownMenuItem>
                <DropdownMenuItem className="gap-3 cursor-pointer rounded-lg px-3 py-2.5 transition-colors" asChild>
                  <Link href="/settings">
                    <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-secondary">
                      <Icon name="settings" size="sm" className="text-muted-foreground" />
                    </div>
                    <div>
                      <p className="text-sm font-medium">Settings</p>
                      <p className="text-[10px] text-muted-foreground">Account & preferences</p>
                    </div>
                  </Link>
                </DropdownMenuItem>
                <DropdownMenuItem className="gap-3 cursor-pointer rounded-lg px-3 py-2.5 transition-colors" asChild>
                  <Link href="/settings?section=team">
                    <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-secondary">
                      <Icon name="team" size="sm" className="text-muted-foreground" />
                    </div>
                    <div>
                      <p className="text-sm font-medium">Team</p>
                      <p className="text-[10px] text-muted-foreground">Members and roles</p>
                    </div>
                  </Link>
                </DropdownMenuItem>
                <DropdownMenuItem className="gap-3 cursor-pointer rounded-lg px-3 py-2.5 transition-colors" asChild>
                  <Link href="/settings/billing">
                    <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-secondary">
                      <Icon name="billing" size="sm" className="text-muted-foreground" />
                    </div>
                    <div className="flex-1">
                      <p className="text-sm font-medium">Billing</p>
                      <p className="text-[10px] text-muted-foreground">
                        {currentPlan ? `${currentPlan.name} Plan` : "Plan status"}
                      </p>
                    </div>
                    <span className="text-xs font-medium text-primary">{planPriceLabel}</span>
                  </Link>
                </DropdownMenuItem>
              </div>
              
              {isPlatformAdmin ? (
                <>
                  <DropdownMenuSeparator className="my-0" />
                  <div className="p-1.5" data-testid="platform-admin-links">
                    <p className="px-3 pb-1 pt-1.5 text-[11px] font-medium text-muted-foreground">
                      Platform admin
                    </p>
                    {[
                      { href: "/admin/commercial", label: "Commercial & promotions", hint: "Founder offers and promo codes", icon: "tag" as const },
                      { href: "/admin/intelligence", label: "Platform intelligence", hint: "Learning and evaluation", icon: "brain" as const },
                      { href: "/platform/cs-workspace", label: "CS workspace", hint: "Cross-org tenant health", icon: "shieldCheck" as const },
                    ].map((item) => (
                      <DropdownMenuItem key={item.href} className="gap-3 cursor-pointer rounded-lg px-3 py-2 transition-colors" asChild>
                        <Link href={item.href}>
                          <Icon name={item.icon} size="sm" className="text-muted-foreground" />
                          <div>
                            <p className="text-sm font-medium">{item.label}</p>
                            <p className="text-[10px] text-muted-foreground">{item.hint}</p>
                          </div>
                        </Link>
                      </DropdownMenuItem>
                    ))}
                  </div>
                </>
              ) : null}

              <DropdownMenuSeparator className="my-0" />

              <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                <span className="text-sm">Appearance</span>
                <div role="radiogroup" aria-label="Appearance" className="inline-flex items-center gap-0.5 rounded-[var(--np-radius-md)] bg-[color:var(--g-background-muted)] p-0.5">
                  {(["light", "dark"] as const).map((option) => (
                    <button
                      key={option}
                      type="button"
                      role="radio"
                      aria-checked={resolvedTheme === option}
                      onClick={() => setTheme(option)}
                      className={cn(
                        "rounded-[6px] px-2.5 py-1 text-xs font-medium capitalize transition-colors",
                        resolvedTheme === option
                          ? "bg-background text-foreground shadow-[0_0_0_1px_var(--g-border-default)]"
                          : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      {option}
                    </button>
                  ))}
                </div>
              </div>

              <DropdownMenuSeparator className="my-0" />
              
              <div className="p-1.5">
                <DropdownMenuItem className="gap-3 cursor-pointer rounded-lg px-3 py-2" asChild>
                  <Link href="/docs">
                    <Icon name="help" size="sm" className="text-muted-foreground" />
                    <span className="text-sm">Help & Documentation</span>
                  </Link>
                </DropdownMenuItem>
                <DropdownMenuItem
                  className="gap-3 cursor-pointer rounded-lg px-3 py-2 text-destructive focus:text-destructive focus:bg-destructive/10"
                  onClick={handleSignOut}
                >
                  <Icon name="signOut" size="sm" />
                  <span className="text-sm">Sign out</span>
                </DropdownMenuItem>
              </div>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </header>
    </TooltipProvider>
  )
}

/**
 * Partner (MSP) workspaces get a direct way to their clients from the workspace menu. Rendered inside the menu's
 * content, which mounts only while the menu is open, so no page mounts a partner-program read just by showing the
 * top bar. Nothing is read while the page was opened by a link for another workspace (`ws`/`env` from Gravitre for
 * desktop) until the person switches.
 */
function SwitcherClientsLink({ orgId, environment }: { orgId: string | null; environment: string }) {
  const elsewhere = typeof window === "undefined" || linkedElsewhere(window.location.search, orgId, environment)
  const { data } = useMspOverview(!elsewhere)
  if (elsewhere || !data?.is_msp) return null
  return (
    <DropdownMenuItem className="gap-2 text-muted-foreground cursor-pointer" asChild>
      <Link href="/settings/clients">
        <Icon name="company" size="sm" />
        Clients
      </Link>
    </DropdownMenuItem>
  )
}
