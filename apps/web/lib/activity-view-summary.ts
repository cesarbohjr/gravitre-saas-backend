type ActivitySummaryRow = {
  status?: string
  lifecycleState?: string
  sections?: { verification?: { verified?: boolean; confidence?: string; method?: string }; approval?: { status?: string } }
}

type Verification = { verified?: boolean | null; confidence?: string | null; method?: string | null }

/** The run left a summary or a link. That says it finished, not that the change was read back from the app. */
export function reportedOnly(v?: Verification | null): boolean {
  return v?.method === "module_a_verified_output"
}

/** Verified only when the source of record was checked. */
export function isVerified(v?: Verification | null): boolean {
  if (!v || reportedOnly(v) || v.confidence === "accepted_unproven") return false
  return v.verified === true || (v.verified == null && v.confidence === "verified")
}

/** Counts only rows currently loaded, and never equates successful execution with verification. */
export function summarizeActivityView(rows: ActivitySummaryRow[]) {
  let running = 0
  let approval = 0
  let completed = 0
  let verified = 0
  for (const row of rows) {
    const status = (row.status ?? "").toLowerCase()
    const lifecycle = (row.lifecycleState ?? "").toLowerCase()
    if (["running", "processing", "executing"].includes(status)) running++
    if (["awaiting_approval", "waiting_approval", "pending_approval", "needs_approval"].includes(status) || row.sections?.approval?.status === "pending") approval++
    if (["completed", "succeeded", "success"].includes(status)) completed++
    const check = row.sections?.verification
    // Without a recorded check, the stage is all there is to go on.
    if (isVerified(check) || (!check && (status === "verified" || lifecycle === "verified"))) verified++
  }
  return { running, approval, completed, verified }
}
