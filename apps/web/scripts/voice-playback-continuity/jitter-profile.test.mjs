import assert from "node:assert/strict"
import test from "node:test"
import { jitterDelay, pairedMatrixOptions } from "./jitter-profile.mjs"

test("clean stays at zero and existing uniform math is unchanged", () => {
  assert.equal(jitterDelay("clean", 500, .5, 300), 0)
  assert.equal(jitterDelay("uniform", 500, .5, 300), 150)
})
test("burst switches to the high jitter band and back at exact fixture times", () => {
  assert.equal(jitterDelay("burst", 399, .5, 300), 15)
  assert.equal(jitterDelay("burst", 400, .5, 300), 262.5)
  assert.equal(jitterDelay("burst", 799, .5, 300), 262.5)
  assert.equal(jitterDelay("burst", 800, .5, 300), 15)
})
test("default corpus is unchanged and explicit profiles require enforcement", () => {
  assert.deepEqual(pairedMatrixOptions([], { quick: false, enforce: false }), { jitterProfile: "uniform", seeds: [1,2,3] })
  const cfg = { quick: true, enforce: true }
  assert.deepEqual(pairedMatrixOptions(["--jitter-profile","burst","--seed","3"], cfg), { jitterProfile: "burst", seeds: [3] })
  for (const args of [["--seed","0"],["--seed","2","--seed","3"],["--jitter-profile"],["--jitter-profile","other"]]) {
    assert.throws(() => pairedMatrixOptions(args, cfg))
  }
  assert.throws(() => pairedMatrixOptions(["--seed","2"], { quick: true, enforce: false }))
})
