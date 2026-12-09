// @vitest-environment jsdom
import React, { act, useState } from "react"
import { createRoot, type Root } from "react-dom/client"
import useSWR, { SWRConfig } from "swr"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { WorkspaceBoundary } from "@/components/gravitre/workspace-boundary"
import { ENVIRONMENT_STORAGE_KEY, getEnvironmentHeader, setSelectedEnvironmentInStorage } from "@/lib/environment-context"
import { getQuickOrgId, ORG_STORAGE_KEY, setSelectedOrgInStorage } from "@/lib/org-context"

type Pending = { org: string; resolve: (value: string) => void }
let pending: Pending[] = []
let mounts = 0
let seen: string[] = []

/** An unscoped read, as most of the app still does: it reads whatever workspace is selected at send time. */
function Customer() {
  const [mountId] = useState(() => ++mounts)
  const { data } = useSWR("/api/home/metrics", () => new Promise<string>((resolve) => {
    pending.push({ org: getQuickOrgId() ?? "none", resolve })
  }))
  if (data) seen.push(data)
  return <p data-mount={mountId}>{data ?? "loading"}</p>
}

let host: HTMLDivElement
let root: Root

function selectOrgHere(id: string) {
  act(() => setSelectedOrgInStorage({ id, name: id }))
}

function selectFromOtherTab(key: string, value: string) {
  localStorage.setItem(key, value)
  act(() => { window.dispatchEvent(new StorageEvent("storage", { key, newValue: value })) })
}

async function answer(index: number, value: string) {
  await act(async () => pending[index].resolve(value))
}

const text = () => host.textContent ?? ""
const mountId = () => host.querySelector("p")?.getAttribute("data-mount")

beforeEach(() => {
  localStorage.clear()
  pending = []
  mounts = 0
  seen = []
  setSelectedOrgInStorage({ id: "org-a", name: "A" })
  setSelectedEnvironmentInStorage("production")
  host = document.createElement("div")
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root.render(
    <SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>
      <WorkspaceBoundary><Customer /></WorkspaceBoundary>
    </SWRConfig>,
  ))
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
})

describe("WorkspaceBoundary", () => {
  it("drops the old workspace's data and remounts on a switch in this tab", async () => {
    await answer(0, "A metrics")
    expect(text()).toBe("A metrics")
    const before = mountId()
    selectOrgHere("org-b")
    expect(text()).not.toContain("A metrics")
    expect(mountId()).not.toBe(before)
    expect(pending.at(-1)?.org).toBe("org-b")
    await answer(pending.length - 1, "B metrics")
    expect(text()).toBe("B metrics")
  })

  it("never renders an answer that was in flight for the old workspace", async () => {
    selectOrgHere("org-b")
    await answer(0, "A metrics, late")
    expect(text()).not.toContain("A metrics")
    expect(seen).not.toContain("A metrics, late")
  })

  it("follows a switch made in another tab, including this tab's in-memory org and environment", async () => {
    await answer(0, "A metrics")
    expect(getQuickOrgId()).toBe("org-a")
    selectFromOtherTab(ORG_STORAGE_KEY, JSON.stringify({ id: "org-c", name: "C" }))
    expect(text()).not.toContain("A metrics")
    expect(getQuickOrgId()).toBe("org-c")
    expect(pending.at(-1)?.org).toBe("org-c")

    expect(getEnvironmentHeader()).toBe("production")
    selectFromOtherTab(ENVIRONMENT_STORAGE_KEY, "staging")
    expect(getEnvironmentHeader()).toBe("staging")
  })

  it("treats an environment change as a workspace change", async () => {
    await answer(0, "A production metrics")
    const before = mountId()
    act(() => setSelectedEnvironmentInStorage("staging"))
    expect(text()).not.toContain("A production metrics")
    expect(mountId()).not.toBe(before)
  })

  it("does nothing when the same workspace is selected again", async () => {
    await answer(0, "A metrics")
    const before = mountId()
    selectOrgHere("org-a")
    expect(text()).toBe("A metrics")
    expect(mountId()).toBe(before)
  })
})
