import { readFileSync } from "node:fs"
import { join } from "node:path"
import { expect, it } from "vitest"

/** The message box has one shape on every screen: a surface sets its two sizes, and nothing else about it. */
const apps = join(__dirname, "..", "..", "..")
const SHEETS = ["web/app/ai-chat.css", "desktop/src/styles.css", "mobile/src/styles.css", "extension/ui.css"]

it("the send button is round, and the box follows its curve at an equal distance", () => {
  const css = readFileSync(join(apps, SHEETS[0]), "utf8")
  expect(css).toMatch(/\.gc-cmp, \.gc-ask \{[^}]*border-radius: calc\(var\(--go\) \/ 2 \+ var\(--gap\)\);[^}]*padding: var\(--gap\);/)
  expect(css).toMatch(/\.gc-go \{ width: var\(--go, 36px\); height: var\(--go, 36px\); padding: 0; border-radius: 50%;/)
})

it.each(SHEETS)("%s doesn't give it another shape", (file) => {
  const rules = [...readFileSync(join(apps, file), "utf8").matchAll(/([^{}]+)\{([^{}]*)\}/g)]
  const odd = rules
    .filter(([, selector]) => selector.split(",").some((s) => /\.gc-(cmp|ask|go)(\[[^\]]*\])?$/.test(s.trim())))
    .filter(([, , body]) => /(?:^|[\s;])(?:border-radius|width|height|padding)\s*:/.test(body))
    .map(([, selector]) => selector.trim())
  expect(odd).toHaveLength(file === SHEETS[0] ? 2 : 0)
})
