import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { briefingView, readProblem, stillWaiting, underWay, type BriefingSweep, type BriefingView, type BusinessBriefing } from "./briefing-model"

/** What GET /api/intelligence/overview says that the briefing needs. */
export type BriefingAnswer = { briefing?: BusinessBriefing | null; latest_sweep: BriefingSweep | null; readiness: { connector_count: number } | null }
export type BriefingApi = { briefing: () => Promise<BriefingAnswer>; readBusiness: () => Promise<{ sweep: BriefingSweep }> }

/** The server couldn't tell which apps are connected, so it gave no briefing. That isn't the same as there being none. */
export const unloaded = (answer: BriefingAnswer): boolean => !answer.briefing && answer.readiness === null

/** What to show after one more answer: one that couldn't be loaded takes nothing away. Null when there is nothing to show yet. */
export function latest<T extends BriefingAnswer>(shown: T | null, next: T): T | null {
  if (!unloaded(next)) return next
  return !shown?.briefing && underWay(next.latest_sweep) ? next : shown
}

/** The briefing shown, and the one just asked for. The website and the apps decide this the same way. */
export function viewOf(answer: BriefingAnswer, asked: BriefingSweep | null): BriefingView {
  const sweep = answer.latest_sweep
  return briefingView(answer.briefing ?? null, asked && stillWaiting(asked, sweep) && !underWay(sweep) ? asked : sweep, answer.readiness?.connector_count ?? null)
}

/**
 * The briefing for the desktop and phone apps: read when opened, and followed app by app while one is being written.
 * Nothing is shown or sent once `current` says the workspace has changed.
 */
export function useBriefing(api: BriefingApi, current: () => boolean, every = 4_000) {
  const [answer, setAnswer] = useState<BriefingAnswer | null>(null)
  const [failed, setFailed] = useState(false)
  const [asked, setAsked] = useState<BriefingSweep | null>(null)
  const [asking, setAsking] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const live = useRef(true)
  useEffect(() => {
    live.current = true
    return () => { live.current = false }
  }, [])
  const ok = useCallback(() => live.current && current(), [current])

  const load = useCallback(async () => {
    try {
      const next = await api.briefing()
      if (!ok()) return
      setAnswer((shown) => latest(shown, next))
      setFailed(unloaded(next) && !underWay(next.latest_sweep))
    } catch {
      if (ok()) setFailed(true)
    }
  }, [api, ok])
  useEffect(() => void load(), [load])

  const waiting = stillWaiting(asked, answer?.latest_sweep)
  useEffect(() => {
    if (!waiting) return
    const timer = setInterval(() => void load(), every)
    return () => clearInterval(timer)
  }, [waiting, load, every])

  const view = useMemo(() => (answer ? viewOf(answer, asked) : null), [answer, asked])
  const readAgain = async () => {
    if (asking || view?.busy) return
    setAsking(true)
    setProblem(null)
    try {
      const { sweep } = await api.readBusiness()
      if (ok()) setAsked(sweep)
    } catch (err) {
      if (ok()) setProblem(readProblem((err as { status?: number }).status ?? null, err instanceof Error ? err.message : ""))
    } finally {
      if (ok()) setAsking(false)
      void load()
    }
  }
  return { view, failed, asking, problem, load, readAgain }
}
