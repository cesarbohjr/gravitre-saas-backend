/**
 * Source-level contract between Core's batch approval serializer and the web client.
 * Reads both sides' source, so a rename on either side fails here rather than in a browser.
 * Core: backend/app/workflows/approval_batch_service.py `normalize_batch_for_api`,
 *       backend/app/routers/workflows.py `ApprovalBatchItemDecision` aliases.
 * Web:  types/api.ts `ApprovalBatchView`, `ApprovalBatchItemView`, `ApprovalBatchDecideRequest`.
 */
import { readFileSync, readdirSync, statSync } from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

const repo = path.resolve(__dirname, "../../../..")
const read = (p: string) => readFileSync(path.join(repo, p), "utf8")

function block(source: string, start: RegExp, end: RegExp): string {
  const from = source.search(start)
  expect(from, `missing ${start}`).toBeGreaterThanOrEqual(0)
  const rest = source.slice(from)
  const to = rest.slice(1).search(end)
  return to < 0 ? rest : rest.slice(0, to + 1)
}

function tsFields(source: string, name: string): string[] {
  const body = block(source, new RegExp(`export interface ${name} \\{`), /\n\}/)
  return [...body.matchAll(/^\s{2}(\w+)\??:/gm)].map((m) => m[1]).sort()
}

const core = read("backend/app/workflows/approval_batch_service.py")
const serializer = block(core, /def normalize_batch_for_api\(/, /\ndef /)
const itemDict = block(serializer, /"items": \[/, /for item in items/)
const batchKeys = [...serializer.replace(itemDict, "\"items\": ").matchAll(/^\s{8}"(\w+)":/gm)].map((m) => m[1]).sort()
const itemKeys = [...itemDict.matchAll(/"(\w+)":/g)].map((m) => m[1]).filter((k) => k !== "items").sort()
const types = read("apps/web/types/api.ts")

describe("batch approval contract: Core serializer ↔ web types", () => {
  it("Core identifies a batch as batchId, and the web type reads exactly the fields Core sends", () => {
    expect(batchKeys).toContain("batchId")
    expect(batchKeys).not.toContain("id")
    expect(tsFields(types, "ApprovalBatchView")).toEqual(batchKeys)
  })

  it("item fields match", () => {
    expect(tsFields(types, "ApprovalBatchItemView")).toEqual(itemKeys)
  })

  it("the decide request uses the aliases Core accepts", () => {
    const model = block(read("backend/app/routers/workflows.py"), /class ApprovalBatchItemDecision\(/, /\nclass /)
    for (const alias of ["itemKey", "routeToNodeId"]) expect(model).toContain(`alias="${alias}"`)
    const request = block(types, /export interface ApprovalBatchDecideRequest \{/, /\n\}/)
    for (const field of ["itemKey", "decision", "comment", "routeToNodeId", "resume"]) expect(request).toContain(field)
  })

  it("no web code reads a batch by `id`, so no batchId repair is needed", () => {
    const offenders: string[] = []
    const walk = (dir: string) => {
      for (const name of readdirSync(dir)) {
        if (name === "node_modules" || name.startsWith(".") || name === "__tests__") continue
        const full = path.join(dir, name)
        if (statSync(full).isDirectory()) walk(full)
        else if (/\.(ts|tsx)$/.test(name) && /\b[bB]atch\??\.id\b/.test(readFileSync(full, "utf8"))) offenders.push(path.relative(repo, full))
      }
    }
    for (const dir of ["app", "components", "lib", "hooks"]) walk(path.join(repo, "apps/web", dir))
    expect(offenders).toEqual([])
  })
})
