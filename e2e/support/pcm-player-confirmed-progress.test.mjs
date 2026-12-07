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
const { createWorkletPcmPlayer, createBufferSourcePcmPlayer } = await import("../../apps/web/lib/voice-pcm-player.ts")
const { loadVoiceWorklet, PCM_WORKLET_MODULE, MIC_WORKLET_MODULE, voiceWorkletUrl } = await import("../../apps/web/lib/voice-worklets.ts")
hook.deregister()

function fixture(options = {}) {
  const posted = []
  let closed = 0
  let disconnected = 0
  let gainDisconnected = 0
  const port = { onmessage: null, fail: false, close() { closed++ },
    postMessage(msg) {
      if (this.fail) throw new Error("closed")
      posted.push(msg)
    },
  }
  globalThis.AudioWorkletNode = class {
    port = port
    connect() {}
    disconnect() { disconnected++ }
  }
  const ctx = { sampleRate: 48000, currentTime: 0, destination: {}, createGain() {
    return { connect() {}, disconnect() { gainDisconnected++ }, gain: {
      value: 1, cancelScheduledValues() {}, setValueAtTime() {}, linearRampToValueAtTime() {},
    } }
  } }
  return { player: createWorkletPcmPlayer(ctx, options), ctx, posted, port,
    cleanup: () => [closed, disconnected, gainDisconnected],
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
  emit({ type: "progress", epoch: 0, played: 12000, frame: 12000 })
  for (const played of [Infinity, NaN, -1, 48000.5, 1e20, "96000"])
    emit({ type: "progress", epoch: 0, played, frame: 24000 })
  assert.equal(player.playedSeconds(), 0.25)
  player.flush()
  assert.deepEqual(posted.at(-1), { type: "flush", epoch: 1, cancelledThrough: 5 })
  emit({ type: "progress", epoch: 0, played: 48000, frame: 48000 })
  assert.equal(player.playedSeconds(), 0)
  player.enqueue(new Int16Array(6000), 24000, 6)
  emit({ type: "progress", epoch: 1, played: 96000, frame: 96000 })
  assert.equal(player.playedSeconds(), 0, "out-of-budget progress is not render evidence")
  emit({ type: "progress", epoch: 1, played: 12000, frame: 96000 })
  assert.equal(player.playedSeconds(), 0.25)
})

test("browser requests the new cache revision for both worklet modules", () => {
  assert.equal(voiceWorkletUrl("pcm-player-processor.js"), "/voice-worklets/pcm-player-processor.js?v=11")
  assert.equal(voiceWorkletUrl("mic-capture-processor.js"), "/voice-worklets/mic-capture-processor.js?v=11")
})

test("a count above the posted audio budget cannot accrue against future packets", () => {
  const { player, emit } = fixture()
  player.enqueue(new Int16Array(2400), 24000, 1)
  emit({ type: "progress", epoch: 0, played: 45000, frame: 45000 })
  player.enqueue(new Int16Array(2400), 24000, 1)
  assert.equal(player.playedSeconds(), 0, "newly queued audio cannot legitimize the invalid receipt")
  emit({ type: "progress", epoch: 0, played: 4800, frame: 46000 })
  assert.equal(player.playedSeconds(), 0.1)
})

test("a rejected transfer leaves the reply generation, posted count and playback inactive", () => {
  const { player, port, posted } = fixture()
  port.fail = true
  assert.throws(() => player.enqueue(new Int16Array(2400), 24000, 2), /closed/)
  assert.equal(player.isActive(), false)
  assert.equal(player.originTime(), null)
  port.fail = false
  player.enqueue(new Int16Array(2400), 24000, 1)
  assert.equal(posted[0].seq, 1)
  assert.equal(posted[0].replyId, 1)
})

test("queued samples and stale or malformed start notifications are not render receipts", () => {
  const starts = []
  const { player, emit } = fixture({ onStarted: t => starts.push(t) })
  emit({ type: "started", epoch: 0, frame: 4800 })
  player.enqueue(new Int16Array(2400), 24000, 1)
  for (const frame of [NaN, -1, 1.25, undefined]) emit({ type: "started", epoch: 0, frame })
  assert.deepEqual(starts, [])
  emit({ type: "started", epoch: 0, frame: 4800 })
  assert.deepEqual(starts, [0.1])
  player.flush()
  emit({ type: "started", epoch: 0, frame: 4800 })
  assert.deepEqual(starts, [0.1])
})

