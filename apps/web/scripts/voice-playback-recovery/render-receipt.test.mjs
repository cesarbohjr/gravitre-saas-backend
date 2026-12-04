import { readFileSync } from "node:fs"
import { stripTypeScriptTypes } from "node:module"
import { runInNewContext } from "node:vm"
import { test } from "node:test"
import assert from "node:assert/strict"
const file = new URL("../../lib/voice-render-receipt.ts", import.meta.url)
const js = stripTypeScriptTypes(readFileSync(file, "utf8").replace("export function", "function"))
const create = runInNewContext(js + "\ncreateVoiceRenderReceipt")
test("scheduling alone is not a report; render receipt removes callback delivery delay once", () => {
  const r = create()
  assert.equal(r.complete(1, 10.2, 10.3, 1300), null)
  r.arm(1000, 10, 1)
  assert.equal(Math.round(r.complete(1, 10.2, 10.3, 1300)), 200)
  assert.equal(r.complete(1, 10.2, 10.3, 1300), null)
})
test("a flush, previous epoch, or pre-enqueue signal cannot prove a replacement reply", () => {
  const r = create()
  r.arm(1000, 10, 1)
  r.invalidate()
  assert.equal(r.complete(1, 10.2, 10.3, 1300), null)
  r.reset()
  r.arm(2000, 11, 2)
  assert.equal(r.complete(1, 11.1, 11.2, 2200), null)
  assert.equal(r.complete(2, 10.99, 11.2, 2200), null)
  assert.equal(Math.round(r.complete(2, 11.1, 11.2, 2200)), 100)
})
test("socket sends telemetry only from the isolated worklet render callback", () => {
  const src = readFileSync(new URL("../../hooks/use-voice-duplex-session.ts", import.meta.url), "utf8")
  assert.match(src, /onStarted: \(renderedAt\) => reportPcmRenderStart\(ctx, renderedAt\)/)
  assert.match(src, /player.kind === "worklet" && !player.isActive\(\)/)
  assert.match(src, /pcmRenderReceiptRef.current.invalidate\(\)/)
  const enqueue = src.slice(src.indexOf("const enqueuePcm"), src.indexOf("const preloadNextAudio"))
  assert.doesNotMatch(enqueue, /encodePipecatPlaybackStarted/)
})
