import { act } from "react"

/** Opens the workspace sheet from the header. */
export async function openWorkspaces(host: HTMLElement) {
  await act(async () => (host.querySelector(".workspace .ws-btn") as HTMLButtonElement).click())
}

/** The names the workspace sheet offers, in order. */
export function workspaceNames(host: HTMLElement): string[] {
  return [...host.querySelectorAll(".ws-row .ws-n")].map((n) => n.textContent ?? "")
}

/** Switches workspace the way a person does: open the sheet, tap the workspace. */
export async function switchWorkspaceTo(host: HTMLElement, orgId: string) {
  await openWorkspaces(host)
  await act(async () => (host.querySelector(`.ws-row[data-org="${orgId}"]`) as HTMLButtonElement).click())
}

/** Opens the account sheet from the avatar and returns its Sign out button. */
export async function signOutButton(host: HTMLElement): Promise<HTMLButtonElement> {
  await act(async () => (host.querySelector(".avatar-btn") as HTMLButtonElement).click())
  return [...host.querySelectorAll("button")].find((b) => b.textContent === "Sign out") as HTMLButtonElement
}
