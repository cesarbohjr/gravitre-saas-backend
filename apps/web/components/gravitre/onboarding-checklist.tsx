"use client"

import { useState, useEffect, createContext, useContext, useCallback, useMemo, startTransition } from "react"
import { motion, AnimatePresence } from "framer-motion"
import Link from "next/link"
import { usePathname } from "next/navigation"
import useSWR from "swr"
import {
  Check,
  ChevronDown,
  ChevronUp,
  Bot,
  Plug,
  Users,
  Zap,
  X,
  ArrowRight,
  Rocket,
  Gift,
  UserCheck,
  PlayCircle,
} from "lucide-react"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { useAuth } from "@/lib/auth-context"
import { fetcher as apiFetcher } from "@/lib/fetcher"
import { connectorsApi, onboardingApi, settingsApi } from "@/lib/api"
import { APP_ROUTES } from "@/lib/app-routes"
import {
  ONBOARDING_CHECKLIST_STEPS,
  ONBOARDING_ROUTE_STEP_MAP,
  type OnboardingChecklistStepKey,
} from "@/lib/onboarding-checklist-steps"
import type { ConnectorListResponse, OnboardingProgress } from "@/types/api"

/** Mirrors backend ACTIVE_CONNECTOR_STATUSES (app/connectors/constants.py). */
const ACTIVE_CONNECTOR_STATUSES = new Set(["active", "connected", "syncing", "healthy"])

// Types
interface ChecklistItem {
  id: string
  stepKey: string
  title: string
  description: string
  href: string
  icon: React.ElementType
  completed: boolean
}

interface OrgSettings {
  onboarding?: {
    checklist_dismissed?: boolean
  }
}

const itemIconMap: Record<string, React.ElementType> = {
  "create-account": UserCheck,
  "connect-tool": Plug,
  "create-agent": Bot,
  "run-first-task": PlayCircle,
  "setup-workflow": Zap,
  "invite-team": Users,
}

const CHECKLIST_DEFS: Omit<ChecklistItem, "completed">[] = ONBOARDING_CHECKLIST_STEPS.map((step) => ({
  id: step.id,
  stepKey: step.stepKey,
  title: step.title,
  description: step.description,
  href: step.stepKey === "welcome" ? APP_ROUTES.welcome : step.href,
  icon: itemIconMap[step.id] ?? Rocket,
}))

const LEGACY_WELCOME_KEYS = new Set(["role", "ready", "success"])

function buildItemsFromProgress(
  progress: OnboardingProgress | undefined,
  accountComplete: boolean,
): ChecklistItem[] {
  const completedKeys = new Set<OnboardingChecklistStepKey>(
    (progress?.steps ?? [])
      .filter((step) => step.is_completed)
      .map((step) => step.key as OnboardingChecklistStepKey),
  )
  for (const legacyKey of LEGACY_WELCOME_KEYS) {
    if ((progress?.steps ?? []).some((step) => step.key === legacyKey && step.is_completed)) {
      completedKeys.add("welcome")
    }
  }
  if (accountComplete || progress?.welcome_completed) {
    completedKeys.add("welcome")
  }

  return CHECKLIST_DEFS.map((def) => ({
    ...def,
    icon: itemIconMap[def.id] ?? def.icon,
    completed: completedKeys.has(def.stepKey as OnboardingChecklistStepKey),
  }))
}

const ROUTE_STEP_MAP = ONBOARDING_ROUTE_STEP_MAP

async function persistChecklistDismissed() {
  const payload = await settingsApi.get()
  const current = (payload.settings ?? {}) as OrgSettings
  const nextSettings = {
    ...current,
    onboarding: {
      ...(current.onboarding ?? {}),
      checklist_dismissed: true,
    },
  }
  await settingsApi.update({ settings: nextSettings })
}

// Context
interface OnboardingContextType {
  items: ChecklistItem[]
  completedCount: number
  totalCount: number
  progress: number
  isComplete: boolean
  isDismissed: boolean
  markComplete: (itemId: string) => void
  markIncomplete: (itemId: string) => void
  dismiss: () => void
  reset: () => void
}

const OnboardingContext = createContext<OnboardingContextType | null>(null)

export function useOnboarding() {
  const context = useContext(OnboardingContext)
  if (!context) {
    throw new Error("useOnboarding must be used within OnboardingProvider")
  }
  return context
}

