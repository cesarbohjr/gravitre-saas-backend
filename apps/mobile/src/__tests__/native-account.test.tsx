// @vitest-environment jsdom
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { AccountSheet } from "../ui/AccountSheet"
import { WorkspacePicker, roleLabel } from "../screens/WorkspacePicker"
import { timeLeft } from "../screens/SignIn"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let host: HTMLDivElement
let root: Root
beforeEach(() => { host = document.createElement("div"); document.body.append(host); root = createRoot(host) })
afterEach(() => { act(() => root.unmount()); host.remove() })
const button = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(text)) as HTMLButtonElement | undefined

const me = { userId: "u", email: "sam@example.com", name: "Sam Rivera", role: "admin", orgId: "org-a", organizations: [] }

describe("account sheet", () => {
  it("shows who Core says is signed in, with their role here, and signs out from the sheet", async () => {
    const onSignOut = vi.fn()
    const onClose = vi.fn()
    await act(async () => root.render(<AccountSheet me={me} workspace="Acme" role="admin" onSignOut={onSignOut} onClose={onClose} />))
    const dialog = host.querySelector('[role="dialog"]')!
    expect(dialog.getAttribute("aria-modal")).toBe("true")
    expect(host.querySelector("#account-sheet-heading")?.textContent).toBe("Account")
    expect(host.querySelector(".acct-av")?.textContent).toBe("SR")
    expect(host.querySelector(".acct-sub")?.textContent).toBe("Admin · Acme")
    expect(host.textContent).toContain("sam@example.com")
    // No settings the phone doesn't have.
    expect(host.textContent).not.toMatch(/Face ID|Notifications|Driving mode|Appearance/)
    expect(document.activeElement?.textContent).toBe("Done")
    await act(async () => dialog.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })))
    expect(onClose).toHaveBeenCalledTimes(1)
    await act(async () => button("Sign out")!.click())
    expect(onSignOut).toHaveBeenCalledTimes(1)
  })

  it("offers Delete account only when the app can open the web page, and never deletes from the phone", async () => {
    await act(async () => root.render(<AccountSheet me={me} workspace="Acme" role="admin" onSignOut={() => {}} onClose={() => {}} />))
    expect(button("Delete account")).toBeUndefined()
    const onDeleteAccount = vi.fn()
    const onSignOut = vi.fn()
    await act(async () => root.render(<AccountSheet me={me} workspace="Acme" role="admin" onSignOut={onSignOut} onClose={() => {}} onDeleteAccount={onDeleteAccount} />))
    expect(host.textContent).toContain("Opens gravitre.app in your browser. Signing out doesn't delete your account.")
    await act(async () => button("Delete account")!.click())
    expect(onDeleteAccount).toHaveBeenCalledTimes(1)
    expect(onSignOut).not.toHaveBeenCalled()
  })

  it("before Core answers, still offers Sign out", async () => {
    await act(async () => root.render(<AccountSheet me={null} workspace={null} role={null} onSignOut={() => {}} onClose={() => {}} />))
    expect(button("Sign out")).toBeDefined()
    expect(host.querySelector(".acct-sub")).toBeNull()
  })
})

describe("workspace sheet", () => {
  const choices = [{ id: "org-a", name: "Acme", role: "admin" }, { id: "org-b", name: "Beta Studio", role: "member" }]
  it("lists Core's workspaces with the person's role, marks the current one, and switches only to another", async () => {
    const onSwitch = vi.fn()
    await act(async () => root.render(<WorkspacePicker choices={choices} current="org-a" environment="production" onSwitch={onSwitch} />))
    await act(async () => button("switch workspace")!.click())
    const rows = [...host.querySelectorAll(".ws-row")] as HTMLButtonElement[]
    expect(rows.map((r) => r.textContent)).toEqual(["AAcmeAdmin", "BBeta StudioMember"])
    expect(rows[0].getAttribute("aria-current")).toBe("true")
    await act(async () => rows[0].click())
    expect(onSwitch).not.toHaveBeenCalled()
    expect(host.querySelector('[role="dialog"]')).toBeNull()
    await act(async () => button("switch workspace")!.click())
    await act(async () => (host.querySelector('.ws-row[data-org="org-b"]') as HTMLButtonElement).click())
    expect(onSwitch).toHaveBeenCalledWith("org-b")
    expect(document.activeElement?.className).toBe("ws-btn")
  })

  it("names roles as words", () => {
    expect(roleLabel("admin")).toBe("Admin")
    expect(roleLabel("billing_admin")).toBe("Billing admin")
    expect(roleLabel(null)).toBeNull()
  })
})

describe("sign-in code", () => {
  it("counts down the same 5 minutes the pending sign-in keeps, and never below zero", () => {
    const start = 1_000_000
    expect(timeLeft(start, start)).toBe("5:00")
    expect(timeLeft(start, start + 18_000)).toBe("4:42")
    expect(timeLeft(start, start + 10 * 60_000)).toBe("0:00")
  })
})
