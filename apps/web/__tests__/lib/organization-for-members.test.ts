import { expect, it } from "vitest"
import { organizationForMembers } from "@/lib/supabase/transforms"

it("leaves out saved report views, which can name their author by email", () => {
  const shown = organizationForMembers({
    id: "o1", logo_url: "x",
    settings: { theme: "dark", intelligenceReports: { views: [{ savedByName: "ada@example.test" }] } },
  })
  expect(shown).toMatchObject({ id: "o1", logoUrl: "x", settings: { theme: "dark" } })
  expect(JSON.stringify(shown)).not.toContain("@")
  expect(organizationForMembers({ id: "o2", settings: null })).toEqual({ id: "o2", settings: null })
})
