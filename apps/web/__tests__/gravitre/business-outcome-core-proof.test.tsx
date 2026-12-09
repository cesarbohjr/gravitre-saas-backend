import { readFileSync } from "node:fs"
import React from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { BusinessOutcomeView, type BusinessOutcomeDto } from "@/components/gravitre/business-outcome/business-outcome-view"

const evidencePath = process.env.GRAVITRE_JOINED_WEB_EVIDENCE

describe.runIf(Boolean(evidencePath))("provider-free Core outcome consumed by Front", () => {
  it("shows the same run as unverified before approval and verified only after Core readback", () => {
    const evidence = JSON.parse(readFileSync(evidencePath!, "utf8")) as {
      source_sha: string
      pending: BusinessOutcomeDto
      completed: BusinessOutcomeDto
    }
    expect(process.env.GRAVITRE_JOINED_SOURCE_SHA).toMatch(/^[a-f0-9]{40}$/)
    expect(evidence.source_sha).toBe(process.env.GRAVITRE_JOINED_SOURCE_SHA)
    expect(evidence.pending.id).toBe(evidence.completed.id)
    expect(evidence.pending.status).toBe("pending_approval")
    expect(evidence.completed.status).toBe("completed")
    expect(evidence.completed.sections?.verification?.method).toBe("core_step_readback")
    const pending = renderToStaticMarkup(<BusinessOutcomeView outcome={evidence.pending} density="timeline" />)
    const completed = renderToStaticMarkup(<BusinessOutcomeView outcome={evidence.completed} density="timeline" />)
    expect(pending).toContain('data-outcome-state="unproven"')
    expect(pending).not.toContain('data-outcome-state="verified"')
    expect(completed).toContain('data-outcome-state="verified"')
    expect(completed).toContain('>Verified<')
  })
})
