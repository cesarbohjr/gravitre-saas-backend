"use client"

import { useEffect, useMemo, useState } from "react"
import { useRouter } from "next/navigation"
import Link from "next/link"
import { motion, AnimatePresence } from "framer-motion"
import { toast } from "sonner"
import {
  ArrowLeft,
  ArrowRight,
  ExternalLink,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { StartShell } from "@/components/connect/start-shell"
import { useAuth } from "@/lib/auth-context"
import { authApi, onboardingApi } from "@/lib/api"
import { APP_ROUTES } from "@/lib/app-routes"
import { OpenGravitreAIButton } from "@/components/gravitre/open-gravitre-ai-button"
import {
  clearWelcomeDraft,
  departmentFromWelcomeRole,
  markWelcomeCompletedLocal,
  readWelcomeDraft,
  WELCOME_CONNECTORS,
  WELCOME_ROLES,
  writeWelcomeDraft,
  type WelcomeRoleId,
} from "@/lib/welcome-flow"
import { cn } from "@/lib/utils"
import { useMotionPrefs } from "@/lib/animations"

const STEPS = [
  { id: "role", title: "Your role" },
  { id: "connect", title: "Connect an app" },
  { id: "pack", title: "Add a pack" },
  { id: "chat", title: "First question" },
  { id: "done", title: "All set" },
] as const

const ART = ["moment-welcome", "spot-connectors", "agents-playbook", "home-hero", "moment-milestone"]
const DEFAULT_SKIP_ROLE: WelcomeRoleId = "ops"

export default function WelcomePage() {
  const { user, loading } = useAuth()
  const router = useRouter()
  const [hydrated, setHydrated] = useState(false)
  const [stepIndex, setStepIndex] = useState(0)
  const [role, setRole] = useState<WelcomeRoleId | null>(null)
  const [jobTitle, setJobTitle] = useState("")
  const [department, setDepartment] = useState("")
  const [skippedConnect, setSkippedConnect] = useState(false)
  const [selectedConnector, setSelectedConnector] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const { reduced } = useMotionPrefs()

  useEffect(() => {
    const draft = readWelcomeDraft()
    if (draft) {
      setStepIndex(draft.stepIndex)
      setRole(draft.role)
      setJobTitle(draft.jobTitle ?? "")
      setDepartment(draft.department ?? "")
      setSkippedConnect(draft.skippedConnect)
      setSelectedConnector(draft.selectedConnector)
    }
    setHydrated(true)
  }, [])

  useEffect(() => {
    if (!hydrated) return
    writeWelcomeDraft({
      stepIndex,
      role,
      skippedConnect,
      selectedConnector,
      jobTitle,
      department,
    })
  }, [hydrated, stepIndex, role, skippedConnect, selectedConnector, jobTitle, department])

  useEffect(() => {
    if (loading || user) return
    router.replace("/login?intent=login")
  }, [loading, user, router])

  const selectedRole = useMemo(
    () => WELCOME_ROLES.find((entry) => entry.id === role) ?? null,
    [role],
  )

  const selectedConnectorMeta = useMemo(
    () => WELCOME_CONNECTORS.find((entry) => entry.type === selectedConnector) ?? null,
    [selectedConnector],
  )

  async function persistProfileIdentity() {
    const title = jobTitle.trim()
    const dept = department.trim() || departmentFromWelcomeRole(role)
    if (!title && !dept) return
    await authApi.updateProfile({
      job_title: title || undefined,
      department: dept || undefined,
    })
  }

  async function skipEntireWelcome() {
    setSubmitting(true)
    try {
      const roleToSave = role ?? DEFAULT_SKIP_ROLE
      await persistProfileIdentity()
      await onboardingApi.welcomeComplete(roleToSave, true)
      clearWelcomeDraft()
      markWelcomeCompletedLocal()
      toast.success("Setup skipped.")
      router.replace(APP_ROUTES.home)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not skip setup")
    } finally {
      setSubmitting(false)
    }
  }

  async function finishWelcome(skippedOptional: boolean) {
    const roleToSave = role ?? DEFAULT_SKIP_ROLE
    setSubmitting(true)
    try {
      await persistProfileIdentity()
      await onboardingApi.welcomeComplete(roleToSave, skippedOptional)
      clearWelcomeDraft()
      markWelcomeCompletedLocal()
      toast.success("Your workspace is ready.")
      router.replace(APP_ROUTES.home)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Your setup wasn’t saved. Try again.")
    } finally {
      setSubmitting(false)
    }
  }

  if (loading || !hydrated) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <p className="text-sm text-muted-foreground">Loading…</p>
      </div>
    )
  }

  if (!user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <p className="text-sm text-muted-foreground">Redirecting to sign in…</p>
      </div>
    )
  }

  return (
    <StartShell
      wide
      art={ART[stepIndex]}
      above={
      <motion.div
        initial={reduced ? false : { opacity: 0, y: -8 }}
        animate={{ opacity: 1, y: 0 }}
        className="flex w-full items-center gap-2"
      >
        {STEPS.map((step, index) => (
          <div key={step.id} className="flex flex-1 flex-col gap-1" aria-current={index === stepIndex ? "step" : undefined}>
            <motion.div
              className={cn(
                "h-1 rounded-full",
                index <= stepIndex ? "bg-[color:var(--g-emerald)]" : "bg-muted",
              )}
              initial={false}
              animate={
                index === stepIndex && !reduced
                  ? { scaleX: [0.85, 1], opacity: [0.7, 1] }
                  : { scaleX: 1, opacity: 1 }
              }
              transition={{ duration: 0.4 }}
            />
            <span className="hidden text-xs text-muted-foreground sm:block">{step.title}</span>
          </div>
        ))}
      </motion.div>
      }
    >
        <AnimatePresence mode="wait">
          {stepIndex === 0 && (
            <StepShell
              key="role"
              title="What brings you to Gravitre?"
              description="This sets your first suggestions. You can change it later."
            >
              <div className="grid gap-2 sm:grid-cols-2">
                {WELCOME_ROLES.map((entry) => (
                  <button
                    key={entry.id}
                    type="button"
                    onClick={() => {
                      setRole(entry.id)
                      if (!department.trim()) setDepartment(entry.label)
                    }}
                    className={cn(
                      "rounded-xl border p-3 text-left transition-colors",
                      role === entry.id
                        ? "border-brand/40 bg-brand/10"
                        : "border-border hover:bg-muted/40",
                    )}
                  >
                    <p className="text-sm font-medium text-foreground">{entry.label}</p>
                    <p className="mt-1 text-xs text-muted-foreground">{entry.description}</p>
                  </button>
                ))}
              </div>
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <label className="space-y-1.5 text-left">
                  <span className="text-xs font-medium text-muted-foreground">
                    Job title
                  </span>
                  <input
                    type="text"
                    value={jobTitle}
                    onChange={(event) => setJobTitle(event.target.value)}
                    placeholder="e.g. Operations Manager"
                    className="h-11 w-full rounded-[10px] border border-border bg-background px-3 text-sm text-foreground outline-none focus:border-brand/50"
                  />
                </label>
                <label className="space-y-1.5 text-left">
                  <span className="text-xs font-medium text-muted-foreground">
                    Department
                  </span>
                  <input
                    type="text"
                    value={department}
                    onChange={(event) => setDepartment(event.target.value)}
                    placeholder="e.g. Operations"
                    className="h-11 w-full rounded-[10px] border border-border bg-background px-3 text-sm text-foreground outline-none focus:border-brand/50"
                  />
                </label>
              </div>
            </StepShell>
          )}

          {stepIndex === 1 && (
            <StepShell
              key="connect"
              title="Connect an app"
              description="Pick one you already use. You can add more later."
            >
              <div className="grid gap-2 sm:grid-cols-2">
                {WELCOME_CONNECTORS.map((connector) => (
                  <button
                    key={connector.type}
                    type="button"
                    onClick={() => {
                      setSelectedConnector(connector.type)
                      setSkippedConnect(false)
                    }}
                    className={cn(
                      "min-h-11 rounded-[10px] border px-3 py-2.5 text-left text-sm font-medium transition-colors",
                      selectedConnector === connector.type
                        ? "border-brand/40 bg-brand/10 text-foreground"
                        : "border-border bg-background/60 text-foreground hover:bg-muted/40",
                    )}
                  >
                    {connector.label}
                  </button>
                ))}
              </div>
              {selectedConnectorMeta ? (
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="default"
                    className="min-h-11 gap-2"
                    onClick={() => {
                      window.open(selectedConnectorMeta.href, "_blank", "noopener,noreferrer")
                    }}
                  >
                    Connect {selectedConnectorMeta.label}
                    <ExternalLink className="h-3.5 w-3.5" />
                  </Button>
                  <p className="text-xs text-muted-foreground">
                    Opens in a new tab. Come back here when it’s done.
                  </p>
                </div>
              ) : null}
              <div className="mt-3">
                {/* A new tab, like the apps above, so setup is still here afterwards. */}
                <a href="/connectors" target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-primary hover:underline">
                  Don’t see yours? See every app
                  <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
                  <span className="sr-only">(opens in a new tab)</span>
                </a>
              </div>
              <Button
                variant="ghost"
                size="default"
                className="mt-3 text-muted-foreground"
                onClick={() => {
                  setSkippedConnect(true)
                  setSelectedConnector(null)
                  setStepIndex(2)
                }}
              >
                Skip for now
              </Button>
            </StepShell>
          )}

          {stepIndex === 2 && (
            <StepShell
              key="pack"
              title="Add a ready-made pack"
              description="Agents and workflows made for one team."
            >
              {selectedRole?.packSlug ? (
                <Link
                  href={`/marketplace/assets/${encodeURIComponent(selectedRole.packSlug)}?returnTo=${encodeURIComponent(APP_ROUTES.welcome)}`}
                  className="inline-flex items-center gap-2 rounded-[8px] border border-[color:var(--g-emerald)]/30 bg-[color:var(--g-emerald-pale)] px-4 py-3 text-sm font-medium text-[color:var(--g-emerald-deep)]"
                >
                  See the pack for your team
                  <ArrowRight className="h-4 w-4" />
                </Link>
              ) : null}
              <Link
                href={`${APP_ROUTES.marketplace}?returnTo=${encodeURIComponent(APP_ROUTES.welcome)}`}
                className="mt-3 inline-flex items-center gap-2 text-sm font-medium text-primary hover:underline"
              >
                See everything in the Marketplace
              </Link>
            </StepShell>
          )}

          {stepIndex === 3 && (
            <StepShell
              key="chat"
              title="Ask your first question"
              description="Ask for an answer or for work. Changes to your apps wait for approval unless your policy allows them."
            >
              <div className="rounded-[10px] border border-dashed border-[color:var(--g-emerald)]/35 bg-[color:var(--g-emerald-pale)] p-4 text-sm text-muted-foreground">
                Try:{" "}
                <span className="font-medium text-foreground">
                  {selectedRole?.suggestedPrompt ?? "What should Gravitre help me with first?"}
                </span>
              </div>
              <Button asChild className="mt-4">
                <OpenGravitreAIButton prompt={selectedRole?.suggestedPrompt ?? ""}>
                  Ask Gravitre
                </OpenGravitreAIButton>
              </Button>
            </StepShell>
          )}

          {stepIndex === 4 && (
            <StepShell
              key="done"
              title="You’re ready"
              description="Next, you could:"
            >
              <ul className="space-y-2 text-sm text-muted-foreground">
                <li>• Connect another app</li>
                <li>• Set a goal</li>
                <li>• Give an agent some work</li>
              </ul>
            </StepShell>
          )}
        </AnimatePresence>

        <div className="mt-2 flex items-center justify-between gap-3 border-t border-border pt-5">
          <Button
            variant="ghost"
            size="default"
            disabled={stepIndex === 0 || submitting}
            onClick={() => setStepIndex((value) => Math.max(0, value - 1))}
          >
            <ArrowLeft className="mr-1 h-4 w-4" />
            Back
          </Button>

          <div className="flex gap-2">
            <Button
              variant="ghost"
              size="default"
              disabled={submitting}
              onClick={() => void skipEntireWelcome()}
            >
              Skip setup
            </Button>
            {stepIndex < STEPS.length - 1 ? (
              <Button
                size="default"
                disabled={(stepIndex === 0 && !role) || submitting}
                onClick={() => setStepIndex((value) => Math.min(STEPS.length - 1, value + 1))}
              >
                Continue
                <ArrowRight className="ml-1 h-4 w-4" />
              </Button>
            ) : (
              <Button
                size="default"
                disabled={submitting}
                onClick={() => void finishWelcome(skippedConnect)}
              >
                Go to home
              </Button>
            )}
          </div>
        </div>
    </StartShell>
  )
}

function StepShell({
  title,
  description,
  children,
}: {
  title: string
  description: string
  children: React.ReactNode
}) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -8 }}
      className="space-y-4"
    >
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">{title}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{description}</p>
      </div>
      {children}
    </motion.div>
  )
}
