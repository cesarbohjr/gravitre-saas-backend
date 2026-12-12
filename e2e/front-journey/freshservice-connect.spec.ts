import fs from "node:fs"
import path from "node:path"
import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, persona, setReplies, type Overrides } from "./fixtures"

/**
 * Freshservice Connect on ISOLATED LOCAL FIXTURES, against Core's connect contract landed at b3b7ca1a8
 * (docs/delivery/m1-acceptance-fixture.md). The managed catalog is Core's own response from managed_setup_catalog
 * at that commit (core-managed-catalog.freshservice.json): Freshservice is BASIC with a subdomain input,
 * every other BASIC / client-credential provider is refused. Nango's hosted window is a local stand-in served at
 * https://connect.nango.dev (no live provider, no credential): it speaks the Connect UI message protocol and only
 * reports "connect" when it receives Core's session token. Core's status read stays the only proof of connection.
 */
const PAGE = "/e2e/shots/connectors"
const CATALOG = JSON.parse(fs.readFileSync(path.join(__dirname, "core-managed-catalog.freshservice.json"), "utf8"))
const SESSION = "POST /api/connectors/managed-auth/freshservice/session"
const STATUS = "GET /api/connectors/managed-auth/con_fs/status"
const TOKEN = "nango_connect_session_fixture"
const session = {
  connectorId: "con_fs",
  sessionToken: TOKEN,
  attemptId: "att_1",
  integrationId: "freshservice",
  reconnect: false,
  connectionConfig: { subdomain: "acme" },
  expiresAt: "2099-01-01T00:00:00Z",
}
const pending = { status: 200, body: { connected: false, status: "pending" } }
const verified = { status: 200, body: { connected: true, status: "active", confirmedAttemptId: "att_1" } }

type Hosted = "connect" | "close" | "error"

function hostedWindow(mode: Hosted) {
  return `<!doctype html><title>Connect</title><script>
    parent.postMessage({ type: "ready" }, "*");
    addEventListener("message", (e) => {
      if (!e.data || e.data.type !== "session_token") return;
      if (e.data.sessionToken !== ${JSON.stringify(TOKEN)}) { parent.postMessage({ type: "error", payload: { errorType: "wrong_token" } }, "*"); return; }
      const mode = ${JSON.stringify(mode)};
      if (mode === "connect") parent.postMessage({ type: "connect", payload: { providerConfigKey: "gravitre-freshservice", connectionId: "conn_fixture" } }, "*");
      if (mode === "close") parent.postMessage({ type: "close" }, "*");
      if (mode === "error") parent.postMessage({ type: "error", payload: { errorType: "connection_test_failed", errorMessage: "invalid" } }, "*");
    });
  </script>`
}

async function open(page: Page, overrides: Overrides, mode: Hosted = "connect") {
  const errors: string[] = []
  const hosted: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  page.on("console", (message) => { if (message.type() === "error") errors.push(`console: ${message.text()}`) })
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await page.route("https://connect.nango.dev/**", (route) => {
    hosted.push(route.request().url())
    return route.fulfill({ status: 200, contentType: "text/html", body: hostedWindow(mode) })
  })
  await installOverrides(page, { ...persona.smbOwner, "GET /api/connectors/managed-auth/catalog": { body: CATALOG }, ...overrides })
  await page.goto(PAGE)
  return { errors, hosted }
}

async function pick(page: Page, name: string) {
  await page.getByRole("button", { name: "Add connector" }).first().click()
  await page.getByLabel("Search systems").fill(name)
  await page.getByRole("button", { name: new RegExp(`^${name}`) }).first().click()
  await page.getByRole("button", { name: `Continue to ${name}` }).click()
}

// The dialog is titled with the customer's connector name; the hosted copy names the provider.
const dialog = (page: Page) => page.getByRole("dialog").filter({ hasText: "Nango’s secure window" })

/** Step 1: Core prepares a session for the validated account. Step 2 (in the click): the hosted window opens. */
async function enterSubdomain(page: Page, value: string) {
  await dialog(page).getByLabel("Freshservice subdomain").fill(value)
  await dialog(page).getByRole("button", { name: "Continue" }).click()
}

async function enterKeySecurely(page: Page) {
  await dialog(page).getByRole("button", { name: "Enter API key securely" }).click()
}

