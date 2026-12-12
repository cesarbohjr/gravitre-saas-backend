import { readFileSync } from "node:fs"
import { join } from "node:path"
import { expect, it } from "vitest"

// Read as text: importing next.config.mjs pulls in the bundle analyzer and build-time env.
const config = readFileSync(join(__dirname, "../../next.config.mjs"), "utf8")
const frameSrc = config.match(/"frame-src ([^"]+)"/)?.[1].split(" ") ?? []

it("frames Nango's hosted Connect UI by its exact origin only (Freshservice API key entry)", () => {
  expect(frameSrc).toContain("https://connect.nango.dev")
  expect(frameSrc.filter((origin) => origin.includes("nango"))).toEqual(["https://connect.nango.dev"])
  expect(frameSrc).not.toContain("https:")
  expect(frameSrc).not.toContain("*")
})
