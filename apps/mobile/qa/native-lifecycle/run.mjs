#!/usr/bin/env node
/**
 * Native sign-in lifecycle qualification runner for the Gravitre phone app: disposable QA builds only.
 *
 *   pnpm qa:native-lifecycle -- --platform ios|android|all [--out report.json]
 *
 * Needs a QA profile in the environment (VITE_GRAVITRE_PROFILE=qa with non-production
 * VITE_GRAVITRE_QA_APP_BASE / VITE_GRAVITRE_QA_API_BASE) and refuses anything else.
 *
 * For each platform it first checks the native prerequisites. A missing prerequisite is reported as
 * "blocked" with what is missing; nothing is ever reported as passed without having run natively.
 * The browser tier (the same four cases against the real App in jsdom) runs everywhere and is
 * reported separately as browser evidence, never as native evidence.
 *
 * The report holds only statuses, check names, counts and origins: no token, refresh token or verifier.
 * Exit code: 0 only when every requested platform passed natively; 2 when any is blocked; 1 on a failure;
 * 3 when the profile is refused.
 */
import { execFileSync, spawnSync } from "node:child_process"
import { existsSync, writeFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

const here = dirname(fileURLToPath(import.meta.url))
const app = join(here, "..", "..")
const CASES = ["cold_callback_after_restart", "one_time_redemption", "sign_out_then_relaunch", "qa_production_origin_separation"]
const PRODUCTION_ORIGINS = ["https://gravitre.app", "https://api.gravitre.app", "https://www.gravitre.app"]

function arg(name, fallback) {
  const i = process.argv.indexOf(`--${name}`)
  return i > -1 ? process.argv[i + 1] : fallback
}

function have(cmd, args = ["--version"]) {
  try { execFileSync(cmd, args, { stdio: "ignore", timeout: 20_000 }); return true } catch { return false }
}

function rustTargets() {
  try { return execFileSync("rustup", ["target", "list", "--installed"], { encoding: "utf8", timeout: 20_000 }).split("\n").filter(Boolean) } catch { return [] }
}

/** Refuses a run that could touch production. Returns a reason, or null when the QA profile is acceptable. */
function profileRefusal(env) {
  if (env.VITE_GRAVITRE_PROFILE !== "qa") return "VITE_GRAVITRE_PROFILE must be qa: this harness never runs against a production build."
  for (const key of ["VITE_GRAVITRE_QA_APP_BASE", "VITE_GRAVITRE_QA_API_BASE"]) {
    const value = env[key]
    if (!value) return `${key} is not set.`
    let origin
    try { origin = new URL(value).origin } catch { return `${key} is not a URL.` }
    if (!origin.startsWith("https://") && !origin.startsWith("http://localhost") && !origin.startsWith("http://127.0.0.1")) return `${key} must be https (or a loopback address).`
    if (PRODUCTION_ORIGINS.includes(origin)) return `${key} points at production.`
  }
  return null
}

function probe(platform) {
  const targets = rustTargets()
  const missing = []
  if (platform === "ios") {
    if (process.platform !== "darwin") missing.push("macOS host (iOS builds and simulators need Xcode on macOS)")
    else {
      if (!have("xcrun", ["simctl", "help"])) missing.push("Xcode command line tools with simctl")
      if (!have("xcodebuild", ["-version"])) missing.push("Xcode (xcodebuild)")
    }
    if (!targets.some((t) => t.endsWith("apple-ios-sim") || t.endsWith("apple-ios"))) missing.push("Rust iOS targets (rustup target add aarch64-apple-ios-sim)")
    if (!existsSync(join(app, "src-tauri", "gen", "apple"))) missing.push("generated iOS project (src-tauri/gen/apple: run tauri ios init on the runner)")
  } else {
    const sdk = process.env.ANDROID_HOME || process.env.ANDROID_SDK_ROOT
    if (!sdk || !existsSync(sdk)) missing.push("Android SDK (ANDROID_HOME)")
    if (!process.env.NDK_HOME || !existsSync(process.env.NDK_HOME)) missing.push("Android NDK (NDK_HOME)")
    if (!have("adb", ["version"])) missing.push("adb on PATH")
    if (!have("emulator", ["-version"])) missing.push("Android emulator on PATH")
    // The emulator won't boot an x86_64 image without hardware acceleration (KVM on Linux).
    if (process.platform === "linux" && !existsSync("/dev/kvm")) missing.push("hardware acceleration for the emulator (/dev/kvm)")
    if (!targets.some((t) => t.endsWith("linux-android"))) missing.push("Rust Android targets (rustup target add aarch64-linux-android)")
    if (!existsSync(join(app, "src-tauri", "gen", "android"))) missing.push("generated Android project (src-tauri/gen/android: run tauri android init on the runner)")
  }
  return missing
}

function nativeResult(platform) {
  const missing = probe(platform)
  if (missing.length) {
    return { platform, status: "blocked", missing, cases: CASES.map((id) => ({ id, status: "blocked" })) }
  }
  // Every prerequisite is present, but the native driver (deep links and restarts through simctl/adb,
  // read back from the QA build) has not been qualified on a real runner yet. Reported as blocked, never
  // as passed, until that driver runs these same cases on a device or simulator.
  return {
    platform, status: "blocked",
    missing: ["native driver for this platform, qualified on an attached runner (not available on this commit)"],
    cases: CASES.map((id) => ({ id, status: "blocked" })),
  }
}

function browserTier() {
  const run = spawnSync(join(app, "node_modules", ".bin", "vitest"), ["run", "src/__tests__/native-lifecycle-harness.test.tsx", "--reporter=json"], { cwd: app, encoding: "utf8" })
  try {
    const json = JSON.parse(run.stdout.slice(run.stdout.indexOf("{")))
    const tests = json.testResults.flatMap((f) => f.assertionResults).map((t) => ({ test: t.title, status: t.status === "passed" ? "pass" : "fail" }))
    return { tier: "browser (jsdom, real App, simulated process restart): not native evidence", status: tests.length && tests.every((t) => t.status === "pass") ? "pass" : "fail", tests }
  } catch {
    return { tier: "browser", status: "fail", tests: [], reason: "The browser tier did not produce a readable result." }
  }
}

function commit() {
  try {
    return {
      sha: execFileSync("git", ["rev-parse", "HEAD"], { cwd: app, encoding: "utf8" }).trim(),
      tree: execFileSync("git", ["rev-parse", "HEAD^{tree}"], { cwd: app, encoding: "utf8" }).trim(),
      dirty: execFileSync("git", ["status", "--porcelain", "--", "."], { cwd: app, encoding: "utf8" }).trim() !== "",
    }
  } catch { return null }
}

const refusal = profileRefusal(process.env)
const requested = (arg("platform", "all") === "all" ? ["ios", "android"] : [arg("platform")]).filter((p) => p === "ios" || p === "android")
const report = {
  harness: "gravitre-phone native lifecycle (QA only)",
  generatedAt: new Date().toISOString(),
  host: { os: process.platform, arch: process.arch, node: process.version },
  commit: commit(),
  profile: refusal ? { status: "refused", reason: refusal } : { status: "qa", appBase: new URL(process.env.VITE_GRAVITRE_QA_APP_BASE).origin, apiBase: new URL(process.env.VITE_GRAVITRE_QA_API_BASE).origin },
  native: refusal ? [] : requested.map(nativeResult),
  browser: refusal ? null : browserTier(),
}
const text = JSON.stringify(report, null, 2)
const out = arg("out")
if (out) writeFileSync(out, text + "\n")
process.stdout.write(text + "\n")
if (refusal) process.exit(3)
if (report.browser?.status !== "pass" || report.native.some((n) => n.status === "fail")) process.exit(1)
process.exit(report.native.length && report.native.every((n) => n.status === "pass") ? 0 : 2)
