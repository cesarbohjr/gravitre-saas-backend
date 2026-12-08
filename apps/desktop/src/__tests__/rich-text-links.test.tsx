// @vitest-environment jsdom
import { act } from "react"
import { createRoot } from "react-dom/client"
import { describe, expect, it } from "vitest"
import { RichText } from "../components/RichText"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

function render(text: string) {
  const el = document.createElement("div")
  const root = createRoot(el)
  act(() => root.render(<RichText text={text} />))
  return el
}

describe("RichText links from answers", () => {
  it("keeps plain https links as links", () => {
    const el = render("See [the run](https://gravitre.app/runs/1).")
    expect(el.querySelector("a")?.getAttribute("href")).toBe("https://gravitre.app/runs/1")
  })

  it("shows unsafe links as text only", () => {
    const el = render("[cheap](http://evil.example/x) and [login](https://user:pw@gravitre.app.evil.example/)")
    expect(el.querySelectorAll("a")).toHaveLength(0)
    expect(el.textContent).toContain("cheap")
    expect(el.textContent).toContain("login")
  })
})
