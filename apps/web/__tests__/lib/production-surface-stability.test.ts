import { describe, expect, it } from "vitest"
import fs from "node:fs"
import path from "node:path"
const read=(p:string)=>fs.readFileSync(path.join(process.cwd(),p),"utf8")

describe("production surface stability",()=>{
  it("distinguishes failed actions from browser transport failures",()=>{
    const c=read("components/gravitre/ai-runtime-details.tsx")
    expect(c).toMatch(/executionResult\?\.success === false/)
    expect(c).toMatch(/requested action did not complete/)
    expect(c).toMatch(/It may still have finished\. Reopen the conversation to check before you try again/)
    expect(c).toMatch(/label: "Reason"/)
  })
  it("keeps the Ask Gravitre dock movable",()=>{
    const c=read("components/gravitre/ai-helper.tsx")
    expect(c).toMatch(/motion\.button/)
    expect(c).toMatch(/dragMomentum=\{false\}/)
    expect(c).toMatch(/cursor-grab/)
  })
  it("keeps the settings rail on one continuous surface",()=>{
    const c=read("components/settings/settings-shell.tsx")
    // The redesigned rail is one sticky card (settings-kit.css .gs-nav), not a stretched column.
    expect(c).toMatch(/className="gs-nav hidden lg:block"/)
    expect(read("components/settings/settings-kit.css")).toMatch(/\.gs-nav \{[^}]*position: sticky/)
    expect(c).not.toMatch(/bg-\[color:var\(--g-surface-1\)\]\/95 p-4/)
  })
})
