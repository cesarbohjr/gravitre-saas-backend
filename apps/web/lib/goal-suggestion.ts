import { departmentId } from "@/lib/goal-insights"
import type { GoalPrefill } from "@/components/gravitre/goal-workflow-wizard"

/** One suggestion, handed from the briefing to the New goal form in this tab. It can name amounts, so it isn't put in the address. */
const KEY = "gravitre:suggested-goal"

export function suggestGoal(goal: { objective: string; area: string; metric?: string; start?: number; target?: number; briefing?: { id: string; finding: string } }): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(goal))
  } catch {
    // Storage is off: the Goals page still opens, without the text.
  }
}

/** Read once, so going back to Goals later doesn't open the form again. */
export function takeSuggestedGoal(): GoalPrefill | null {
  try {
    const kept = JSON.parse(sessionStorage.getItem(KEY) ?? "null") as { objective?: unknown; area?: string; metric?: string; start?: unknown; target?: unknown; briefing?: { id?: unknown; finding?: unknown } } | null
    sessionStorage.removeItem(KEY)
    if (!kept || typeof kept.objective !== "string") return null
    const number = (value: unknown) => (typeof value === "number" && Number.isFinite(value) ? value : undefined)
    return { start: number(kept.start), target: number(kept.target), objective: kept.objective, department: departmentId(kept.area === "customers" ? "support" : kept.area), metric: kept.metric,
      ...(typeof kept.briefing?.id === "string" && typeof kept.briefing.finding === "string" ? { briefing: { id: kept.briefing.id, finding: kept.briefing.finding } } : {}) }
  } catch {
    return null
  }
}
