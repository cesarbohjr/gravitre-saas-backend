import { expect, test, type Page } from "@playwright/test"
import { calls, installOverrides, me, MSP_ORG, ORG, setReplies, type Overrides } from "./fixtures"

/**
 * Settings > Clients, "Add a client", KEYBOARD ONLY (WCAG 2.1.1, 2.1.2, 2.4.3, 3.3.1, 4.1.3) on ISOLATED
 * LOCAL FIXTURES. Every action is a key press; the mouse is never used. It proves the dialog opens from the
 * keyboard, keeps focus inside, hands focus back to the button that opened it however it closes, explains an
 * invalid price next to the field, and keeps focus on Create while a request is out and after Core refuses it,
 * with exactly one create sent. Automated checks only: not a VoiceOver/NVDA review.
 */
const PAGE = "/e2e/shots/settings-clients"
const wholesale = { status: "ready", stripe_configured: true, configured_tiers: ["control"], message: null }
const overview = {
  org: { id: MSP_ORG, name: "Harbor MSP", account_type: "msp" }, role: "owner", is_msp: true, can_manage: true, can_enroll: false,
  wholesale, billing_account: { status: "active", current_period_end: null, cancel_at_period_end: false }, managed_by: null, pending_request: null,
}
const period = { start: "2026-12-01", end: "2026-12-31" }
const emptyList = {
  clients: [], totals: { wholesale_monthly_cents: 0, resale_monthly_cents: 0, margin_monthly_cents: 0, active_clients: 0, complete: true },
  period, wholesale, truncated: false,
}
const acme = {
  id: "rel-1", client_org_id: "00000000-0000-0000-0000-0000000000c1", name: "Acme Dental", plan_code: "control", plan_name: "Control",
  list_price_usd: 99, status: "active", origin: "created", access_level: "full", resale_price_cents: 14900, resale_interval: "month",
  resale_currency: "usd", resale_monthly_cents: 14900, wholesale_monthly_cents: 7900, margin_monthly_cents: 7000,
  approved_at: "2026-11-01T00:00:00Z", created_at: "2026-11-01T00:00:00Z", can_open: true, members: 4, usage: null,
  health: { label: "healthy", org_status: "active", billing_status: "active" },
}
const oneClient = {
  clients: [acme], totals: { wholesale_monthly_cents: 7900, resale_monthly_cents: 14900, margin_monthly_cents: 7000, active_clients: 1, complete: true },
  period, wholesale, truncated: false,
}
const owner = (list: unknown): Overrides => ({
  "/api/settings/lite-membership": { body: { is_admin: true } },
  "/api/auth/me": { body: me("owner", { orgId: MSP_ORG, organizations: [{ id: MSP_ORG, role: "owner" }, { id: ORG, role: "member" }] }) },
  "/api/organizations": { body: { organizations: [{ id: MSP_ORG, name: "Harbor MSP", role: "owner" }, { id: ORG, name: "Northwind Logistics", role: "member" }] } },
  "/api/msp/program": { body: overview },
  "/api/msp/program/clients": { body: list },
})
const CREATE = "POST /api/msp/program/clients"

async function open(page: Page, overrides: Overrides) {
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(`pageerror: ${error.message}`))
  await page.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort("blockedbyclient"))
  await installOverrides(page, overrides)
  await page.goto(PAGE)
  return errors
}

/** A short description of the focused element: its accessible-ish name and whether it is in the dialog. */
const focused = (page: Page) =>
  page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null
    if (!el || el === document.body) return { name: "<body>", inDialog: false }
    const name = el.getAttribute("aria-label") || el.closest("label")?.firstChild?.textContent?.trim() || el.textContent?.trim() || el.tagName
    return { name, inDialog: el.closest('[role="dialog"]') !== null }
  })

/** Tab until the named control has focus, from wherever focus is. Fails instead of looping forever. */
async function tabTo(page: Page, name: string, max = 80) {
  for (let i = 0; i < max; i++) {
    if ((await focused(page)).name === name) return
    await page.keyboard.press("Tab")
  }
  throw new Error(`Tab never reached "${name}"`)
}

