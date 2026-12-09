import { describe, expect, it } from "vitest"
import { desktopCallbackScheme, mobileCallbackScheme } from "@/lib/desktop-callback"

describe("desktop sign-in callback scheme", () => {
  it("is the production app's unless the deployment is set to QA", () => {
    expect(desktopCallbackScheme(undefined)).toBe("gravitre")
    expect(desktopCallbackScheme("")).toBe("gravitre")
    expect(desktopCallbackScheme("gravitre-qa")).toBe("gravitre-qa")
  })
  it("never takes another scheme from configuration", () => {
    expect(desktopCallbackScheme("javascript")).toBe("gravitre")
    expect(desktopCallbackScheme("evil-app")).toBe("gravitre")
  })
})

describe("phone sign-in callback scheme", () => {
  it("is the production phone app's unless the deployment is set to QA, and never another scheme", () => {
    expect(mobileCallbackScheme(undefined)).toBe("gravitre")
    expect(mobileCallbackScheme("gravitre-qa")).toBe("gravitre-qa")
    expect(mobileCallbackScheme(" gravitre-qa ")).toBe("gravitre-qa")
    expect(mobileCallbackScheme("evil-app")).toBe("gravitre")
  })
})
