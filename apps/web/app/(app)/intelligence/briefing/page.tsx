"use client"

import { Suspense, useEffect, useMemo, useRef, useState } from "react"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { AppShell } from "@/components/gravitre/app-shell"
import { useGravitreAIWorkspace } from "@/components/gravitre/ai-workspace-provider"
import { CenteredLoader } from "@/components/gravitre/gravitre-loader"
import { EmptyState, ErrorState } from "@/components/gravitre/empty-state"
import { ProviderLogo } from "@/components/gravitre/provider-logo"
import { GravitreMark } from "@/components/brand/gravitre-mark"
import { briefingQuestion, connectPath, readProblem, type Story } from "@/components/briefing/briefing-model"
import { BusinessBriefingView } from "@/components/briefing/briefing-view"
import { latest, viewOf } from "@/components/briefing/use-briefing"
import { useOverview } from "@/components/intelligence/overview/use-overview"
import { intelligenceApi, type IntelligenceOverviewSweep } from "@/lib/api"
import { APP_ROUTES } from "@/lib/app-routes"
import { useAuth } from "@/lib/auth-context"
import { ApiError } from "@/lib/fetcher"
import { suggestGoal } from "@/lib/goal-suggestion"
import { getQuickOrgId } from "@/lib/org-context"
import { useOrgAdmin } from "@/lib/use-org-admin"
import "@/components/briefing/briefing.css"

function Briefing() {
  const router = useRouter()
  const wanted = useSearchParams().get("goal")
  const { user } = useAuth()
  const { isWorkspaceAdmin: isAdmin, loading: checking } = useOrgAdmin()
  const { summonWorkspace } = useGravitreAIWorkspace()
  const [asked, setAsked] = useState<IntelligenceOverviewSweep | null>(null)
  const [asking, setAsking] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const org = getQuickOrgId()
  const { data, error, mutate } = useOverview(user && isAdmin ? ["intelligence-overview", org] : null, asked)

  // One refresh that couldn't load the apps doesn't take away the briefing already shown.
  const shown = useRef<{ org: typeof org; answer: NonNullable<typeof data> | null }>({ org, answer: null })
  if (shown.current.org !== org) shown.current = { org, answer: null } // Another workspace's briefing is never kept.
  if (data) shown.current.answer = latest(shown.current.answer, data)
  const answer = shown.current.answer
  const view = useMemo(() => (answer ? viewOf(answer, asked) : null), [answer, asked])

  const toGoal = (story: Story) => {
    if (!story.goal) return
    suggestGoal({ objective: `${story.goal.text} within ${story.goal.days} days`, area: story.area, metric: story.goal.metric, start: story.goal.baseline, target: story.goal.target, briefing: story.briefing ? { id: story.briefing, finding: story.id } : undefined })
    router.push("/goals")
  }
  // The other apps send a person here to make a Goal from one finding.
  useEffect(() => {
    if (!wanted || !view) return
    const story = [view.start, ...view.others].find((s) => s?.id === wanted)
    if (story?.goal) toGoal(story)
    else {
      setProblem("That one is no longer in the briefing. Here is what it says now.")
      router.replace(APP_ROUTES.businessBriefing)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the briefing is here
  }, [wanted, Boolean(view)])

  const readAgain = async () => {
    if (asking || view?.busy) return
    setAsking(true)
    setProblem(null)
    try {
      setAsked((await intelligenceApi.requestOverviewSweep()).sweep)
    } catch (err) {
      setProblem(readProblem(err instanceof ApiError ? err.status : null, err instanceof Error ? err.message : ""))
    } finally {
      setAsking(false)
      void mutate()
    }
  }

  if (!isAdmin && !checking) {
    return <EmptyState title="The business briefing is for owners and admins" description="It brings together figures from every connected app. Ask an owner or admin of this workspace to share what it says." />
  }
  if ((error || data) && !view) return <ErrorState title="Couldn’t load the briefing" description="Nothing was changed. Try again in a moment." onRetry={() => void mutate()} />
  if (!view || (wanted && view.start?.id === wanted)) return <CenteredLoader />
  return (
    <BusinessBriefingView
      view={view}
      asking={asking}
      problem={problem}
      logo={(app, size) => (app === "gravitre" ? <GravitreMark aria-hidden="true" style={{ width: size, height: "auto", color: "#19c37d" }} /> : <ProviderLogo provider={app} size={size > 16 ? "md" : "sm"} decorative />)}
      actions={{
        talk: () => summonWorkspace({ presentation: "compact", agentScope: null, composerText: briefingQuestion(view), submit: true, voice: true }),
        read: () => void readAgain(),
        goal: toGoal,
        connect: (to) => router.push(connectPath(to)),
        open: (href) => (href.startsWith("/") ? router.push(href) : window.open(href, "_blank", "noopener,noreferrer")),
      }}
    />
  )
}

export default function BusinessBriefingPage() {
  return (
    <AppShell>
      <div className="mx-auto w-full max-w-[1088px] px-4 pb-14 pt-5 sm:px-6">
        <nav aria-label="Breadcrumb" className="mb-4 flex items-center gap-2 text-[13px] text-[color:var(--g-text-muted)]">
          <Link href={APP_ROUTES.intelligence} className="hover:underline">Intelligence</Link>
          <span aria-hidden="true">›</span>
          <span aria-current="page" className="font-medium text-[color:var(--g-text-primary)]">Business briefing</span>
        </nav>
        <Suspense fallback={<CenteredLoader />}><Briefing /></Suspense>
      </div>
    </AppShell>
  )
}
