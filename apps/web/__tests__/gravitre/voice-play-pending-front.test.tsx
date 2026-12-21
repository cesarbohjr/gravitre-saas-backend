import { readFileSync } from "node:fs"
import React from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { BusinessOutcomeView, type BusinessOutcomeDto } from "@/components/gravitre/business-outcome/business-outcome-view"

const evidencePath = process.env.GRAVITRE_PLAY_PCM_EVIDENCE
// Both render checks must inspect the same pending capture when supplied together.
type PendingReport = {
  schema: string; sourceSha: string; pendingOutcome: BusinessOutcomeDto
  approvalVotes: number; businessOutcome: string; playReservations: number
}
const pendingReport: PendingReport | undefined = evidencePath
  ? JSON.parse(readFileSync(evidencePath, "utf8"))
  : undefined

type PlayIdentity = { sourceSha?: string; runId?: string }

function checkPlayIdentity(expected: string | undefined, report: PlayIdentity, prior?: PlayIdentity) {
  if (
    !expected || !/^[a-f0-9]{40}$/.test(expected) ||
    report.sourceSha !== expected || (prior && prior.sourceSha !== expected)
  ) {
    throw new Error("Voice Play source does not match the joined build")
  }
  if (
    typeof report.runId !== "string" || !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(report.runId) ||
    (prior && prior.runId !== report.runId)
  ) {
    throw new Error("Voice Play run is absent, invalid or different across captures")
  }
}

describe.runIf(Boolean(evidencePath))("Voice Play pending outcome consumed by Front", () => {
  it("renders one canonical Play run as pending approval and never verified", () => {
    const evidence = pendingReport!
    expect(process.env.GRAVITRE_JOINED_SOURCE_SHA).toMatch(/^[a-f0-9]{40}$/)
    expect(evidence.schema).toBe("gravitre.voice-play-pending.v1")
    expect(evidence.sourceSha).toBe(process.env.GRAVITRE_JOINED_SOURCE_SHA)
    expect(evidence.approvalVotes).toBe(0)
    expect(evidence.playReservations).toBe(1)
    expect(evidence.businessOutcome).toBe("NOT_MEASURED")
    const outcome = evidence.pendingOutcome
    checkPlayIdentity(process.env.GRAVITRE_JOINED_SOURCE_SHA, { sourceSha: evidence.sourceSha, runId: outcome.id })
    expect(outcome.id).toMatch(/^[a-f0-9-]{36}$/)
    expect(outcome.status).toBe("pending_approval")
    expect(outcome.sections?.verification?.verified).not.toBe(true)
    const html = renderToStaticMarkup(<BusinessOutcomeView outcome={outcome} density="timeline" />)
    expect(html).toContain(`data-business-outcome-id="${outcome.id}"`)
    expect(html).toContain("pending approval")
    expect(html).not.toContain('data-outcome-state="verified"')
    expect(html).not.toContain(">Verified<")
  })
})

const finalEvidencePath = process.env.GRAVITRE_VOICE_PLAY_FINAL_EVIDENCE

describe.runIf(Boolean(finalEvidencePath))("Voice Play independently verified outcome consumed by Front", () => {
  it("renders the same Play run as verified only after separate approval and readback", () => {
    const evidence = JSON.parse(readFileSync(finalEvidencePath!, "utf8")) as {
      schema: string; sourceSha: string; pending: BusinessOutcomeDto; completed: BusinessOutcomeDto
      separateApprovalVotes: number; independentReadback: boolean; externalFixtureEffects: number
      nexusAdmission: string
    }
    expect(evidence.sourceSha).toBe(process.env.GRAVITRE_JOINED_SOURCE_SHA)
    expect(evidence.schema).toBe("gravitre.voice-play-verified.v1")
    checkPlayIdentity(
      process.env.GRAVITRE_JOINED_SOURCE_SHA,
      { sourceSha: evidence.sourceSha, runId: evidence.pending.id },
      pendingReport && { sourceSha: pendingReport.sourceSha, runId: pendingReport.pendingOutcome.id },
    )
    expect(evidence.pending.id).toBe(evidence.completed.id)
    expect(evidence.pending.status).toBe("pending_approval")
    expect(evidence.completed.status).toBe("completed")
    expect(evidence.separateApprovalVotes).toBe(1)
    expect(evidence.externalFixtureEffects).toBe(1)
    expect(evidence.independentReadback).toBe(true)
    expect(evidence.nexusAdmission).toBe("rejected_no_governed_measurement")
    const before = renderToStaticMarkup(<BusinessOutcomeView outcome={evidence.pending} density="timeline" />)
    const after = renderToStaticMarkup(<BusinessOutcomeView outcome={evidence.completed} density="timeline" />)
    for (const html of [before, after]) expect(html).toContain(`data-business-outcome-id="${evidence.pending.id}"`)
    expect(before).not.toContain('data-outcome-state="verified"')
    expect(after).toContain('data-outcome-state="verified"')
    expect(after).toContain(">Verified<")
  })
})

// Identity-only controls. No outcome or acceptance evidence is created here.
describe("Voice Play evidence identity", () => {
  const sha = "a".repeat(40)
  const same = { sourceSha: sha, runId: "00000000-0000-4000-8000-000000000001" }

  it("accepts one run on the expected build", () => {
    expect(() => checkPlayIdentity(sha, same, { ...same })).not.toThrow()
  })

  it("refuses different runs even when both reports name the same build", () => {
    const other = { ...same, runId: "00000000-0000-4000-8000-000000000002" }
    expect(() => checkPlayIdentity(sha, same, other)).toThrow(/run/)
  })

  it("refuses a stale source on either side", () => {
    const stale = { ...same, sourceSha: "b".repeat(40) }
    expect(() => checkPlayIdentity(sha, same, stale)).toThrow(/source/)
    expect(() => checkPlayIdentity(sha, stale, same)).toThrow(/source/)
  })

  it("rejects malformed identifiers without accepting a partial match", () => {
    expect(() => checkPlayIdentity(sha, { ...same, runId: "-".repeat(36) })).toThrow(/run/)
    expect(() => checkPlayIdentity("short", { ...same, sourceSha: "short" })).toThrow(/source/)
  })

  it("refuses absent identifiers even for a standalone report", () => {
    expect(() => checkPlayIdentity(undefined, { runId: same.runId })).toThrow(/source/)
    expect(() => checkPlayIdentity(sha, { sourceSha: sha })).toThrow(/run/)
  })
})
