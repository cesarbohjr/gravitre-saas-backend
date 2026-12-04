import test from "node:test"
import assert from "node:assert/strict"
import { registerHooks } from "node:module"
import { existsSync } from "node:fs"
import { fileURLToPath } from "node:url"

// Load the actual browser player under Node without a mock implementation.
const hook = registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith("@/")) {
      const relative = specifier.slice(2)
      const url = new URL(`../../apps/web/${relative}`, import.meta.url)
      return nextResolve(existsSync(fileURLToPath(url)) ? url.href : url.href + ".ts", context)
    }
    return nextResolve(specifier, context)
  },
})
const { createWorkletPcmPlayer } = await import("../../apps/web/lib/voice-pcm-player.ts")
const { voiceWorkletUrl } = await import("../../apps/web/lib/voice-worklets.ts")
hook.deregister()

function fixture() {
  const posted = []
  const port = { onmessage: null, postMessage(msg) { posted.push(msg) } }
  globalThis.AudioWorkletNode = class {
    port = port
    connect() {}
    disconnect() {}
  }
  const ctx = { sampleRate: 48000, currentTime: 0, destination: {}, createGain() {
    return { connect() {}, disconnect() {}, gain: {
      value: 1, cancelScheduledValues() {}, setValueAtTime() {}, linearRampToValueAtTime() {},
    } }
  } }
  return { player: createWorkletPcmPlayer(ctx), ctx, posted,
    emit: (data) => port.onmessage?.({ data }) }
}

test("starved, re-priming or merely queued speech does not advance the heard boundary", () => {
  const { player, ctx, emit } = fixture()
  player.enqueue(new Int16Array(24000), 24000, 1)
  emit({ type: "progress", epoch: 0, played: 24000, frame: 48000, buffered_frames: 0 })
  ctx.currentTime = 1.1
  assert.equal(player.playedSeconds(), 0.5)
  player.enqueue(new Int16Array(24000), 24000, 1)
  ctx.currentTime = 2.5
  assert.equal(player.playedSeconds(), 0.5)
  emit({ type: "progress", epoch: 0, played: 36000, frame: 120000 })
  assert.equal(player.playedSeconds(), 0.75)
})

test("malformed and stale reports cannot make a reply heard or restore a cancelled reply", () => {
  const { player, emit, posted } = fixture()
  player.enqueue(new Int16Array(24000), 24000, 5)
  emit({ type: "progress", epoch: 0, played: 12000 })
  for (const played of [Infinity, NaN, -1, 48000.5, 1e20, "96000"])
    emit({ type: "progress", epoch: 0, played })
  assert.equal(player.playedSeconds(), 0.25)
  player.flush()
  assert.deepEqual(posted.at(-1), { type: "flush", epoch: 1, cancelledThrough: 5 })
  emit({ type: "progress", epoch: 0, played: 48000 })
  assert.equal(player.playedSeconds(), 0)
  player.enqueue(new Int16Array(6000), 24000, 6)
  emit({ type: "progress", epoch: 1, played: 96000 })
  assert.equal(player.playedSeconds(), 0.25)
})

test("browser requests the new cache revision for both worklet modules", () => {
  assert.equal(voiceWorkletUrl("pcm-player-processor.js"), "/voice-worklets/pcm-player-processor.js?v=8")
  assert.equal(voiceWorkletUrl("mic-capture-processor.js"), "/voice-worklets/mic-capture-processor.js?v=8")
})
