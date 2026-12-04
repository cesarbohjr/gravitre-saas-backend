import { readFileSync } from "node:fs"
import React from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { BusinessOutcomeView, type BusinessOutcomeDto } from "@/components/gravitre/business-outcome/business-outcome-view"

const evidencePath = process.env.GRAVITRE_VOICE_FRONT_EVIDENCE

describe.runIf(Boolean(evidencePath))("Voice-originated Core outcome consumed by Front", () => {
  it("renders the same actual run as verified only after independent Core readback", () => {
    const evidence = JSON.parse(readFileSync(evidencePath!, "utf8")) as {
      sourceSha: string
      providerMode: string
      nexusAdmission: string
      voiceIngress: string
      voiceAuth?: { route: string; acceptedSessions: number; deniedBeforePipeline: string[]; membership: string }
      pending: BusinessOutcomeDto
      completed: BusinessOutcomeDto
    }
    expect(process.env.GRAVITRE_VOICE_FRONT_SOURCE_SHA).toMatch(/^[a-f0-9]{40}$/)
    expect(evidence.sourceSha).toBe(process.env.GRAVITRE_VOICE_FRONT_SOURCE_SHA)
    expect(evidence.providerMode).toBe("synthetic")
    expect(evidence.nexusAdmission).toBe("rejected_no_governed_measurement")
    expect(evidence.voiceIngress).toBe(process.env.GRAVITRE_VOICE_FRONT_EXPECTED_INGRESS ?? "pcm_websocket")
    if (evidence.voiceIngress === "chromium_pcm" || evidence.voiceIngress === "pcm_websocket") {
      expect(evidence.voiceAuth).toEqual({
        route: "pipecat_voice_ws", acceptedSessions: 1,
        deniedBeforePipeline: ["missing_token", "invalid_token", "expired_token", "wrong_org"],
        membership: "disposable_postgresql",
      })
    }
    expect(evidence.pending.id).toMatch(/^[a-f0-9-]{36}$/)
    expect(evidence.pending.id).toBe(evidence.completed.id)
    expect(evidence.pending.status).toBe("verifying")
    expect(evidence.pending.sections?.verification?.verified).not.toBe(true)
    expect(evidence.completed.status).toBe("completed")
    expect(evidence.completed.sections?.verification?.verified).toBe(true)

    const before = renderToStaticMarkup(<BusinessOutcomeView outcome={evidence.pending} density="timeline" />)
    const after = renderToStaticMarkup(<BusinessOutcomeView outcome={evidence.completed} density="timeline" />)
    expect(before).toMatch(/data-outcome-state="(unproven|accepted)"/)
    expect(before).not.toContain('data-outcome-state="verified"')
    expect(after).toContain('data-outcome-state="verified"')
    expect(after).toContain(">Verified<")
  })
})
