// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { ManagedOAuthDialog, invalidField } from "@/lib/managed-oauth-dialog"

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

let root: Root
let container: HTMLDivElement
afterEach(async () => { if (root) await act(async () => root.unmount()); container?.remove() })
const session = {connectorId:"c1",sessionToken:"scoped",attemptId:"a1",integrationId:"okta",reconnect:false,connectionConfig:{subdomain:"acme"}}
async function renderDialog(props: React.ComponentProps<typeof ManagedOAuthDialog>) {
  container = document.createElement("div"); document.body.append(container); root = createRoot(container)
  await act(async () => root.render(<ManagedOAuthDialog {...props} />))
}
async function click(label: string) {
  const button = Array.from(document.querySelectorAll("button")).find((b) => b.textContent === label)!
  expect(button).toBeTruthy()
  await act(async () => button.click())
}

it("collects account settings in Gravitre and requires a fresh click to open provider sign-in", async () => {
  const prepare = vi.fn().mockResolvedValue(session)
  const authorize = vi.fn().mockResolvedValue(undefined)
  const finish = vi.fn()
  await renderDialog({name:"Okta",fields:[{key:"subdomain",label:"Okta domain",required:true}],prepare,authorize,finish})
  const input = document.querySelector<HTMLInputElement>("#oauth-subdomain")!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value")!.set!.call(input,"acme")
    input.dispatchEvent(new Event("input",{bubbles:true}))
  })
  await click("Continue")
  expect(prepare).toHaveBeenCalledWith({subdomain:"acme"})
  expect(authorize).not.toHaveBeenCalled()
  await click("Sign in with provider")
  expect(authorize).toHaveBeenCalledWith(session)
  expect(finish).toHaveBeenCalledWith(true)
})

it("keeps SDK errors out of customer copy and explains blocked popups", async () => {
  await renderDialog({name:"Okta",fields:[],initialSession:session,prepare:vi.fn(),finish:vi.fn(),
    authorize:vi.fn().mockRejectedValue({type:"blocked_by_browser",message:"Nango private details"})})
  await click("Sign in with provider")
  expect(document.querySelector('[role="alert"]')?.textContent).toContain("Allow popups for Gravitre")
  expect(document.body.textContent).not.toContain("Nango")
})

it("closing provider sign-in cancels without success", async () => {
  const finish = vi.fn()
  await renderDialog({name:"Okta",fields:[],initialSession:session,prepare:vi.fn(),finish,
    authorize:vi.fn().mockRejectedValue({type:"window_closed"})})
  await click("Sign in with provider")
  expect(finish).toHaveBeenCalledWith(false)
})

const fsField = {key:"subdomain",label:"Freshservice subdomain",required:true,pattern:"^[a-z0-9_-]+$",example:"subdomain"}

it("checks Core's declared pattern itself (the browser's pattern attribute rejects this one and skips the check)", () => {
  expect(() => new RegExp(fsField.pattern, "v")).toThrow()
  expect(invalidField([fsField], {subdomain:"acme-it_2"})).toBeUndefined()
  for (const bad of ["", "Acme", "acme.freshservice.com", "https://acme", "acme space"]) {
    expect(invalidField([fsField], {subdomain:bad})).toBe(fsField)
  }
  expect(invalidField([{...fsField,required:false}], {})).toBeUndefined()
})

async function type(value: string) {
  const input = document.querySelector<HTMLInputElement>("#oauth-subdomain")!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value")!.set!.call(input,value)
    input.dispatchEvent(new Event("input",{bubbles:true}))
  })
}

it("Freshservice: an invalid subdomain is refused in Gravitre, no session is prepared, and no pattern attribute is set", async () => {
  const prepare = vi.fn().mockResolvedValue(session)
  await renderDialog({name:"Freshservice",fields:[fsField],prepare,authorize:vi.fn(),finish:vi.fn(),hostedCredentialEntry:true})
  expect(document.querySelector("#oauth-subdomain")!.hasAttribute("pattern")).toBe(false)
  await type("acme.freshservice.com")
  await click("Continue")
  expect(prepare).not.toHaveBeenCalled()
  expect(document.querySelector('[role="alert"]')!.textContent).toBe("Check the freshservice subdomain. For example: subdomain")
})

it("Freshservice: says the key is entered in Nango's window, never in Gravitre, and has no credential field of its own", async () => {
  const prepare = vi.fn().mockResolvedValue({...session,integrationId:"freshservice"})
  const authorize = vi.fn().mockResolvedValue(undefined)
  const finish = vi.fn()
  // The customer's connector name is not the provider: the copy names Freshservice's key.
  await renderDialog({name:"freshservice-production",providerName:"Freshservice",fields:[fsField],prepare,authorize,finish,hostedCredentialEntry:true})
  expect(document.body.textContent).toContain("You’ll enter your Freshservice API key in Nango’s secure window. Gravitre never sees or stores the key. This connector stays linked to the account you connect; it can’t be switched later.")
  expect(document.body.textContent).not.toContain("freshservice-production API key")
  expect(document.querySelector('input[type="password"]')).toBeNull()
  expect(document.querySelectorAll("input")).toHaveLength(1)
  await type(" acme ")
  await click("Continue")
  expect(prepare).toHaveBeenCalledWith({subdomain:"acme"})
  await click("Enter API key securely")
  expect(authorize).toHaveBeenCalledOnce()
  expect(finish).toHaveBeenCalledWith(true)
})

it("Freshservice: a failure in the hosted window says nothing was connected and offers no false success", async () => {
  const prepare = vi.fn().mockResolvedValue(session)
  const authorize = vi.fn().mockRejectedValue({type:"hosted_entry_failed"})
  const finish = vi.fn()
  await renderDialog({name:"Freshservice",fields:[fsField],prepare,authorize,finish,hostedCredentialEntry:true})
  await type("acme")
  await click("Continue")
  await click("Enter API key securely")
  expect(finish).not.toHaveBeenCalled()
  expect(document.querySelector('[role="alert"]')!.textContent).toBe("The provider didn’t accept those details. Nothing was connected. Close this window and try again.")
})

it("Nango's window can be clicked and typed in while it is open, and the dialog takes over again after", async () => {
  let fail = (_: unknown) => {}
  const finish = vi.fn()
  await renderDialog({name:"Desk",providerName:"Freshservice",hostedCredentialEntry:true,fields:[],initialSession:session,prepare:vi.fn(),finish,
    authorize:() => new Promise((_, reject) => { fail = reject })})
  expect(document.body.style.pointerEvents).toBe("none")
  await click("Enter API key securely")
  await act(async () => { await new Promise((r) => setTimeout(r, 5)) })
  const hosted = document.body.appendChild(document.createElement("input")) // stands for the hosted iframe
  hosted.focus()
  expect(document.activeElement).toBe(hosted)
  expect(document.body.style.pointerEvents).not.toBe("none")
  expect(finish).not.toHaveBeenCalled()
  hosted.remove()
  await act(async () => fail({type:"hosted_entry_failed"}))
  expect(document.body.style.pointerEvents).toBe("none")
  expect(document.querySelector('[role="alert"]')?.textContent).toContain("Nothing was connected")
})