test.describe("Connectors: Freshservice hosted credential entry (fixtures, Core contract b3b7ca1a8)", () => {
  test("the account is validated, the key is entered only in the hosted window, and Core's status verifies it", async ({ page }) => {
    const { errors, hosted } = await open(page, { [SESSION]: { body: session }, [STATUS]: pending })
    await pick(page, "Freshservice")
    await expect(dialog(page).getByText("You’ll enter your Freshservice API key in Nango’s secure window. Gravitre never sees or stores the key. This connector stays linked to the account you connect; it can’t be switched later.")).toBeVisible()
    await expect(dialog(page).locator('input[type="password"]')).toHaveCount(0)

    await enterSubdomain(page, "Acme Corp")
    await expect(dialog(page).getByText("Check the freshservice subdomain. For example: subdomain")).toBeVisible()
    expect(await calls(page, SESSION)).toBe(0)

    await enterSubdomain(page, " acme ")
    expect(await calls(page, SESSION)).toBe(1)
    expect(hosted).toHaveLength(0)
    await enterKeySecurely(page)
    await expect(page.getByText(/Confirming your connection/).first()).toBeVisible()
    await expect.poll(() => calls(page, STATUS), { message: "Core status polled while pending" }).toBeGreaterThan(1)
    await expect(page.getByText(/Freshservice connected/)).toHaveCount(0)
    expect(hosted).toHaveLength(1)
    expect(new URL(hosted[0]).origin).toBe("https://connect.nango.dev")
    expect(hosted[0]).not.toContain(TOKEN)

    await setReplies(page, { [STATUS]: verified })
    await expect(page.getByText("Freshservice connected").first()).toBeVisible()
    await expect(page.locator("iframe#connect-ui")).toHaveCount(0)
    expect(await calls(page, SESSION)).toBe(1)
    expect(errors).toEqual([])
  })

  test("Core's refusal of the session (400) opens no window and says sign-in could not be prepared", async ({ page }) => {
    const { errors, hosted } = await open(page, { [SESSION]: { status: 400, body: { detail: "Invalid connection config" } } })
    await pick(page, "Freshservice")
    await enterSubdomain(page, "acme")
    await expect(dialog(page).getByText("Sign-in could not be prepared. Check the account details and try again.")).toBeVisible()
    await expect(dialog(page).getByRole("button", { name: "Enter API key securely" })).toHaveCount(0)
    expect(await calls(page, SESSION)).toBe(1)
    expect(hosted).toHaveLength(0)
    expect(await calls(page, STATUS)).toBe(0)
    expect(errors.filter((e) => !e.includes("400"))).toEqual([])
  })

  test("a provider refusal says nothing was connected and never reads success", async ({ page }) => {
    const { errors } = await open(page, { [SESSION]: { body: session }, [STATUS]: verified }, "error")
    await pick(page, "Freshservice")
    await enterSubdomain(page, "acme")
    await enterKeySecurely(page)
    await expect(dialog(page).getByText("The provider didn’t accept those details. Nothing was connected. Close this window and try again.")).toBeVisible()
    await expect(page.locator("iframe#connect-ui")).toHaveCount(0)
    expect(await calls(page, STATUS)).toBe(0)
    await expect(page.getByText("Freshservice connected")).toHaveCount(0)
    expect(errors).toEqual([])
  })

  test("closing the hosted window is a cancel, not a connection", async ({ page }) => {
    const { errors } = await open(page, { [SESSION]: { body: session }, [STATUS]: verified }, "close")
    await pick(page, "Freshservice")
    await enterSubdomain(page, "acme")
    await enterKeySecurely(page)
    await expect(page.locator("iframe#connect-ui")).toHaveCount(0)
    await expect.poll(() => page.getByText("Freshservice connected").count()).toBe(0)
    expect(await calls(page, STATUS)).toBe(0)
    expect(errors).toEqual([])
  })

  test("another BASIC provider in Core's catalog (Gong) is still refused at the picker: no session, no hosted window", async ({ page }) => {
    const gongSession = "POST /api/connectors/managed-auth/gong/session"
    const { errors, hosted } = await open(page, { [gongSession]: { body: { ...session, connectorId: "con_gong" } } })
    await page.getByRole("button", { name: "Add connector" }).first().click()
    await page.getByLabel("Search systems").fill("Freshservice")
    await expect(page.getByRole("button", { name: /^Freshservice .*Actions supported/ })).toBeVisible()
    await page.getByLabel("Search systems").fill("Gong")
    const gong = page.getByRole("button", { name: /^Gong .*Sign-in unavailable/ })
    await expect(gong).toBeVisible()
    await gong.click()
    await expect(page.getByText("Provider sign-in unavailable").first()).toBeVisible()
    await expect(page.getByRole("button", { name: "Continue to Gong" })).toHaveCount(0)
    await expect(page.getByText("Nango’s secure window")).toHaveCount(0)
    expect(await calls(page, gongSession)).toBe(0)
    expect(hosted).toHaveLength(0)
    expect(errors).toEqual([])
  })
})
