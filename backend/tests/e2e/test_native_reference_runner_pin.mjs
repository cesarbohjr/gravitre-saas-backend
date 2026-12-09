import assert from "node:assert/strict"
import { spawnSync } from "node:child_process"
import { createHash } from "node:crypto"
import { chmodSync, copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { pathToFileURL } from "node:url"
import { test } from "node:test"

const fixtureVersion = "149.0.7827.55"
function sandbox(t, overrides = {}) {
  const dir = mkdtempSync(join(tmpdir(), "voice-pin-fixture-"))
  t.after(() => rmSync(dir,{recursive:true,force:true}))
  const main = join(dir,"native_reference_runner_pin.mjs")
  copyFileSync(new URL("./native_reference_runner_pin.mjs",import.meta.url),main)
  copyFileSync(new URL("./package-lock.json",import.meta.url),join(dir,"package-lock.json"))
  const lock = JSON.parse(readFileSync(join(dir,"package-lock.json"),"utf8")).packages
  const exe = join(dir,"stub_chromium")
  writeFileSync(exe,`#!/bin/sh\nprintf '%s\\n' 'Chromium ${overrides.binaryVersion ?? fixtureVersion}'\n`)
  chmodSync(exe,0o700)
  for (const name of ["playwright","playwright-core"]) {
    const pkg = join(dir,"node_modules",name)
    mkdirSync(pkg,{recursive:true})
    writeFileSync(join(pkg,"package.json"), JSON.stringify({name,
      version: overrides[name] ?? lock["node_modules/"+name].version,main:"index.cjs"}))
    if (name === "playwright-core") {
      writeFileSync(join(pkg,"browsers.json"), JSON.stringify({browsers:[
        {name:"chromium",browserVersion:fixtureVersion,revision:"1234"}]}))
    } else {
      writeFileSync(join(pkg,"index.cjs"),`exports.chromium={executablePath:()=>${JSON.stringify(overrides.missingPath?exe+".missing":exe)},
        launch:({executablePath})=>{ if(executablePath!==${JSON.stringify(exe)}) throw Error("wrong binary")
          return {version:()=>${JSON.stringify(overrides.launchedVersion ?? fixtureVersion)},close:()=>{}}
        }}\n`)
    }
  }
  return {main,exe}
}
const run = main => spawnSync(process.execPath,[main],{encoding:"utf8",timeout:10000})

test("local CLI records deterministic fixture pins, and wrapper uses attested executable",async t=>{
  const {main,exe}=sandbox(t)
  const processResult=run(main)
  assert.equal(processResult.status,0,processResult.stderr)
  const result=JSON.parse(processResult.stdout)
  assert.equal(result.status,"VERSION_PROBE_PASSED")
  assert.equal(result.playwrightVersion,"1.61.1")
  assert.equal(result.playwrightCoreVersion,"1.61.1")
  assert.equal(result.chromiumRevision,"1234")
  assert.equal(result.chromiumVersion,fixtureVersion)
  assert.equal(result.chromiumExecutableSha256,createHash("sha256").update(readFileSync(exe)).digest("hex"))
  assert.equal(result.launchMode,"explicit_full_chromium_executable")
  const runner=await import(pathToFileURL(main).href)
  const {browser,runnerPin}=await runner.launchNativeReferenceBrowser({executablePath:"not-the-pinned-path"})
  assert.equal(browser.version(),fixtureVersion)
  assert.equal(runnerPin.chromiumExecutableSha256,result.chromiumExecutableSha256)
})

for (const [overrides,reason] of [
  [{playwright:"1.62.1"},"playwright_version_mismatch"],
  [{"playwright-core":"1.62.1"},"playwright-core_version_mismatch"],
  [{missingPath:true},"chromium_executable_missing"],
  [{binaryVersion:"141.0.0.0"},"chromium_version_mismatch"],
]) {
  test("CLI blocks "+reason,t=>{
    const result=run(sandbox(t,overrides).main)
    assert.equal(result.status,1)
    assert.equal(result.stdout,"")
    assert.deepEqual(JSON.parse(result.stderr),{status:"BLOCKED",reason})
  })
}

test("browser handshake must agree with the earlier executable probe",async t=>{
  const {main}=sandbox(t,{launchedVersion:"141.0.0.0"})
  const runner=await import(pathToFileURL(main).href)
  await assert.rejects(runner.launchNativeReferenceBrowser(),/launched_browser_version_mismatch/)
})