// Provider
export function OnboardingProvider({ children }: { children: React.ReactNode }) {
  const { user } = useAuth()
  const pathname = usePathname()
  const [dismissed, setDismissed] = useState(false)
  const [welcomeSynced, setWelcomeSynced] = useState(false)

  const { data: progress, mutate: mutateProgress } = useSWR<OnboardingProgress>(
    user ? "/api/onboarding" : null,
    apiFetcher,
    { revalidateOnFocus: false },
  )

  const { data: settingsPayload, mutate: mutateSettings } = useSWR<{ settings?: OrgSettings }>(
    user ? "/api/settings" : null,
    apiFetcher,
    { revalidateOnFocus: false },
  )

  useEffect(() => {
    const serverDismissed = Boolean(settingsPayload?.settings?.onboarding?.checklist_dismissed)
    startTransition(() => setDismissed(serverDismissed))
  }, [settingsPayload])

  // Auto-complete account step for authenticated users
  useEffect(() => {
    if (!user || welcomeSynced || !progress) return
    const welcomeDone = progress.steps?.some((step) => step.key === "welcome" && step.is_completed)
    if (welcomeDone) {
      startTransition(() => setWelcomeSynced(true))
      return
    }
    startTransition(() => setWelcomeSynced(true))
    void onboardingApi
      .completeStep("welcome")
      .then(() => mutateProgress())
      .catch(() => undefined)
  }, [user, welcomeSynced, progress, mutateProgress])

  const routeMatch = pathname
    ? ROUTE_STEP_MAP.find(({ prefix }) => pathname === prefix || pathname.startsWith(`${prefix}/`))
    : undefined
  const connectPending =
    routeMatch?.stepKey === "connect" &&
    !progress?.steps?.some((step) => step.key === "connect" && step.is_completed)
  // The backend refuses "connect" until the org has an active connector.
  const { data: connectorList } = useSWR<ConnectorListResponse>(
    user && connectPending ? "/api/connectors" : null,
    () => connectorsApi.list(),
    { revalidateOnFocus: false },
  )
  const hasActiveConnector = (connectorList?.connectors ?? []).some((c) =>
    ACTIVE_CONNECTOR_STATUSES.has(String(c.status)),
  )

  // Auto-complete steps when user visits relevant routes
  useEffect(() => {
    if (!user || !progress || !routeMatch) return

    const alreadyDone = progress.steps?.some(
      (step) => step.key === routeMatch.stepKey && step.is_completed,
    )
    if (alreadyDone) return
    if (routeMatch.stepKey === "connect" && !hasActiveConnector) return

    void onboardingApi
      .completeStep(routeMatch.stepKey)
      .then(() => mutateProgress())
      .catch(() => undefined)
  }, [user, routeMatch, progress, hasActiveConnector, mutateProgress])

  const items = useMemo(
    () => buildItemsFromProgress(progress, Boolean(user)),
    [progress, user],
  )

  const completedCount = items.filter((item) => item.completed).length
  const totalCount = items.length
  const progressPct = totalCount > 0 ? (completedCount / totalCount) * 100 : 0
  const isComplete = totalCount > 0 && completedCount === totalCount

  const markComplete = useCallback(
    (itemId: string) => {
      const item = CHECKLIST_DEFS.find((def) => def.id === itemId)
      if (!item || items.find((i) => i.id === itemId)?.completed) return
      void onboardingApi
        .completeStep(item.stepKey)
        .then(() => mutateProgress())
        .catch(() => undefined)
    },
    [items, mutateProgress],
  )

  const markIncomplete = useCallback((_itemId: string) => {
    // Server-tracked checklist; no uncomplete in v1
  }, [])

  const dismiss = useCallback(() => {
    setDismissed(true)
    void persistChecklistDismissed()
      .then(() => mutateSettings())
      .catch((err) => console.warn("Failed to persist checklist dismiss", err))
  }, [mutateSettings])

  const reset = useCallback(() => {
    setDismissed(false)
    void onboardingApi.reset().then(() => mutateProgress())
  }, [mutateProgress])

  return (
    <OnboardingContext.Provider
      value={{
        items,
        completedCount,
        totalCount,
        progress: progressPct,
        isComplete,
        isDismissed: dismissed,
        markComplete,
        markIncomplete,
        dismiss,
        reset,
      }}
    >
      {children}
    </OnboardingContext.Provider>
  )
}

