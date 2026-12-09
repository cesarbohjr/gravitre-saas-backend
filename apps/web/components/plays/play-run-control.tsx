"use client"

import { useEffect, useRef, useState } from "react"
import { toast } from "@/components/agents/overlays/toast"
import { Button } from "@/components/ui/button"
import Link from "next/link"
import { PlayRequestRejected, startPlayWithApproval, type PlayInstallation } from "@/lib/play-run-handoff"
import type { RequestWorkspaceScope } from "@/lib/request-workspace-scope"
import { Play, ShieldCheck } from "lucide-react"
import { clearPlayStartHold, PLAY_START_SAFEGUARD_NOT_SAVED, readPlayStartHold, writePlayStartHold } from "@/lib/plays/play-start-hold"

type Readiness = { act_with_approval_ready?: boolean; act_within_policy_ready?: boolean }

export function PlayRunControl({ playKey, workspaceKey, installation, readiness, scope, setupBusy, canStart }: { playKey: string; workspaceKey: string; installation: PlayInstallation | null; readiness: Readiness; scope: RequestWorkspaceScope; setupBusy: boolean; canStart: () => boolean }) {
  const [running, setRunning] = useState(false)
  const [lastRun, setLastRun] = useState<Awaited<ReturnType<typeof startPlayWithApproval>>>(null)
  const runLock = useRef(false)
  const installationId = installation?.id ?? null
  // An unconfirmed start is remembered in this browser per user, workspace and installation, so a
  // reload or another tab can't start the same Play twice. Only Core's answer or the person clears it.
  const [unconfirmed, setUnconfirmed] = useState(() => Boolean(installationId && readPlayStartHold(workspaceKey, playKey, installationId)))
  const [notStarted, setNotStarted] = useState<string | null>(null)
  const notStartedRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    setUnconfirmed(Boolean(installationId && readPlayStartHold(workspaceKey, playKey, installationId)))
    const onStorage = () => setUnconfirmed(Boolean(installationId && readPlayStartHold(workspaceKey, playKey, installationId)))
    window.addEventListener("storage", onStorage)
    return () => window.removeEventListener("storage", onStorage)
  }, [workspaceKey, playKey, installationId])
  useEffect(() => { if (notStarted) notStartedRef.current?.focus() }, [notStarted])
  const canActWithApproval = installation?.operatingMode === "ACT WITH APPROVAL" && Boolean(readiness.act_with_approval_ready)
  const canRun = Boolean(!setupBusy && installation?.id && installation.status === "ready" && canActWithApproval)
  const disabledReason = setupBusy ? "Wait for Play setup to finish saving." : !installation?.id
    ? "Save Play setup before running it."
    : installation.status !== "ready"
      ? "Play setup is not marked ready."
      : !readiness.act_with_approval_ready
        ? "This Play is not ready to act with approval."
        : installation.operatingMode !== "ACT WITH APPROVAL"
          ? "Choose Act with approval and save setup before running."
          : ""

  async function runPlay() {
    if (!installation || !canRun || !canStart() || unconfirmed || runLock.current || !scope.isCurrent?.()) return
    setNotStarted(null)
    if (!writePlayStartHold(workspaceKey, playKey, installation.id)) {
      setNotStarted(PLAY_START_SAFEGUARD_NOT_SAVED)
      return
    }
    runLock.current = true
    try {
      setRunning(true)
      setLastRun(null)
      const result = await startPlayWithApproval(playKey, installation.id, scope)
      if (!scope.isCurrent?.()) return
      if (!result) {
        // An acknowledged but unrecognizable receipt may still have started a run.
        // Do not invite a duplicate submission.
        setUnconfirmed(true)
        return
      }
      clearPlayStartHold(workspaceKey, playKey, installation.id)
      setLastRun(result)
      toast.success(result.status === "awaiting_approval" ? "Play started and is awaiting approval" : "Play started")
    } catch (error) {
      if (!scope.isCurrent?.()) return
      if (error instanceof PlayRequestRejected) {
        // Core refused the start outright, so no run was created.
        clearPlayStartHold(workspaceKey, playKey, installation.id)
        toast.error(error.message)
      } else setUnconfirmed(true)
    } finally {
      runLock.current = false
      if (scope.isCurrent?.()) setRunning(false)
    }
  }

  const note = (text: string) => (
    <div className="flex items-start gap-3 rounded-[12px] border border-divide bg-[color:var(--g-surface-1)] p-4">
      <ShieldCheck className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
      <p className="text-[13px] leading-5 text-muted-foreground">{text}</p>
    </div>
  )
  if (!installation) return note("Save Play setup before running it.")
  if (installation.operatingMode === "OBSERVE" || installation.operatingMode === "RECOMMEND") {
    return note("This operating mode does not take external action. Action execution is available only after you explicitly choose an action mode.")
  }
  if (installation.operatingMode === "ACT WITHIN POLICY") {
    return note("Act within policy stays locked until effective runtime action authorization can be proven for this Play.")
  }

  return (
    <div className="rounded-[12px] border border-divide bg-[color:var(--g-surface-1)] p-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-[15px] font-semibold"><ShieldCheck className="size-4 text-[color:var(--g-emerald)]" />Run with approval</div>
          <p className="mt-1 max-w-xl text-xs leading-5 text-muted-foreground">Starts the workflows linked to this Play. Consequential actions remain in Gravitre&apos;s existing approval queue and cannot execute until approved.</p>
        </div>
        <Button onClick={runPlay} disabled={!canRun || running || unconfirmed} aria-describedby={!canRun ? "play-run-disabled-reason" : undefined}>
          <Play className="size-4" />{running ? "Starting…" : "Run play"}
        </Button>
      </div>
      {!canRun ? <p id="play-run-disabled-reason" className="mt-3 text-xs text-muted-foreground">{disabledReason}</p> : null}
      {notStarted ? <p ref={notStartedRef} tabIndex={-1} role="status" className="mt-3 text-xs text-foreground outline-none">{notStarted}</p> : null}
      {unconfirmed ? <div role="alert" className="mt-3 space-y-2 text-xs text-muted-foreground">
        <p>The Play start could not be confirmed. <Link className="underline" href="/activity">Check activity</Link> before trying again.</p>
        <Button variant="outline" size="sm" onClick={() => { if (installationId) clearPlayStartHold(workspaceKey, playKey, installationId); setUnconfirmed(false) }}>
          I checked activity, allow starting again
        </Button>
      </div> : null}
      {lastRun ? <div className="mt-3 space-y-2 border-t border-divide pt-3 text-xs text-muted-foreground" aria-live="polite">
        <p>Play run {lastRun.id.slice(0, 8)} · {lastRun.status.replaceAll("_", " ")}</p>
        {lastRun.approvals.length > 0 ? <ul className="space-y-2" aria-label="Workflow runs awaiting approval">
          {lastRun.approvals.map(({ id, href }) => <li key={id}><Link href={href} className="font-medium underline">Review workflow approval · {id.slice(0, 8)}</Link></li>)}
        </ul> : null}
      </div> : null}
    </div>
  )
}
