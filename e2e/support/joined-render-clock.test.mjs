import test from "node:test"
import assert from "node:assert/strict"
import { joinedClockFault } from "./joined-render-clock.ts"

const rate = 44_100
const w = (startFrame, sequence, inputFrames = 128) => ({
  startFrame, sequence, inputFrames, renderTime: startFrame / rate,
})
const a = w(114944, 0)
const issue = (entry) => joinedClockFault(a, entry, 128, rate)
test("real quantum advance and an inputless quantum are still measured", () => {
  assert.equal(joinedClockFault(undefined, a, 128, rate), null)
  assert.equal(issue(w(115072, 1, 0)), null)
})
test("repeat frame remains fatal even when the worklet callback count advances", () => {
  const evidence = issue(w(114944, 1))
  assert.equal(evidence.kind, "repeated_render_frame")
  assert.equal(evidence.last.startFrame, evidence.current.startFrame)
  assert.equal(evidence.current.sequence, evidence.last.sequence + 1)
})
test("a missing or replayed worklet message is not mistaken for clock continuity", () => {
  for (const sequence of [0, 2]) assert.equal(issue(w(115072, sequence)).kind, "worklet_sequence_discontinuity")
  assert.equal(joinedClockFault(undefined, w(114944, 1), 128, rate).kind, "worklet_sequence_discontinuity")
})
test("gaps and backwards time are not repaired or rebased", () => {
  assert.equal(issue(w(115200, 1)).kind, "render_frame_discontinuity")
  assert.equal(issue(w(114816, 1)).kind, "render_clock_reversed")
})
test("clock disagreement or malformed metadata cannot certify a render", () => {
  assert.equal(issue({ ...w(115072, 1), renderTime: 0 }).kind, "clock_disagreement")
  assert.equal(issue(w(115072, 1, 127)).kind, "invalid_metadata")
})
