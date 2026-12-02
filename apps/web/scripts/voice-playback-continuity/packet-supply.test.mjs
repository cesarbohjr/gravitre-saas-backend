import assert from "node:assert/strict"
import test from "node:test"
import { measureSupplyWindow } from "./packet-supply.mjs"

test("attributes startup to packet supply and time above the supply bound", () => {
  const packets = [
    { frame: 4800, byteLength: 1920 },
    { frame: 8640, byteLength: 1920 },
    { frame: 10560, byteLength: 1920 },
  ]
  const result = measureSupplyWindow(packets, 11520, 14400, 48000)
  assert.equal(result.observedStartupMs, 140)
  assert.equal(result.supplyRequiredWaitMs, 40)
  assert.equal(result.startupAboveSupplyBoundMs, 100)
  assert.equal(result.bounds[0].maxSupplyDeficitMs, 0)

  const early = measureSupplyWindow(packets, 5760, 14400, 48000)
  assert.equal(early.bounds[0].maxSupplyDeficitMs, 20)
  assert.equal(early.startupAboveSupplyBoundMs, 0)
})

test("counts complete PCM samples across odd byte splits and stops at the window end", () => {
  const packets = [
    { frame: 100, byteLength: 1 },
    { frame: 101, byteLength: 1919 },
    { frame: 1060, byteLength: 1920 },
    { frame: 4000, byteLength: 1920 },
  ]
  const result = measureSupplyWindow(packets, 101, 1060, 24000)
  assert.equal(result.bounds[0].earliestStartFrame, 101)
  assert.equal(result.bounds[0].maxSupplyDeficitMs, 0)
  assert.equal(result.startupAboveSupplyBoundMs, 0)
})

test("retains missing-onset and invalid-order evidence", () => {
  const packet = { frame: 100, byteLength: 1920 }
  const result = measureSupplyWindow([packet], -1, 1000, 44100)
  assert.equal(result.observedStartupMs, null)
  assert.equal(result.startupAboveSupplyBoundMs, null)
  assert.throws(() => measureSupplyWindow([packet, { ...packet, frame: 99 }], 100, 1000, 44100))
})
