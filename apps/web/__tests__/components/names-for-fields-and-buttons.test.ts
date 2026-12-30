import { execSync } from "node:child_process"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"

/** A label beside a field must be tied to it, and a button that shows only an icon must have a name. A placeholder isn't a label. */
const root = join(__dirname, "../..")
const NOT_PRODUCT = /^components\/marketing\/|optimization-insights-panel|upgrade-prompt|metrics\/page/ // demos, unused, and one hidden on purpose
const files = execSync("find app components -name '*.tsx'", { cwd: root, encoding: "utf8" })
  .trim().split("\n").filter((file) => !NOT_PRODUCT.test(file))

export function untied(source: string): string[] {
  const found: string[] = []
  for (const m of source.matchAll(/<(label|Label)\b([^>]*?)>([\s\S]*?)<\/\1>/g)) {
    if (m[2].includes("htmlFor") || /<(input|Input|select|textarea|Textarea|Select|Switch|Checkbox|button|\w*Input)\b|\{children\}/.test(m[3])) continue
    const rest = source.slice(m.index + m[0].length, m.index + m[0].length + 700)
    const field = rest.search(/<(input|Input|textarea|Textarea|select|SelectTrigger|Switch)\b/)
    const next = rest.search(/<(label|Label)\b/)
    if (field < 0 || (next >= 0 && next < field) || rest.slice(field, field + 500).includes("aria-label")) continue
    found.push(m[3].replace(/\s+/g, " ").trim())
  }
  return found
}

export function nameless(source: string): string[] {
  const found: string[] = []
  for (const m of source.matchAll(/<(button|Button)\b((?:[^>=]|=>|=(?!>))*)>([\s\S]*?)<\/\1>/g)) {
    if (/aria-label|title=|sr-only/.test(m[2] + m[3]) || !m[3].includes("<")) continue
    if (!m[3].replace(/<[^>]*?>/g, "").replace(/[\s(){}?:]|null/g, "")) found.push(m[3].replace(/\s+/g, " ").trim())
  }
  return found
}

describe("fields and buttons say what they are", () => {
  it("finds the two faults it looks for", () => {
    expect(untied('<label className="x">Email</label> <input type="email" />')).toEqual(["Email"])
    expect(untied('<label htmlFor="e">Email</label> <input id="e" />')).toEqual([])
    expect(nameless('<button onClick={() => go()}> <X /> </button>')).toHaveLength(1)
    expect(nameless('<button aria-label="Close"> <X /> </button>')).toEqual([])
  })
  it("in every product screen", () => {
    expect(files.length).toBeGreaterThan(300)
    const faults = files.flatMap((file) => {
      const source = readFileSync(join(root, file), "utf8")
      return [...untied(source), ...nameless(source)].map((what) => `${file}: ${what}`)
    })
    expect(faults).toEqual([])
  })
})
