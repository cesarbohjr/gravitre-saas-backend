import { test } from "node:test"
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

// The desktop app reads the same release file the web /download page serves
// (apps/web/public/desktop/latest.json -> /desktop/latest.json on each profile's own web origin).
// These checks keep the two in step; moving the feed to a new version is a release step, not code.
const here = dirname(fileURLToPath(import.meta.url))
const desktop = join(here, "..")
const feed = JSON.parse(readFileSync(join(desktop, "..", "web", "public", "desktop", "latest.json"), "utf8"))
const VERSION = /^\d+(\.\d+){0,3}$/
const parts = (v) => v.split(".").map((n) => Number.parseInt(n, 10) || 0)
const newer = (a, b) => {
  const x = parts(a), y = parts(b)
  for (let i = 0; i < Math.max(x.length, y.length); i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0)
  return false
}

test("the feed has every field the desktop app reads (src/lib/api.ts desktopRelease)", () => {
  assert.match(feed.version, VERSION)
  assert.match(feed.minimumSupported, VERSION)
  assert.ok(!newer(feed.minimumSupported, feed.version), "minimumSupported can't be newer than version")
  assert.match(feed.releaseUrl, /^https:\/\//)
})

test("the app version is the same in package.json, tauri.conf.json and Cargo.toml", () => {
  const pkg = JSON.parse(readFileSync(join(desktop, "package.json"), "utf8")).version
  const conf = JSON.parse(readFileSync(join(desktop, "src-tauri", "tauri.conf.json"), "utf8")).version
  const cargo = /^version\s*=\s*"([^"]+)"/m.exec(readFileSync(join(desktop, "src-tauri", "Cargo.toml"), "utf8"))?.[1]
  assert.equal(conf, pkg)
  assert.equal(cargo, pkg)
})

test("a build is never older than the minimum the feed requires, or it would refuse to run on release", () => {
  const app = JSON.parse(readFileSync(join(desktop, "package.json"), "utf8")).version
  assert.ok(!newer(feed.minimumSupported, app), `app ${app} is older than minimumSupported ${feed.minimumSupported}`)
})

test("no in-app updater is configured until a signing key and release decision exist", () => {
  const conf = JSON.parse(readFileSync(join(desktop, "src-tauri", "tauri.conf.json"), "utf8"))
  assert.equal(conf.bundle?.createUpdaterArtifacts, false)
  assert.equal(conf.plugins?.updater, undefined)
  assert.doesNotMatch(readFileSync(join(desktop, "src-tauri", "Cargo.toml"), "utf8"), /tauri-plugin-updater/)
})
