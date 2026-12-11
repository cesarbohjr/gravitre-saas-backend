import assert from "node:assert/strict"
import { execFileSync } from "node:child_process"
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import test from "node:test"

const conf = JSON.parse(readFileSync(new URL("../src-tauri/tauri.conf.json", import.meta.url), "utf8"))
const qa = JSON.parse(readFileSync(new URL("../src-tauri/tauri.qa.conf.json", import.meta.url), "utf8"))
const hookPath = conf.bundle?.windows?.nsis?.installerHooks
const hooks = hookPath ? readFileSync(new URL(`../src-tauri/${hookPath}`, import.meta.url), "utf8") : ""
const secrets = readFileSync(new URL("../src-tauri/src/secrets.rs", import.meta.url), "utf8")

test("the Windows installer carries the uninstall hooks (the QA build inherits them)", () => {
  assert.equal(hookPath, "windows/uninstall-hooks.nsh")
  assert.equal(qa.bundle?.windows?.nsis?.installerHooks, undefined, "QA overrides nothing, so it removes its own identity's session")
})

test("uninstall removes the saved session through the app binary, never on an update", () => {
  const pre = hooks.slice(hooks.indexOf("!macro NSIS_HOOK_PREUNINSTALL"), hooks.indexOf("!macroend"))
  assert.match(pre, /\$\{If\} \$UpdateMode <> 1/, "updates run the uninstaller with /UPDATE and must keep the session")
  assert.match(pre, /ExecWait '"\$INSTDIR\\\$\{MAINBINARYNAME\}\.exe" --remove-saved-credentials'/)
  // The flag in the hook is the one the binary checks.
  assert.match(secrets, /REMOVE_SAVED_CREDENTIALS_FLAG: &str = "--remove-saved-credentials"/)
})

test("removing credentials doesn't depend on the delete-app-data choice", () => {
  assert.doesNotMatch(hooks, /DeleteAppDataCheckboxState/, "credentials go whatever the person picks for local app data")
})

test("a removal that didn't run or didn't succeed is never reported as done (fail closed)", () => {
  const pre = hooks.slice(hooks.indexOf("!macro NSIS_HOOK_PREUNINSTALL"), hooks.indexOf("!macroend"))
  const exec = pre.search(/^\s*ExecWait /m) // the command line, not a comment that names it
  // ExecWait leaves $0 as it was when the binary can't be started: preset a failure code and clear the error flag first.
  assert.ok(pre.indexOf("StrCpy $0 -1") > -1 && pre.indexOf("StrCpy $0 -1") < exec, "exit code preset to a failure")
  assert.ok(pre.indexOf("ClearErrors") > -1 && pre.indexOf("ClearErrors") < exec, "error flag cleared before the call")
  const after = pre.slice(exec)
  assert.match(after, /\$\{If\} \$\{Errors\}\s+\$\{OrIf\} \$0 <> 0/, "a start failure and a non-zero exit both count as failed")
  // Told to the person, not only in the details log; a silent uninstall (/S) takes the default instead of blocking.
  assert.match(after, /MessageBox MB_ICONEXCLAMATION\|MB_OK "[^"]*Credential Manager[^"]*" \/SD IDOK/)
  assert.doesNotMatch(after, /removed the saved/i, "no success wording")
})

