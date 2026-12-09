"use client"

import { useEffect, useMemo, useRef, useState } from "react"
import useSWR from "swr"
import { toast } from "@/components/agents/overlays/toast"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { fetcher } from "@/lib/fetcher"
import { savePlaySetup, type PlayInstallation, type PlayInstallationResponse, type PlayOperatingMode } from "@/lib/play-run-handoff"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { CheckCircle2, ShieldCheck } from "lucide-react"

type Mode = PlayOperatingMode
type Readiness = { observe_ready?: boolean; recommend_ready?: boolean; act_with_approval_ready?: boolean; act_within_policy_ready?: boolean }
type Goal = { id: string; objective: string; status?: string }

const modes: Array<{ value: Mode; title: string; description: string; readiness: keyof Readiness }> = [
  { value: "OBSERVE", title: "Observe", description: "Find opportunities and risks without recommending or taking action.", readiness: "observe_ready" },
  { value: "RECOMMEND", title: "Recommend", description: "Analyze what is happening and recommend the next best action.", readiness: "recommend_ready" },
  { value: "ACT WITH APPROVAL", title: "Act with approval", description: "Prepare consequential actions, then require a person to approve them.", readiness: "act_with_approval_ready" },
  { value: "ACT WITHIN POLICY", title: "Act within policy", description: "Execute automatically only inside configured policies and guardrails.", readiness: "act_within_policy_ready" },
]

export function PlaySetup({ playKey, playVersion, readiness, installation, scope, workspaceKey, onSaved, onSavingChange }: {
  playKey: string; playVersion: string; readiness: Readiness; installation: PlayInstallation | null
  scope: RequestWorkspaceScope; workspaceKey: string; onSaved: (saved: PlayInstallationResponse) => Promise<void>
  onSavingChange: (saving: boolean) => void
}) {
  const { data: goalsData, error: goalsError } = useSWR<{ goals: Goal[] }>(
    ["/api/goals", workspaceKey] as const,
    ([url]: readonly [string, string]) => fetcher(url, { workspaceScope: scope }),
    { keepPreviousData: false },
  )
  const saveLock = useRef(false)
  const [selectedMode, setSelectedMode] = useState<Mode>("OBSERVE")
  const [goalId, setGoalId] = useState("")
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!installation) return
    setSelectedMode(installation.operatingMode)
    setGoalId(installation.goalId ?? "")
  }, [installation])

  const availableModes = useMemo(() => new Set(modes.filter((item) => Boolean(readiness[item.readiness])).map((item) => item.value)), [readiness])
  const dirty = installation ? installation.operatingMode !== selectedMode || (installation.goalId ?? "") !== goalId : true

  async function save() {
    if (saveLock.current || !scope.isCurrent?.() || !availableModes.has(selectedMode)) return
    saveLock.current = true
    onSavingChange(true)
    try {
      setSaving(true)
      const saved = await savePlaySetup(playKey, { playVersion, operatingMode: selectedMode, goalId: goalId || null }, scope)
      if (!scope.isCurrent?.()) return
      await onSaved(saved)
      if (scope.isCurrent?.()) toast.success("Play setup saved")
    } catch (error) {
      if (scope.isCurrent?.()) toast.error(error instanceof Error ? error.message : "Could not save Play setup")
    } finally {
      saveLock.current = false
      if (scope.isCurrent?.()) {
        setSaving(false)
        onSavingChange(false)
      }
    }
  }

  return (
    <section className="rounded-[12px] border border-divide bg-[color:var(--g-surface-1)] p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold">Operating mode</h2>
          <p className="mt-1 text-xs leading-5 text-muted-foreground">Authority increases only when the required data, workflows, approvals, and policy controls are ready.</p>
        </div>
        {installation ? <Badge variant="outline" className="shrink-0"><CheckCircle2 className="mr-1 size-3 text-[color:var(--g-emerald)]" />Configured</Badge> : null}
      </div>

      <div className="mt-4 grid gap-2">
        {modes.map((item) => {
          const enabled = availableModes.has(item.value)
          const selected = selectedMode === item.value
          return (
            <button
              key={item.value}
              type="button"
              disabled={!enabled}
              aria-pressed={selected}
              aria-label={`${item.title}${enabled ? "" : " — complete readiness requirements first"}`}
              onClick={() => setSelectedMode(item.value)}
              className={`rounded-[10px] border px-3 py-2.5 text-left transition-colors ${selected ? "border-[color:var(--g-brand-border)] bg-[color:var(--g-brand-surface)]" : "border-divide"} ${enabled ? "hover:bg-[color:var(--g-surface-2)]" : "cursor-not-allowed opacity-45"}`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-2 text-sm font-medium">
                  <span aria-hidden className={`size-3 rounded-full border-2 ${selected ? "border-[color:var(--g-emerald)] bg-[color:var(--g-emerald)] shadow-[inset_0_0_0_2px_var(--g-surface-1)]" : "border-[color:var(--g-border-default)]"}`} />
                  {item.title}
                </span>
                {item.value.includes("ACT") ? <ShieldCheck className="size-4 text-muted-foreground" /> : null}
              </div>
              <p className="mt-1 pl-5 text-xs leading-5 text-muted-foreground">{item.description}</p>
              {!enabled ? <p className="mt-1 pl-5 text-xs font-medium text-warning">Complete readiness requirements first</p> : null}
            </button>
          )
        })}
      </div>

      <div className="mt-4 border-t border-divide pt-4">
        <label htmlFor="play-goal" className="text-sm font-medium">Goal</label>
        <p className="mt-1 text-xs text-muted-foreground">Optional. Link this Play to the business objective it is intended to improve.</p>
        <select id="play-goal" value={goalId} onChange={(event) => setGoalId(event.target.value)} disabled={Boolean(goalsError)} className="mt-3 h-11 w-full rounded-md border border-input bg-background px-3 text-sm">
          <option value="">No linked goal</option>
          {(goalsError ? [] : goalsData?.goals ?? []).filter((goal) => goal.status !== "cancelled").map((goal) => <option key={goal.id} value={goal.id}>{goal.objective}</option>)}
        </select>
      </div>

      <div className="mt-4 flex items-center justify-between gap-3 border-t border-divide pt-4">
        <p className="text-xs text-muted-foreground">{dirty ? "Unsaved setup changes" : "Setup saved"}</p>
        <Button onClick={save} disabled={saving || !dirty || !availableModes.has(selectedMode)}>{saving ? "Saving…" : "Save setup"}</Button>
      </div>
    </section>
  )
}
