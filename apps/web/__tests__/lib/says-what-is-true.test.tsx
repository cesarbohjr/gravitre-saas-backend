// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { SWRConfig } from "swr"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

const answers = vi.hoisted(() => ({ value: {} as Record<string, unknown> }))
vi.mock("@/lib/fetcher", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/fetcher")>()),
  fetcher: async (url: string) => {
    const hit = Object.entries(answers.value).find(([path]) => url.includes(path))
    if (!hit) throw new Error("not reachable")
    return hit[1]
  },
}))
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

import { AddDataSourceModal } from "@/components/gravitre/add-data-source-modal"
import { ProfileSessions } from "@/components/settings/profile-sessions"

let root: Root
let host: HTMLDivElement
beforeEach(() => {
  host = document.body.appendChild(document.createElement("div"))
  root = createRoot(host)
})
afterEach(async () => {
  await act(async () => root.unmount())
  document.body.innerHTML = ""
})
const show = (what: React.ReactNode) =>
  act(async () => {
    root.render(<SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0, shouldRetryOnError: false }}>{what}</SWRConfig>)
    await new Promise((done) => setTimeout(done, 20))
  })
const button = (words: RegExp) => [...document.querySelectorAll("button")].find((b) => words.test(b.textContent ?? ""))

const type = (id: string, name: string, canConnect: boolean) => ({
  id, name, description: name, category: "databases", categoryLabel: "Databases", canConnect,
  connectionFields: [{ key: "host", label: "Host", type: "text", required: true }],
})
const modal = <AddDataSourceModal open onClose={() => {}} onCreate={async () => {}} creating={false} />

it("a data source Gravitre can't contact is shown last and can't be picked", async () => {
  answers.value = { "sources/types": { types: [type("db2", "Db2", false), type("postgres", "Postgres", true)], categories: [] }, connectors: { connectors: [] } }
  await show(modal)
  expect(button(/Db2/)?.textContent).toContain("Not available yet")
  expect(button(/Db2/)?.disabled).toBe(true)
  expect(button(/Postgres/)?.disabled).toBe(false)
  const all = document.body.textContent ?? ""
  expect(all.indexOf("Postgres")).toBeLessThan(all.indexOf("Db2"))
})

it("a list of data sources that didn't load is not shown as empty", async () => {
  answers.value = {}
  await show(modal)
  expect(document.body.textContent).toMatch(/couldn.t load|could not load/i)
})

const mine = { id: "a", device: "Chrome", current: true, ip: "10.0.0.1" }
it("when only this device is known, the others can still be signed out", async () => {
  answers.value = { "auth/sessions": { sessions: [mine], all_listed: false } }
  await show(<ProfileSessions enabled />)
  expect(host.textContent).toContain("Other devices can't be listed here")
  expect(host.textContent).not.toContain("1 active")
  expect(button(/Sign out all other sessions/)).toBeTruthy()
})

it("a full list with one device offers nothing to sign out", async () => {
  answers.value = { "auth/sessions": { sessions: [mine], all_listed: true } }
  await show(<ProfileSessions enabled />)
  expect(host.textContent).toContain("1 active")
  expect(button(/Sign out all other sessions/)).toBeUndefined()
})
