import { act } from "react"

/** Radix needs these in jsdom before a menu can open. */
export function prepareMenus() {
  const proto = Element.prototype as unknown as Record<string, unknown>
  proto.scrollIntoView ??= () => {}
  proto.hasPointerCapture ??= () => false
  proto.releasePointerCapture ??= () => {}
  ;(globalThis as Record<string, unknown>).ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}

const press = (el: Element, key: string) =>
  act(async () => {
    ;(el as HTMLElement).focus()
    el.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }))
  })

/** Opens a menu by its button's name, from the keyboard. */
export async function openMenu(name = "More chat options") {
  const trigger = [...document.querySelectorAll("button")].find((b) => (b.getAttribute("aria-label") ?? b.textContent)?.includes(name))
  if (!trigger) throw new Error(`no "${name}" button`)
  if (trigger.getAttribute("aria-expanded") !== "true") await press(trigger, "Enter")
}

export const menuItems = () =>
  [...document.querySelectorAll('[role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"]')] as HTMLElement[]

export const menuItem = (label: string) => menuItems().find((item) => item.textContent?.trim().startsWith(label)) ?? null

export async function choose(label: string) {
  const item = menuItem(label)
  if (!item) throw new Error(`no "${label}" in the menu: ${menuItems().map((i) => i.textContent).join(" | ")}`)
  await act(async () => item.click())
}

/** Opens the submenu under an item. */
export async function openSubmenu(label: string) {
  const item = menuItem(label)
  if (!item) throw new Error(`no "${label}" in the menu`)
  await press(item, "ArrowRight")
}