test("only an activity report for exactly the current queue and epoch can drain it", () => {
  const { player, emit } = fixture()
  player.enqueue(new Int16Array(2400), 24000, 1)
  for (const data of [{epoch: 0, seq: 2}, {seq: 1}, {epoch: 1, seq: 1}, {epoch: 0, seq: 0}]) {
    emit({ type: "active", active: false, ...data })
    assert.equal(player.isActive(), true)
  }
  emit({ type: "active", active: false, epoch: 0, seq: 1 })
  assert.equal(player.isActive(), false)
})

test("a failed dispose message still detaches the port and both nodes exactly once", () => {
  const { player, port, cleanup } = fixture()
  player.enqueue(new Int16Array(2400), 24000, 1)
  port.fail = true
  player.dispose()
  player.dispose()
  assert.deepEqual(cleanup(), [1, 1, 1])
  assert.equal(port.onmessage, null)
  assert.equal(player.isActive(), false)
  assert.doesNotThrow(() => player.enqueue(new Int16Array(2400), 24000, 2))
})

test("invalid sample rates never spend a generation or enter the audio queue", () => {
  const { player, posted } = fixture()
  for (const rate of [Infinity, NaN, -1, 0, 500, 1e10, "24000", 22050.25]) {
    player.enqueue(new Int16Array(2400), rate, 99)
  }
  player.enqueue(new Int16Array(2400), 24000, 1)
  assert.equal(posted.length, 1)
  assert.equal(posted[0].replyId, 1)
})

test("one processor failing to load does not downgrade the other processor", async () => {
  globalThis.AudioWorkletNode = class {}
  const requested = []
  const ctx = { audioWorklet: { addModule(url) {
    requested.push(url)
    if (url.includes("mic-capture")) throw new Error("not available")
    return Promise.resolve()
  } } }
  const warn = console.warn
  console.warn = () => {}
  try {
    const player = loadVoiceWorklet(ctx, PCM_WORKLET_MODULE)
    assert.equal(loadVoiceWorklet(ctx, PCM_WORKLET_MODULE), player)
    assert.equal(await loadVoiceWorklet(ctx, MIC_WORKLET_MODULE), false)
    assert.equal(await player, true)
    assert.equal(requested.length, 2)
  } finally { console.warn = warn }
})

test("a partial graph setup disconnects the failed worklet before fallback", () => {
  let closed = 0
  let disconnected = 0
  let gainDisconnected = 0
  globalThis.AudioWorkletNode = class {
    port = { close() { closed++ } }
    connect() { throw new Error("wrong graph") }
    disconnect() { disconnected++ }
  }
  const ctx = { destination: {}, createGain() { return { connect() {}, disconnect() { gainDisconnected++ } } } }
  assert.throws(() => createWorkletPcmPlayer(ctx), /wrong graph/)
  assert.deepEqual([closed, disconnected, gainDisconnected], [1, 1, 1])
})

test("fallback cut never lets previously queued speech start during its fade", () => {
  const sources = []
  const gain = { value: 1, cancelScheduledValues() {}, setValueAtTime() {}, linearRampToValueAtTime() {} }
  const ctx = {
    currentTime: 0, sampleRate: 48000, destination: {},
    createGain: () => ({ gain, connect() {}, disconnect() {} }),
    createBuffer: () => ({ copyToChannel() {} }),
    createBufferSource() {
      const source = { connect() {}, disconnect() { this.disconnected = true },
        start(at) { this.startAt = at }, stop(at) { this.stopAt = at } }
      sources.push(source)
      return source
    },
  }
  const player = createBufferSourcePcmPlayer(ctx)
  player.enqueue(new Int16Array(480), 48000, 1)
  player.enqueue(new Int16Array(480), 48000, 1)
  ctx.currentTime = (sources[0].startAt + sources[1].startAt) / 2
  const cut = ctx.currentTime
  player.flush()
  assert.ok(sources[0].stopAt > cut, "already-started speech retains its short fade")
  assert.ok(sources[1].startAt > cut)
  assert.equal(sources[1].stopAt, cut, "generation cut must supersede any future start")
  assert.equal(sources[1].disconnected, true)
  assert.equal(player.playedSeconds(), 0)
  player.enqueue(new Int16Array(480), 48000, 1)
  assert.equal(sources.length, 2, "cancelled generation remains fenced")
  player.enqueue(new Int16Array(480), 48000, 2)
  assert.equal(sources.length, 3, "fresh reply remains playable")
  player.dispose()
})
