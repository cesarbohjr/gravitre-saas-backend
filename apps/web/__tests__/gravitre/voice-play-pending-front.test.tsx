import { readFileSync } from "node:fs"
import React from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { BusinessOutcomeView, type BusinessOutcomeDto } from "@/components/gravitre/business-outcome/business-outcome-view"

const evidencePath = process.env.GRAVITRE_PLAY_PCM_EVIDENCE

describe.runIf(Boolean(evidencePath))("Voice Play pending outcome consumed by Front", () => {
  it("renders one canonical Play run as pending approval and never verified", () => {
    const evidence = JSON.parse(readFileSync(evidencePath!, "utf8")) as {
      schema: string; sourceSha: string; pendingOutcome: BusinessOutcomeDto
      approvalVotes: number; businessOutcome: string; playReservations: number
    }
    expect(process.env.GRAVITRE_JOINED_SOURCE_SHA).toMatch(/^[a-f0-9]{40}$/)
    expect(evidence.schema).toBe("gravitre.voice-play-pending.v1")
    expect(evidence.sourceSha).toBe(process.env.GRAVITRE_JOINED_SOURCE_SHA)
    expect(evidence.approvalVotes).toBe(0)
    expect(evidence.playReservations).toBe(1)
    expect(evidence.businessOutcome).toBe("NOT_MEASURED")
    const outcome = evidence.pendingOutcome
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
