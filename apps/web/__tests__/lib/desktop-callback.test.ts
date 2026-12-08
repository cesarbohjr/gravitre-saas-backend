import { describe, expect, it } from "vitest"
import { desktopCallbackScheme } from "@/lib/desktop-callback"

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