/** Open "Add a client" from the named button, keyboard only, and return to the caller with focus inside. */
async function openDialog(page: Page, trigger: string) {
  await expect(page.getByRole("button", { name: trigger })).toBeVisible()
  await tabTo(page, trigger)
  await page.keyboard.press("Enter")
  await expect(page.getByRole("dialog", { name: "Add a client" })).toBeVisible()
}

test.describe("Settings > Clients: Add a client with the keyboard only (fixtures)", () => {
  test.skip(({ isMobile }) => isMobile, "Hardware-keyboard journey; the phone layout has its own touch checks.")

  test("opens from the keyboard, keeps focus inside, and walks every create control in order", async ({ page }) => {
    const errors = await open(page, owner(emptyList))
    await openDialog(page, "Add your first client")
    expect(await focused(page)).toEqual({ name: "Create a client workspace", inDialog: true })
    const order: string[] = []
    for (let i = 0; i < 9; i++) {
      await page.keyboard.press("Tab")
      const f = await focused(page)
      expect(f.inDialog, `stop ${i} (${f.name}) stays in the dialog`).toBe(true)
      order.push(f.name)
    }
    // Create workspace is skipped while it can't be used (no name yet); Tab wraps back to the start.
    expect(order).toEqual([
      "Link an existing workspace", "Client name", "Plan", "Your price to the client", "Billed", "Cancel", "Close",
      "Create a client workspace", "Link an existing workspace",
    ])
    expect(await calls(page, CREATE)).toBe(0)
    expect(errors).toEqual([])
  })

  for (const how of ["Escape", "Cancel", "Close"] as const) {
    test(`closing with ${how} hands focus back to the button that opened it`, async ({ page }) => {
      const errors = await open(page, owner(oneClient))
      await openDialog(page, "Add client")
      await page.keyboard.type("Northwind Dental")
      if (how === "Escape") await page.keyboard.press("Escape")
      else {
        await tabTo(page, how)
        await page.keyboard.press("Enter")
      }
      await expect(page.getByRole("dialog")).toHaveCount(0)
      await expect(page.getByRole("button", { name: "Add client" })).toBeFocused()
      // And it opens again from there, with nothing sent.
      await page.keyboard.press("Enter")
      await expect(page.getByRole("dialog", { name: "Add a client" })).toBeVisible()
      expect(await calls(page, CREATE)).toBe(0)
      expect(errors).toEqual([])
    })
  }

  test("an invalid price is explained next to the field, focus stays there, and fixing it clears the message", async ({ page }) => {
    const errors = await open(page, owner(emptyList))
    await openDialog(page, "Add your first client")
    await tabTo(page, "Client name")
    await page.keyboard.type("Northwind Dental")
    await tabTo(page, "Your price to the client")
    await page.keyboard.type("abc")
    const price = page.getByRole("textbox", { name: /Your price to the client/ })
    const message = page.getByRole("alert").filter({ hasText: "Enter the price as a number, like 199 or 199.50" })
    await expect(message).toBeVisible()
    await expect(price).toBeFocused()
    await expect(price).toHaveAttribute("aria-invalid", "true")
    await expect(price).toHaveAccessibleDescription("Enter the price as a number, like 199 or 199.50")
    await expect(page.getByRole("button", { name: "Create workspace" })).toBeDisabled()
    for (let i = 0; i < 3; i++) await page.keyboard.press("Backspace")
    await page.keyboard.type("199")
    await expect(message).toHaveCount(0)
    await expect(price).not.toHaveAttribute("aria-invalid", "true")
    await expect(price).toHaveAccessibleDescription("In US dollars. Optional, you can set it later.")
    await expect(page.getByRole("button", { name: "Create workspace" })).toBeEnabled()
    expect(await calls(page, CREATE)).toBe(0)
    expect(errors).toEqual([])
  })

  test("a refused create keeps focus on Create, shows Core's reason on top, and a second Enter sends nothing", async ({ page }) => {
    const errors = await open(page, { ...owner(emptyList), [CREATE]: { status: 403, body: { detail: "Only owners can add clients." }, delayMs: 800 } })
    await openDialog(page, "Add your first client")
    await tabTo(page, "Client name")
    await page.keyboard.type("Northwind Dental")
    await tabTo(page, "Create workspace")
    const create = page.getByRole("button", { name: "Create workspace" })
    await page.keyboard.press("Enter")
    // While the request is out: still focused, marked unavailable, and pressing again sends nothing more.
    await expect(create).toHaveAttribute("aria-disabled", "true")
    await expect(create).toBeFocused()
    await page.keyboard.press("Enter")
    await page.keyboard.press(" ")
    const reason = page.getByText("Only owners can add clients. Nothing was created.")
    await expect(reason).toBeVisible()
    await expect(create).not.toHaveAttribute("aria-disabled", "true")
    await expect(create).toBeFocused()
    await expect(page.getByRole("dialog", { name: "Add a client" })).toBeVisible()
    await expect(page.getByRole("textbox", { name: "Client name" })).toHaveValue("Northwind Dental")
    // The reason is announced (inside a live region) and drawn above the dialog, not hidden behind it.
    expect(await reason.evaluate((el) => el.closest("[aria-live]") !== null), "announced by a live region").toBe(true)
    // Checked once the toast has finished sliding in (its box moves during the entrance animation).
    await expect
      .poll(
        async () => {
          const box = await reason.boundingBox()
          if (!box) return false
          return page.evaluate(
            ({ x, y }) => !!document.elementFromPoint(x, y)?.closest("[data-sonner-toast]"),
            { x: box.x + box.width / 2, y: box.y + box.height / 2 },
          )
        },
        { message: "the reason is not covered by the dialog or its overlay", timeout: 5000 },
      )
      .toBe(true)
    expect(await calls(page, CREATE), "exactly one create, never retried").toBe(1)
    expect(errors).toEqual([])
  })

  test("a create with no answer closes the dialog onto the held note, focus back on the opener, one request", async ({ page }) => {
    const errors = await open(page, { ...owner(oneClient), [CREATE]: { status: 503, body: { detail: "Service unavailable" } } })
    await openDialog(page, "Add client")
    await tabTo(page, "Client name")
    await page.keyboard.type("Harbor Clinic")
    await tabTo(page, "Create workspace")
    await page.keyboard.press("Enter")
    await expect(page.getByRole("dialog")).toHaveCount(0)
    const held = page.getByTestId("msp-create-held")
    await expect(held).toHaveAttribute("role", "alert")
    await expect(held).toContainText("We couldn't confirm whether Harbor Clinic was created.")
    await expect(page.getByRole("button", { name: "Add client" })).toBeFocused()
    expect(await calls(page, CREATE), "never retried").toBe(1)
    expect(errors).toEqual([])
  })

  test("after the first client is created, focus lands on Add client (the empty-state button is gone)", async ({ page }) => {
    const created = { client: { id: acme.client_org_id, name: "Acme Dental" }, billing: { status: "ok" } }
    const errors = await open(page, { ...owner(emptyList), [CREATE]: { status: 201, body: created } })
    await openDialog(page, "Add your first client")
    await tabTo(page, "Client name")
    await page.keyboard.type("Acme Dental")
    // The refresh after the create returns the new client, so the empty state (and its button) unmounts.
    await setReplies(page, { "/api/msp/program/clients": { body: oneClient } })
    await tabTo(page, "Create workspace")
    await page.keyboard.press("Enter")
    await expect(page.getByRole("dialog")).toHaveCount(0)
    await expect(page.getByText("Acme Dental", { exact: true })).toBeVisible()
    await expect(page.getByRole("button", { name: "Add your first client" })).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Add client" })).toBeFocused()
    expect(await calls(page, CREATE)).toBe(1)
    expect(errors).toEqual([])
  })
})
