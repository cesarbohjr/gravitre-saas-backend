"use client"

import { Suspense, useMemo, useState } from "react"
import { motion } from "framer-motion"
import { useSearchParams, useRouter } from "next/navigation"
import useSWR from "swr"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { Card } from "@/components/ui/card"
import { Icon } from "@/lib/icons"
import { liteApi } from "@/lib/api"
import { useAuth } from "@/lib/auth-context"
import { toast } from "@/components/agents/overlays/toast"
import { cn } from "@/lib/utils"
import { LitePageShell } from "@/components/gravitre/lite-page-shell"

function LiteAssignContent() {
  const { user, loading } = useAuth()
  const router = useRouter()
  const params = useSearchParams()
  const [workflowId, setWorkflowId] = useState(params.get("workflowId") || "")
  const [notes, setNotes] = useState(params.get("task") || "")
  const [inputsRaw, setInputsRaw] = useState("{}")
  const [submitting, setSubmitting] = useState(false)

  const { data, isLoading } = useSWR(
    user ? ["lite-workflows", user.id] : null,
    () => liteApi.getAvailableWorkflows(),
    { revalidateOnFocus: false },
  )

  const selectedWorkflow = useMemo(
    () => data?.workflows.find((w) => w.id === workflowId),
    [data?.workflows, workflowId],
  )

  const handleSubmit = async () => {
    if (!workflowId) {
      toast.error("Select a workflow")
      return
    }
    let inputs: Record<string, unknown> = {}
    try {
      inputs = inputsRaw.trim() ? JSON.parse(inputsRaw) : {}
    } catch {
      toast.error("The extra details aren’t valid JSON. Nothing was sent.")
      return
    }
    setSubmitting(true)
    try {
      const started: { task_id: string; approval_required?: boolean } = await liteApi.assignWork(workflowId, inputs, notes || undefined)
      toast.success(started.approval_required ? "Sent for approval. Nothing runs until someone approves it." : "Task started")
      router.push("/lite/tasks")
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Failed to assign task")
    } finally {
      setSubmitting(false)
    }
  }

  if (!loading && !isLoading && !user) {
    return (
      <LitePageShell title="Assign work" description="Sign in to continue." art="ws-assignments-to-workflow">
        <p className="text-sm text-muted-foreground">Sign in required.</p>
      </LitePageShell>
    )
  }

  return (
    <LitePageShell
      title="Assign work"
      description="Pick a workflow to run."
      art="ws-assignments-to-workflow"
      loading={loading || isLoading}
      loadingLabel="Loading workflows"
    >
      <Card className="space-y-4 p-4">
        <div role="group" aria-labelledby="lite-assign-workflow-label">
          <p id="lite-assign-workflow-label" className="mb-2 text-sm font-medium">Workflow</p>
          <div className="grid gap-2">
            {(data?.workflows ?? []).map((workflow, index) => (
              <motion.button
                key={workflow.id}
                type="button"
                aria-pressed={workflowId === workflow.id}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: Math.min(index, 8) * 0.04, type: "spring", stiffness: 380, damping: 30 }}
                whileHover={{ y: -2 }}
                whileTap={{ scale: 0.99 }}
                className={cn(
                  "relative rounded-lg border p-3 text-left transition-colors",
                  workflowId === workflow.id
                    ? "border-primary bg-primary/5"
                    : "border-border hover:border-primary/40",
                )}
                onClick={() => setWorkflowId(workflow.id)}
              >
                {workflowId === workflow.id && (
                  <motion.span
                    layoutId="lite-assign-selected"
                    className="pointer-events-none absolute inset-0 rounded-lg ring-2 ring-primary/50"
                    transition={{ type: "spring", stiffness: 500, damping: 38 }}
                  />
                )}
                <p className="font-medium">{workflow.name}</p>
                <p className="text-xs text-muted-foreground">
                  {workflow.description}
                </p>
              </motion.button>
            ))}
          </div>
        </div>

        <div>
          <label htmlFor="lite-assign-notes" className="mb-2 block text-sm font-medium">
            Notes for your team
          </label>
          <Textarea
            id="lite-assign-notes"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="What should they focus on? Any deadlines or exceptions?"
          />
        </div>

        <details open={Boolean(selectedWorkflow?.required_inputs?.length)}>
          <summary className="cursor-pointer text-sm font-medium">Extra details</summary>
          <label htmlFor="lite-assign-inputs" className="mb-2 mt-3 block text-sm font-medium">
            Details <span className="font-normal text-muted-foreground">(optional, JSON)</span>
          </label>
          <Input
            id="lite-assign-inputs"
            value={inputsRaw}
            onChange={(e) => setInputsRaw(e.target.value)}
            className="font-mono"
            aria-describedby="lite-assign-inputs-hint"
          />
          <p id="lite-assign-inputs-hint" className="mt-2 text-xs text-muted-foreground">
            {selectedWorkflow?.required_inputs?.length
              ? `This workflow needs: ${selectedWorkflow.required_inputs.join(", ")}.`
              : "Leave this as it is if the workflow needs nothing extra."}
          </p>
        </details>

        <Button onClick={handleSubmit} disabled={submitting} className="gap-2">
          {submitting ? (
            <Icon name="spinner" size="sm" className="animate-spin" />
          ) : (
            <Icon name="play" size="sm" />
          )}
          {submitting ? "Assigning…" : "Assign task"}
        </Button>
      </Card>
    </LitePageShell>
  )
}

export default function LiteAssignPage() {
  return (
    <Suspense
      fallback={
        <LitePageShell title="Assign work" art="ws-assignments-to-workflow" loading loadingLabel="Loading">
          <span className="sr-only">Loading</span>
        </LitePageShell>
      }
    >
      <LiteAssignContent />
    </Suspense>
  )
}
