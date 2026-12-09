// @vitest-environment jsdom
import React, { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

/** Provider cards must not ask a third-party favicon service about the providers this workspace views. */
vi.mock("swr", () => ({ default: () => ({ data: undefined, mutate: vi.fn() }) }))
vi.mock("@/lib/api", () => ({ connectorsApi: { managedCatalog: vi.fn() } }))
vi.mock("@/lib/managed-connector-auth", () => ({ managedProviderAvailable: () => false, openManagedConnector: vi.fn() }))
vi.mock("@/components/connectors/overlays/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

import { OutboundProviderCards } from "@/components/connectors/outbound-provider-cards"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let container: HTMLDivElement
beforeEach(() => {
  container = document.createElement("div")
  document.body.append(container)
  root = createRoot(container)
})
afterEach(() => {
  act(() => root.unmount())
  container.remove()
})

describe("OutboundProviderCards", () => {
  it("renders every provider with a bundled logo and no off-site image source", () => {
    act(() => root.render(<OutboundProviderCards />))
    expect(container.querySelectorAll("article[data-provider]")).toHaveLength(5)
    const sources = [...container.querySelectorAll("img, source, image")].flatMap((el) =>
      ["src", "srcset", "href", "xlink:href"].map((attr) => el.getAttribute(attr) ?? "").filter(Boolean),
    )
    expect(sources.filter((src) => /^(https?:)?\/\//.test(src))).toEqual([])
    expect(container.innerHTML).not.toContain("google.com")
  })
})
