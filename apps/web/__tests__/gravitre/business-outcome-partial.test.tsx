import React from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { BusinessOutcomeView } from "@/components/gravitre/business-outcome/business-outcome-view"

describe("partially successful business outcomes", () => {
  it.each(["chat", "timeline", "export"] as const)(
    "does not promote verified partial evidence to overall success in %s",
    (density) => {
      const html = renderToStaticMarkup(
        <BusinessOutcomeView
          density={density}
          outcome={{
            id: "run-partial",
            status: "partial_success",
            sections: { verification: { verified: true, confidence: "verified" } },
          }}
        />,
      )
      expect(html).toContain('data-outcome-state="partial"')
      expect(html).toContain("Partial success")
      expect(html).toContain("Available evidence does not verify the whole run.")
      expect(html).not.toContain('data-outcome-state="verified"')
      expect(html).not.toContain(">Verified<")
    },
  )

  it("retains actual fully verified completion and does not mask a review flag", () => {
    const completed = renderToStaticMarkup(
      <BusinessOutcomeView
        outcome={{
          id: "run-completed",
          status: "completed",
          sections: { verification: { confidence: "verified" } },
        }}
      />,
    )
    const flagged = renderToStaticMarkup(
      <BusinessOutcomeView
        outcome={{
          id: "run-flagged",
          status: "partial_success",
          sections: { verification: { confidence: "verified", reviewState: "flagged_for_review" } },
        }}
      />,
    )
    expect(completed).toContain('data-outcome-state="verified"')
    expect(flagged).toContain('data-outcome-state="flagged"')
  })
})
