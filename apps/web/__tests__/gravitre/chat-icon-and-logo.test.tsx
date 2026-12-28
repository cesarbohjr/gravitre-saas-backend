import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"

import { HubHeroArt } from "@/components/connectors/redesign/art"
import { SourcesArt } from "@/components/agents/art/agents-art"

const web = join(__dirname, "../..")
const read = (path: string) => readFileSync(join(web, path), "utf8")

describe("chat icon and Gravitre logo", () => {
  it("shows the chat icon on the closed chat button, and the logo only in the open window", () => {
    expect(read("components/gravitre/ai-helper.tsx")).toContain("<NucleoChat")
    expect(read("components/gravitre/ai-helper.tsx")).not.toMatch(/GravitreMark|GravitreOrb/)
    expect(read("components/gravitre/ai-floating-workspace.tsx")).toContain("<GravitreMark")
    expect(read("components/gravitre/ai-mobile-sheet.tsx")).toContain("<GravitreMark")
  })

  it("draws the logo with two bars inside artwork", () => {
    for (const art of [<HubHeroArt key="h" tiles={["ok", "empty", "empty"]} />, <SourcesArt key="s" broken={0} />]) {
      const bars = renderToStaticMarkup(art).match(/<g[^>]*data-gravitre-bars[^>]*>(.*?)<\/g>/)?.[1] ?? ""
      expect(bars.match(/<path/g)).toHaveLength(2)
    }
  })

  it("has no three-bar logo left in saved artwork or components", () => {
    const files = [
      ...readdirSync(join(web, "public/illustrations")).filter((f) => f.endsWith(".svg")).map((f) => `public/illustrations/${f}`),
      "components/connectors/redesign/art.tsx",
      "components/dashboard/art/dashboard-art.tsx",
      "components/agents/art/agents-art.tsx",
    ]
    for (const file of files) expect(read(file), file).not.toMatch(/M7 0h23l-4 6H3z|x="182" y="129" width="28" height="7"/)
  })
})
