import test from "node:test"
import assert from "node:assert/strict"
import { nativeReferenceTiming, screenNativeReferenceTrial, summarizeNativeReferenceTiming } from "./native-reference-screening.mjs"

function trial() {
  return {
    localSamples: [{ rms: .02 }],
    stats: [{ type: "outbound-rtp", packetsSent: 1 }], inbound: [{ packetsReceived: 1 }],
    server: [{ boundary: "server_input" }, { boundary: "server_output" },
      { boundary: "marker_committed", marker: 1, monotonicMs: 1050 },
      { boundary: "marker_committed", marker: 2, monotonicMs: 1250 },
      { boundary: "producer_cancelled", monotonicMs: 1251 },
      { boundary: "interrupt_forwarded", monotonicMs: 1252 },
      { boundary: "track_interrupt_after_native", monotonicMs: 1253 }],
    firstAudioMs: 600, secondAudioMs: 500, interruptPerfMs: 200,
    clockSync: { rttMs: 2, offsetMs: 1000, uncertaintyMs: 1 },
    oldToneAfterSecond: false, interruptResidualMs: 300, secondToneSpanMs: 1500, secondGapMs: 100,
  }
}

test("keeps the original native reference screening bounds", () => {
  assert.deepEqual(screenNativeReferenceTrial(trial()), [])
  assert.deepEqual(screenNativeReferenceTrial({ ...trial(), interruptResidualMs: 301, secondGapMs: 101,
    secondToneSpanMs: 1499, oldToneAfterSecond: true }), ["cross-reply audio",
    "synthetic interruption exceeds 300 ms screening bound", "incomplete second tone",
    "synthetic tone gap exceeds 100 ms screening bound"])
})

test("missing, non-finite, string and negative measurements fail instead of coercing to zero", () => {
  for (const value of [null, undefined, NaN, Infinity, -1, "10"]) {
    const failures = screenNativeReferenceTrial({ ...trial(), interruptResidualMs: value,
      secondGapMs: value, secondToneSpanMs: value, oldToneAfterSecond: undefined })
    assert.equal(failures.length, 4)
    assert.ok(failures.every(reason => reason.startsWith("missing")))
  }
})

test("attributes stages without substituting estimates for acoustic evidence", () => {
  const t = trial()
  assert.deepEqual(nativeReferenceTiming(t), { inputToMarkerEstimateMs: 50, clockUncertaintyMs: 1,
    markerToProducerCancelMs: 1, producerCancelToNativeClearMs: 2, browserResidualMs: 300 })
  t.server.push({ boundary: "marker_committed", marker: 2, monotonicMs: 1220 })
  assert.deepEqual(summarizeNativeReferenceTiming([t]).inputToMarkerEstimateMs,
    { observations: 0, p50: null, p95: null })
  assert.equal(nativeReferenceTiming({ ...trial(), clockSync: { offsetMs: 1000 } }).inputToMarkerEstimateMs, null)
})
