"use client"

import { useRef, useState, type FormEvent } from "react"
import { useRouter, useSearchParams } from "next/navigation"
import Link from "next/link"
import { AppShell } from "@/components/gravitre/app-shell"
import { GravitrePageHeader } from "@/components/gravitre/nodus-product"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { workflowsApi } from "@/lib/api"
import { useAuth } from "@/lib/auth-context"
import { isPersistableWorkflowId } from "@/lib/workflows/builder-persistence"
import { TYPE } from "@/lib/design-system"
import { Illustration } from "@/components/gravitre/illustration"

export default function NewWorkflowPage() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const { user, loading } = useAuth()
  const lock = useRef(false)
  const createdId = useRef<string | null>(null)
  const [name, setName] = useState("")
  const [goal, setGoal] = useState("")
  const [description, setDescription] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [savedId, setSavedId] = useState<string | null>(null)
  const suffix = searchParams.toString() ? `?${searchParams.toString()}` : ""

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (lock.current || !user || !name.trim()) return
    lock.current = true
    setBusy(true)
    setError(null)
    try {
      if (!createdId.current) {
        const workflow = await workflowsApi.create({
          name: name.trim(),
          // The builder shows the description as the workflow's goal, and Settings edits it.
          description: [goal.trim(), description.trim()].filter(Boolean).join("\n\n") || undefined,
        })
        if (!workflow.id || !isPersistableWorkflowId(workflow.id)) {
          throw new Error(
            "Couldn't confirm that the workflow was created. Check Workflows before trying again.",
          )
        }
        createdId.current = workflow.id
        setSavedId(workflow.id)
      }
      router.replace(`/workflows/${createdId.current}/builder${suffix}`)
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not create the workflow. Your draft is kept.",
      )
    } finally {
      lock.current = false
      setBusy(false)
    }
  }

  return (
    <AppShell title="New workflow">
      <div
        className="mx-auto max-w-4xl pb-24 [&_[data-slot=button]]:min-h-11"
        data-composition="create"
      >
        <GravitrePageHeader
          eyebrow="Automate"
          title="New workflow"
          description="Name it, then add steps in the builder."
          actions={
            <Button variant="ghost" asChild>
              <Link href="/workflows">Back to workflows</Link>
            </Button>
          }
        />
        <div className="grid gap-8 px-[var(--np-page-pad-sm)] pt-6 sm:px-[var(--np-page-pad)] lg:grid-cols-[minmax(0,1fr)_240px]">
          <form onSubmit={(event) => void create(event)} className="space-y-6">
            <fieldset
              disabled={busy || !user || Boolean(savedId)}
              className="space-y-5 disabled:opacity-70"
            >
              <div className="space-y-2">
                <Label htmlFor="workflow-name">Workflow name</Label>
                <Input
                  id="workflow-name"
                  required
                  maxLength={200}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="Invoice follow-up"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="workflow-goal">
                  Desired outcome <span className="text-muted-foreground">(optional)</span>
                </Label>
                <Textarea
                  id="workflow-goal"
                  value={goal}
                  onChange={(event) => setGoal(event.target.value)}
                  placeholder="What should be true when this workflow finishes?"
                  className="min-h-28"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="workflow-description">
                  Context <span className="text-muted-foreground">(optional)</span>
                </Label>
                <Textarea
                  id="workflow-description"
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                  placeholder="Who is this for, and what should it take into account?"
                />
              </div>
            </fieldset>
            {!user && !loading ? (
              <p role="status" className="text-sm text-muted-foreground">
                Sign in to create a workflow.
              </p>
            ) : null}
            {error ? (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            ) : null}
            {savedId ? (
              <p role="status" className="text-sm text-muted-foreground">
                Workflow created. Add its steps next.
              </p>
            ) : null}
            <Button type="submit" disabled={busy || !user || !name.trim()}>
              {busy
                ? "Creating workflow…"
                : savedId
                  ? "Open saved builder"
                  : "Create & open builder"}
            </Button>
          </form>
          <aside className="space-y-3 border-t border-[color:var(--g-border-subtle)] pt-5 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
            <Illustration name="spot-workflows" width={200} className="hidden lg:block" />
            <p className={TYPE.eyebrow}>Next in the builder</p>
            <ol className="space-y-3 text-sm text-muted-foreground">
              <li>Choose sources and agents.</li>
              <li>Connect steps and approvals.</li>
              <li>Save and do a test run.</li>
            </ol>
            <p className="border-t border-[color:var(--g-border-subtle)] pt-3 text-sm text-muted-foreground">
              Nothing runs until you start it or add a schedule.
            </p>
          </aside>
        </div>
      </div>
    </AppShell>
  )
}