// Floating Checklist Widget
export function OnboardingChecklist() {
  const pathname = usePathname()
  const { user } = useAuth()
  const {
    items,
    completedCount,
    totalCount,
    progress,
    isComplete,
    isDismissed,
    markComplete,
    dismiss,
  } = useOnboarding()
  const [isExpanded, setIsExpanded] = useState(false)
  const [showCelebration, setShowCelebration] = useState(false)

  // Hide on marketing pages and for non-admin users
  const isMarketingPage = pathname?.startsWith("/(marketing)") || 
    pathname === "/" || 
    pathname === "/login" || 
    pathname === "/pricing" ||
    pathname === "/features" ||
    pathname === "/docs" ||
    pathname === "/about" ||
    pathname === "/careers" ||
    pathname === "/contact" ||
    pathname === "/get-started" ||
    pathname?.startsWith("/blog")
  
  const hiddenPaths = ["/onboarding", "/lite"]
  const isHiddenPath = hiddenPaths.some((path) => pathname === path || pathname?.startsWith(path))

  const shouldHide = isMarketingPage || isHiddenPath || !user

  // Show celebration when complete
  useEffect(() => {
    if (isComplete && !showCelebration) {
      const showTimer = setTimeout(() => setShowCelebration(true), 0)
      const timer = setTimeout(() => setShowCelebration(false), 5000)
      return () => {
        clearTimeout(showTimer)
        clearTimeout(timer)
      }
    }
  }, [isComplete, showCelebration])

  if (shouldHide || isDismissed || (isComplete && !showCelebration)) {
    return null
  }

  return (
    <AnimatePresence>
      <motion.div
        initial={{ opacity: 0, y: 20, scale: 0.95 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 20, scale: 0.95 }}
        className="fixed z-50 max-md:bottom-[calc(56px+env(safe-area-inset-bottom)+12px)] max-md:left-[88px] max-md:right-3 md:bottom-6 md:right-6 md:w-80"
      >
        {/* Celebration overlay */}
        {showCelebration && (
          <motion.div
            initial={{ opacity: 0, scale: 0.8 }}
            animate={{ opacity: 1, scale: 1 }}
            className="absolute inset-0 -m-4 rounded-[10px] bg-gradient-to-br from-success/20 to-info/20 blur-xl"
          />
        )}

        <div className="relative rounded-[10px] border border-border bg-card shadow-xl overflow-hidden">
          {/* Header */}
          <button
            onClick={() => setIsExpanded(!isExpanded)}
            className="w-full p-4 flex items-center gap-3 hover:bg-secondary/50 transition-colors"
          >
            <div className="relative">
              <div
                className={cn(
                  "h-10 w-10 rounded-xl flex items-center justify-center transition-colors",
                  isComplete
                    ? "bg-success"
                    : "bg-gradient-to-br from-success/20 to-info/20"
                )}
              >
                {isComplete ? (
                  <Gift className="h-5 w-5 text-success-foreground" />
                ) : (
                  <Rocket className="h-5 w-5 text-success" />
                )}
              </div>
              {/* Progress ring */}
              {!isComplete && (
                <svg
                  className="absolute inset-0 h-10 w-10 -rotate-90"
                  viewBox="0 0 40 40"
                >
                  <circle
                    cx="20"
                    cy="20"
                    r="18"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="3"
                    className="text-secondary"
                  />
                  <circle
                    cx="20"
                    cy="20"
                    r="18"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="3"
                    strokeDasharray={`${progress * 1.13} 113`}
                    className="text-success transition-all duration-500"
                    strokeLinecap="round"
                  />
                </svg>
              )}
            </div>
            <div className="flex-1 text-left">
              <p className="text-sm font-medium text-foreground">
                {isComplete ? "Setup complete!" : "Getting started"}
              </p>
              <p className="text-xs text-muted-foreground">
                {isComplete
                  ? "You're ready to go"
                  : `${completedCount} of ${totalCount} complete`}
              </p>
            </div>
            {isExpanded ? (
              <ChevronDown className="h-4 w-4 text-muted-foreground" />
            ) : (
              <ChevronUp className="h-4 w-4 text-muted-foreground" />
            )}
          </button>

          {/* Expanded content */}
          <AnimatePresence>
            {isExpanded && (
              <motion.div
                initial={{ height: 0, opacity: 0 }}
                animate={{ height: "auto", opacity: 1 }}
                exit={{ height: 0, opacity: 0 }}
                transition={{ duration: 0.2 }}
              >
                <div className="border-t border-border">
                  {/* Progress bar */}
                  <div className="px-4 pt-3 pb-2">
                    <div className="h-1.5 rounded-full bg-secondary overflow-hidden">
                      <motion.div
                        className="h-full bg-gradient-to-r from-success to-info"
                        initial={{ width: 0 }}
                        animate={{ width: `${progress}%` }}
                        transition={{ duration: 0.5, ease: "easeOut" }}
                      />
                    </div>
                  </div>

                  {/* Checklist items */}
                  <div className="px-2 pb-2 max-h-64 overflow-y-auto">
                    {items.map((item, index) => {
                      const Icon = item.icon
                      return (
                        <motion.div
                          key={item.id}
                          initial={{ opacity: 0, x: -10 }}
                          animate={{ opacity: 1, x: 0 }}
                          transition={{ delay: index * 0.05 }}
                        >
                          <Link
                            href={item.href}
                            onClick={() => !item.completed && markComplete(item.id)}
                            className={cn(
                              "flex items-center gap-3 p-3 rounded-xl transition-colors",
                              item.completed
                                ? "opacity-60"
                                : "hover:bg-secondary/50"
                            )}
                          >
                            <div
                              className={cn(
                                "h-8 w-8 rounded-lg flex items-center justify-center shrink-0 transition-colors",
                                item.completed
                                  ? "bg-success/10"
                                  : "bg-secondary"
                              )}
                            >
                              {item.completed ? (
                                <Check className="h-4 w-4 text-success" />
                              ) : (
                                <Icon className="h-4 w-4 text-muted-foreground" />
                              )}
                            </div>
                            <div className="flex-1 min-w-0">
                              <p
                                className={cn(
                                  "text-sm font-medium truncate",
                                  item.completed
                                    ? "text-muted-foreground line-through"
                                    : "text-foreground"
                                )}
                              >
                                {item.title}
                              </p>
                              <p className="text-xs text-muted-foreground truncate">
                                {item.description}
                              </p>
                            </div>
                            {!item.completed && (
                              <ArrowRight className="h-4 w-4 text-muted-foreground shrink-0" />
                            )}
                          </Link>
                        </motion.div>
                      )
                    })}
                  </div>

                  {/* Footer */}
                  <div className="px-4 py-3 border-t border-border bg-secondary/30">
                    {isComplete ? (
                      <Button
                        onClick={dismiss}
                        className="w-full bg-success hover:bg-success/90"
                      >
                        <Check className="h-4 w-4 mr-2" />
                        Dismiss checklist
                      </Button>
                    ) : (
                      <button
                        onClick={dismiss}
                        className="w-full text-center text-xs text-muted-foreground hover:text-foreground transition-colors"
                      >
                        Skip for now
                      </button>
                    )}
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </motion.div>
    </AnimatePresence>
  )
}

// Inline progress card (for dashboard)
export function OnboardingProgressCard({ className }: { className?: string }) {
  const { items, completedCount, totalCount, progress, isComplete, isDismissed, dismiss } =
    useOnboarding()

  if (isDismissed || isComplete) {
    return null
  }

  const nextItem = items.find((item) => !item.completed)

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      className={cn(
        "rounded-[10px] border border-border bg-card p-5 relative overflow-hidden",
        className
      )}
    >
      {/* Background gradient */}
      <div className="absolute inset-0 bg-gradient-to-br from-success/5 via-transparent to-info/5" />

      <div className="relative">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-gradient-to-br from-success/20 to-info/20 flex items-center justify-center">
              <Rocket className="h-5 w-5 text-success" />
            </div>
            <div>
              <h3 className="font-semibold text-foreground">Getting started</h3>
              <p className="text-xs text-muted-foreground">
                {completedCount} of {totalCount} steps complete
              </p>
            </div>
          </div>
          <button
            onClick={dismiss}
            aria-label="Dismiss getting started"
            className="h-8 w-8 rounded-lg hover:bg-secondary flex items-center justify-center transition-colors"
          >
            <X className="h-4 w-4 text-muted-foreground" />
          </button>
        </div>

        {/* Progress bar */}
        <div className="h-2 rounded-full bg-secondary overflow-hidden mb-4">
          <motion.div
            className="h-full bg-gradient-to-r from-success to-info"
            initial={{ width: 0 }}
            animate={{ width: `${progress}%` }}
            transition={{ duration: 0.5, ease: "easeOut" }}
          />
        </div>

        {/* Next step */}
        {nextItem && (
          <Link
            href={nextItem.href}
            className="flex items-center gap-3 p-3 rounded-xl bg-secondary/50 hover:bg-secondary transition-colors group"
          >
            <div className="h-8 w-8 rounded-lg bg-success/10 flex items-center justify-center">
              <nextItem.icon className="h-4 w-4 text-success" />
            </div>
            <div className="flex-1">
              <p className="text-sm font-medium text-foreground">
                Next: {nextItem.title}
              </p>
              <p className="text-xs text-muted-foreground">{nextItem.description}</p>
            </div>
            <ArrowRight className="h-4 w-4 text-muted-foreground group-hover:translate-x-1 transition-transform" />
          </Link>
        )}
      </div>
    </motion.div>
  )
}
