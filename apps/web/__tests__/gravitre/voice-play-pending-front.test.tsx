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
