import React from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { BusinessOutcomeView } from "@/components/gravitre/business-outcome/business-outcome-view"

describe("independent outcome verification lifecycle", () => {
  it.each([
    ["verifying", "verifying", "Verification in progress"],
    ["verification_inconclusive", "inconclusive", "Verification inconclusive"],
  ] as const)("renders %s without accepting contradictory positive proof", (status, state, label) => {
    const html = renderToStaticMarkup(
      <BusinessOutcomeView
        density="timeline"
        outcome={{
          id: "same-run",
          status,
          sections: {
            verification: {
              verified: true,
              confidence: "verified",
              method: "obsolete-positive-method",
              detail: "Obsolete success summary.",
            },
          },
        }}
      />,
    )
    expect(html).toContain(`data-outcome-state="${state}"`)
    expect(html).toContain(label)
    expect(html).not.toContain(">Verified<")
    expect(html).not.toContain("Obsolete success summary.")
    expect(html).not.toContain("obsolete-positive-method")
  })

  it("still shows honest inconclusive details and independently verified completion", () => {
    const unresolved = renderToStaticMarkup(
      <BusinessOutcomeView
        outcome={{
          id: "same-run",
          status: "verification_inconclusive",
          sections: { verification: { verified: false, detail: "Readback timed out." } },
        }}
      />,
    )
    const verified = renderToStaticMarkup(
      <BusinessOutcomeView
        outcome={{
          id: "same-run",
          status: "completed",
          sections: { verification: { verified: true, method: "source readback" } },
        }}
      />,
    )
    expect(unresolved).toContain("Readback timed out.")
    expect(verified).toContain('data-outcome-state="verified"')
    expect(verified).toContain("source readback")
  })
})
