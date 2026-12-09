import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { test } from "node:test"

// The QA package config must build the QA profile, so a QA package can't be built as production by
// leaving out an environment variable. (StartupGate refuses a mismatch at startup as well.)
const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8")

test("tauri.qa.conf.json runs the QA build, which sets VITE_GRAVITRE_PROFILE=qa", () => {
  const conf = JSON.parse(read("src-tauri/tauri.qa.conf.json"))
  assert.equal(conf.identifier, "app.gravitre.desktop.qa")
  assert.equal(conf.build?.beforeBuildCommand, "pnpm build:qa")
  assert.match(JSON.parse(read("package.json")).scripts["build:qa"], /vite build --mode qa/)
  assert.match(read("vite.config.ts"), /if \(mode === "qa"\) process\.env\.VITE_GRAVITRE_PROFILE = "qa"/)
})

test("the production config keeps the production identifier and build", () => {
  const conf = JSON.parse(read("src-tauri/tauri.conf.json"))
  assert.equal(conf.identifier, "app.gravitre.desktop")
  assert.equal(conf.build.beforeBuildCommand, "pnpm build")
})
