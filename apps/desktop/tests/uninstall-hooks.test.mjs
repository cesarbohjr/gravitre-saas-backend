import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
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
