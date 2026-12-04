import assert from "node:assert/strict"
import test from "node:test"
import { classifyVoiceInterruption } from "../../apps/web/lib/voice-generation-fence.ts"

test("a delayed stop or cut for an older reply cannot affect current output", () => {
  assert.equal(classifyVoiceInterruption(true, 7, 8), "stale")
  assert.equal(classifyVoiceInterruption(true, 8, 8), "apply")
})

test("a current or not-yet-rendered scoped reply can still be cancelled", () => {
  assert.equal(classifyVoiceInterruption(true, 0, -1), "apply")
  assert.equal(classifyVoiceInterruption(true, 9, 8), "apply")
})

test("strict malformed wire IDs still fail closed; legacy messages are unchanged", () => {
  for (const id of [undefined, null, "", "8", 8.1, -1, NaN, Infinity]) {
    assert.equal(classifyVoiceInterruption(true, id, 8), "invalid")
    assert.equal(classifyVoiceInterruption(false, id, 8), "apply")
  }
})
