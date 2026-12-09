/** Local browser qualification; resolves the frozen Voice fixture lockfile. */
import { createHash } from "node:crypto"
import { execFileSync } from "node:child_process"
import { createReadStream, realpathSync, readFileSync, statSync } from "node:fs"
import { createRequire } from "node:module"
import { dirname, join } from "node:path"
import { pathToFileURL } from "node:url"

const require = createRequire(import.meta.url)
const json = path => JSON.parse(readFileSync(path, "utf8"))
const lock = () => json(new URL("./package-lock.json", import.meta.url))
const blocked = code => { throw new Error(code) }
const versionPattern = /^\d+\.\d+\.\d+\.\d+$/

function installed(name, from, expected) {
  let path
  try { path = from.resolve(name + "/package.json") }
  catch { blocked(name + "_missing") }
  const actual = json(path).version
  if (!expected || actual !== expected) blocked(name + "_version_mismatch")
  return path
}

async function digest(executable) {
  const hash = createHash("sha256")
  for await (const chunk of createReadStream(executable)) hash.update(chunk)
  return hash.digest("hex")
}

export async function qualifyNativeReferenceRunner() {
  const entries = lock().packages
  const expectedPlaywright = entries?.["node_modules/playwright"]?.version
  const expectedCore = entries?.["node_modules/playwright-core"]?.version
  const playwrightPath = installed("playwright", require, expectedPlaywright)
  const corePath = installed("playwright-core", createRequire(playwrightPath), expectedCore)
  const chromiumPin = json(join(dirname(corePath), "browsers.json")).browsers?.find(b => b.name === "chromium")
  if (!versionPattern.test(chromiumPin?.browserVersion ?? "") || !/^\d+$/.test(chromiumPin?.revision ?? "")) {
    blocked("chromium_pin_missing")
  }
  const { chromium } = require("playwright")
  let executable
  try {
    executable = realpathSync(chromium.executablePath())
    if (!statSync(executable).isFile()) blocked("chromium_executable_missing")
  } catch { blocked("chromium_executable_missing") }
  let rawVersion
  try {
    rawVersion = execFileSync(executable, ["--version"],
      { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], timeout: 5000, maxBuffer: 4096 })
  } catch { blocked("chromium_version_probe_failed") }
  const reported = rawVersion.match(/^(?:Chromium|Google Chrome(?: for Testing)?) (\d+\.\d+\.\d+\.\d+)(?:[ \r\n]|$)/)?.[1]
  if (reported !== chromiumPin.browserVersion) blocked("chromium_version_mismatch")
  return {
    chromium, executable,
    evidence: {
      playwrightVersion: expectedPlaywright, playwrightCoreVersion: expectedCore,
      chromiumVersion: reported, chromiumRevision: chromiumPin.revision,
      chromiumExecutableSha256: await digest(executable),
      launchMode: "explicit_full_chromium_executable",
    },
  }
}

export async function launchNativeReferenceBrowser(options = {}) {
  const runner = await qualifyNativeReferenceRunner()
  const browser = await runner.chromium.launch({ ...options, executablePath: runner.executable })
  if (browser.version() !== runner.evidence.chromiumVersion) {
    await browser.close()
    blocked("launched_browser_version_mismatch")
  }
  return { browser, runnerPin: runner.evidence }
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  try {
    const { evidence } = await qualifyNativeReferenceRunner()
    console.log(JSON.stringify({ status: "VERSION_PROBE_PASSED", ...evidence }))
  } catch (error) {
    // Expected qualification failures are fixed codes, not external paths or blobs.
    const reason = /^[a-z_-]+$/.test(error.message) ? error.message : "unexpected_preflight_error"
    console.error(JSON.stringify({ status: "BLOCKED", reason }))
    process.exitCode = 1
  }
}