test("the hook compiles with makensis (when the compiler is installed)", (t) => {
  try {
    execFileSync("makensis", ["-VERSION"], { stdio: "ignore" })
  } catch {
    t.skip("makensis not installed")
    return
  }
  const dir = mkdtempSync(join(tmpdir(), "gravitre-nsis-"))
  try {
    writeFileSync(join(dir, "hooks.nsh"), hooks)
    writeFileSync(
      join(dir, "probe.nsi"),
      [
        "Unicode true",
        "!include LogicLib.nsh",
        '!define MAINBINARYNAME "gravitre-desktop"',
        '!define BUNDLEID "app.gravitre.desktop"',
        "Var UpdateMode",
        '!include "hooks.nsh"',
        `OutFile "${join(dir, "probe.exe")}"`,
        `InstallDir "${dir}"`,
        "RequestExecutionLevel user",
        'Section "main"',
        '  WriteUninstaller "$INSTDIR\\uninstall.exe"',
        "SectionEnd",
        'Section "Uninstall"',
        "  StrCpy $UpdateMode 0",
        "  !insertmacro NSIS_HOOK_PREUNINSTALL",
        "SectionEnd",
      ].join("\n"),
    )
    execFileSync("makensis", ["-V2", "-WX", join(dir, "probe.nsi")], { stdio: "pipe" })
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

// The uninstaller's own "delete app data" checkbox (tauri-bundler's NSIS template). Its stock label, "Delete the
// application data", doesn't say what goes; the English language file is replaced to name it. A custom file replaces
// the whole language, so it must define every string the bundler the CLI ships uses (tauri-bundler 2.10.4 in
// @tauri-apps/cli 2.12.4; the lockfile pin is checked so an upgrade makes this test ask for a re-check).
const BUNDLER_ENGLISH_KEYS = [
  "addOrReinstall", "alreadyInstalled", "alreadyInstalledLong", "appRunning", "appRunningOkKill",
  "chooseMaintenanceOption", "chooseHowToInstall", "createDesktop", "dontUninstall", "dontUninstallDowngrade",
  "failedToKillApp", "installingWebview2", "newerVersionInstalled", "older", "olderOrUnknownVersionInstalled",
  "silentDowngrades", "unableToUninstall", "uninstallApp", "uninstallBeforeInstalling", "unknown",
  "webview2AbortError", "webview2DownloadError", "webview2DownloadSuccess", "webview2Downloading",
  "webview2InstallError", "webview2InstallSuccess", "deleteAppData",
]
const langPath = conf.bundle?.windows?.nsis?.customLanguageFiles?.English
const english = langPath ? readFileSync(new URL(`../src-tauri/${langPath}`, import.meta.url), "utf8") : ""
const langString = (key) => english.match(new RegExp(`^LangString ${key} \\$\\{LANG_ENGLISH\\} "([^"]*)"$`, "m"))?.[1]

test("the uninstaller's keep/delete choice names what it deletes (English strings replaced, QA inherits)", () => {
  assert.equal(langPath, "windows/English.nsh")
  assert.equal(qa.bundle?.windows?.nsis?.customLanguageFiles, undefined)
  const lock = readFileSync(new URL("../pnpm-lock.yaml", import.meta.url), "utf8")
  assert.match(lock, /^ {2}'@tauri-apps\/cli@2\.12\.4':/m, "CLI moved: re-check the bundler's English keys before changing the pin")
  const keys = [...english.matchAll(/^LangString (\w+) \$\{LANG_ENGLISH\}/gm)].map((m) => m[1])
  assert.deepEqual([...keys].sort(), [...BUNDLER_ENGLISH_KEYS].sort(), "every bundler string, nothing extra")
  const label = langString("deleteAppData")
  assert.ok(label, "deleteAppData defined")
  assert.notEqual(label, "Delete the application data")
  assert.match(label, /settings/i)
  assert.match(label, /cached data/i)
  // One line in a 400 x 25 px (96 dpi) checkbox without word wrap: keep it short enough not to be cut off.
  assert.ok(label.length <= 50, `label fits one line (${label.length} chars)`)
  assert.doesNotMatch(label, /sign.?in|password|credential/i, "the sign-in is removed either way; the box mustn't suggest it keeps it")
})

test("the English strings compile with makensis, warnings as errors (when the compiler is installed)", (t) => {
  try {
    execFileSync("makensis", ["-VERSION"], { stdio: "ignore" })
  } catch {
    t.skip("makensis not installed")
    return
  }
  const dir = mkdtempSync(join(tmpdir(), "gravitre-nsis-lang-"))
  try {
    writeFileSync(join(dir, "English.nsh"), english)
    writeFileSync(
      join(dir, "probe.nsi"),
      [
        "Unicode true",
        "!include MUI2.nsh",
        '!define PRODUCTNAME "Gravitre"',
        '!define VERSION "0.0.0"',
        "Var ExistingVersionKind",
        "Var Webview2DownloadResult",
        "Var Webview2InstallExitCode",
        "!insertmacro MUI_PAGE_INSTFILES",
        '!insertmacro MUI_LANGUAGE "English"',
        '!include "English.nsh"',
        `OutFile "${join(dir, "probe.exe")}"`,
        "RequestExecutionLevel user",
        'Section "main"',
        "  StrCpy $ExistingVersionKind \"\"",
        "  StrCpy $Webview2DownloadResult \"\"",
        "  StrCpy $Webview2InstallExitCode \"\"",
        ...BUNDLER_ENGLISH_KEYS.map((k) => `  DetailPrint "$(${k})"`),
        "SectionEnd",
      ].join("\n"),
    )
    execFileSync("makensis", ["-V2", "-WX", join(dir, "probe.nsi")], { stdio: "pipe" })
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})
