import { execFileSync } from "node:child_process"
import { join } from "node:path"
import { it } from "vitest"

// The browser extension can't import the website's component, so it carries a built copy. This fails while that copy is behind.
it("the side panel carries the briefing as it is now", () => {
  execFileSync(process.execPath, [join(__dirname, "..", "..", "..", "..", "scripts", "build-extension-briefing.mjs"), "--check"], { stdio: "pipe" })
}, 60_000)
