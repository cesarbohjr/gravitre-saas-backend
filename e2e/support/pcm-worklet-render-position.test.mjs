import test from "node:test"
import assert from "node:assert/strict"

let Processor
globalThis.AudioWorkletProcessor = class {
  constructor() { this.port = { messages: [], postMessage(msg) { this.messages.push(msg) } } }
}
globalThis.registerProcessor = (name, klass) => {
  assert.equal(name, "gravitre-pcm-player")
  Processor = klass
}
globalThis.sampleRate = 44100
globalThis.currentFrame = 0
await import("../../apps/web/public/voice-worklets/pcm-player-processor.js")

const quantum = 128
function make() {
  globalThis.currentFrame = 0
  const proc = new Processor({ processorOptions: { initialLeadS: 0, fadeS: 0 } })
  send(proc, 0, 1, 1)
  return proc
}
function send(proc, epoch, seq, replyId) {
  const pcm = Int16Array.from({ length: 8 * quantum }, (_, i) => (Math.floor(i / quantum) + 1) * 2000)
  proc.onMessage({ type: "pcm", pcm, sampleRate, epoch, seq, replyId })
}
function render(proc, frame, size = quantum) {
  globalThis.currentFrame = frame
  const audio = [new Float32Array(size), new Float32Array(size)]
  const keep = proc.process([], [audio])
  assert.deepEqual(audio[0], audio[1])
  return { data: audio[0], keep }
}

test("same-frame callback returns the same audible block without consuming or counting it twice", () => {
  const proc = make()
  const first = render(proc, 0).data
  const { playedFrames, buffered } = proc.queue
  const messages = proc.port.messages.length
  assert.ok(first.some(x => x > 0))
  assert.deepEqual(render(proc, 0).data, first)
  assert.equal(proc.queue.playedFrames, playedFrames)
  assert.equal(proc.queue.buffered, buffered)
  assert.equal(proc.port.messages.length, messages)
  const next = render(proc, quantum).data
  const control = make()
  render(control, 0)
  assert.deepEqual(next, render(control, quantum).data)
  assert.equal(proc.queue.playedFrames, playedFrames + quantum)
})

test("flush invalidates the repeated quantum without consuming the replacement reply or extending the fade", () => {
  const proc = make()
  const old = render(proc, 0).data
  proc.onMessage({ type: "flush", epoch: 1, cancelledThrough: 1 })
  send(proc, 1, 2, 2)
  const { playedFrames, buffered } = proc.queue
  const messages = proc.port.messages.length
  assert.notDeepEqual(old, render(proc, 0).data)
  assert.ok(render(proc, 0).data.every(x => x === 0))
  assert.equal(proc.queue.playedFrames, playedFrames)
  assert.equal(proc.queue.buffered, buffered)
  assert.equal(proc.port.messages.length, messages)
  const next = render(proc, quantum).data
  assert.deepEqual(render(proc, quantum).data, next)
  assert.ok(proc.port.messages.filter(m => m.type === "started").length <= 2)
})

test("backwards or partly overlapping callbacks cannot drain the queue or substitute an old block", () => {
  const proc = make()
  render(proc, 0)
  render(proc, quantum)
  const { playedFrames, buffered } = proc.queue
  for (const frame of [0, 64, quantum + 32]) assert.ok(render(proc, frame).data.every(x => x === 0))
  assert.ok(render(proc, quantum, 64).data.every(x => x === 0))
  assert.equal(proc.queue.playedFrames, playedFrames)
  assert.equal(proc.queue.buffered, buffered)
  render(proc, 2 * quantum)
  assert.equal(proc.queue.playedFrames, playedFrames + quantum)
})

test("same-frame callback during rebuffer does not create another underrun or active message", () => {
  const proc = make()
  for (let frame = 0; frame < 16 * quantum; frame += quantum) render(proc, frame)
  const { playedFrames, underruns, rebufferFrames } = proc.queue
  const messages = proc.port.messages.length
  render(proc, 15 * quantum)
  assert.equal(proc.queue.playedFrames, playedFrames)
  assert.equal(proc.queue.underruns, underruns)
  assert.equal(proc.queue.rebufferFrames, rebufferFrames)
  assert.equal(proc.port.messages.length, messages)
})

test("dispose stops the callback even when the render position repeats", () => {
  const proc = make()
  render(proc, 0)
  const oldQueue = proc.queue
  const played = oldQueue.playedFrames
  const messages = proc.port.messages.length
  proc.onMessage({ type: "dispose" })
  assert.equal(render(proc, 0).keep, false)
  assert.equal(proc.queue, null)
  assert.equal(proc.resampler, null)
  assert.equal(proc.renderQuantum, null)
  assert.equal(oldQueue.playedFrames, played)
  assert.equal(proc.port.messages.length, messages)
})

test("worklet confirms the initial block and then reports rendered progress at bounded cadence", () => {
  const proc = make()
  render(proc, 0)
  assert.equal(proc.port.messages.find(m => m.type === "progress")?.played, quantum)
  globalThis.currentFrame = quantum
  send(proc, 0, 2, 1)
  for (let frame = quantum; frame < 16 * quantum; frame += quantum) render(proc, frame)
  const progress = proc.port.messages.filter(m => m.type === "progress")
  assert.ok(progress.length >= 2)
  assert.ok(progress[1].played - progress[0].played <= Math.round(sampleRate * 0.025) + quantum)
})

test("startup receipt identifies the first played sample inside a render quantum", () => {
  globalThis.currentFrame = 0
  const leadFrames = 75
  const proc = new Processor({ processorOptions: { initialLeadS: leadFrames / sampleRate, fadeS: 0 } })
  send(proc, 0, 1, 1)
  const { data } = render(proc, 0)
  assert.equal(data.findIndex(value => value !== 0), leadFrames)
  const starts = () => proc.port.messages.filter(message => message.type === "started")
  assert.deepEqual(starts(), [{ type: "started", frame: leadFrames, epoch: 0 }])
  render(proc, 0)
  assert.equal(starts().length, 1)
  proc.onMessage({ type: "flush", epoch: 1, cancelledThrough: 1 })
  globalThis.currentFrame = quantum
  send(proc, 1, 2, 2)
  render(proc, quantum)
  assert.deepEqual(starts().at(-1), { type: "started", frame: quantum + leadFrames, epoch: 1 })
})

test("empty or invalid PCM does not advance sequence or retire a still-audible reply", () => {
  const proc = make()
  render(proc, 0)
  const before = { seq: proc.seq, highest: proc.highestReply, buffered: proc.queue.buffered }
  for (const [pcm, rate] of [
    [new Int16Array(), 24000],
    [new Float32Array(240), 24000],
    [new Int16Array(240), -1],
    [new Int16Array(240), "24000"],
    [new Int16Array(240), Infinity],
  ]) {
    proc.onMessage({ type: "pcm", pcm, sampleRate: rate, epoch: 0, seq: 2, replyId: 20 })
    assert.deepEqual({ seq: proc.seq, highest: proc.highestReply, buffered: proc.queue.buffered }, before)
  }
  send(proc, 0, 2, 1)
  assert.equal(proc.seq, 2)
  assert.equal(proc.highestReply, 1)
  assert.ok(proc.queue.buffered > before.buffered)
})

test("omitted legacy sample rate remains supported without admitting malformed explicit rates", () => {
  globalThis.currentFrame = 0
  const proc = new Processor({ processorOptions: { initialLeadS: 0, fadeS: 0 } })
  const pcm = new Int16Array(960).fill(2000)
  proc.onMessage({ type: "pcm", pcm, sampleRate: null, epoch: 0, seq: 1 })
  assert.equal(proc.resampler, null)
  proc.onMessage({ type: "pcm", pcm, epoch: 0, seq: 1 })
  assert.equal(proc.resampler.inRate, 16000)
  assert.ok(render(proc, 0).data.some(value => value > 0))
})

test("a replacement reply cannot enter the current audio epoch without a flush", () => {
  const proc = make()
  const firstBlock = render(proc, 0).data
  assert.ok(firstBlock.some(value => value > 0))
  const before = {
    seq: proc.seq, reply: proc.highestReply, buffered: proc.queue.buffered,
    played: proc.queue.playedFrames, resampled: proc.resampler.outCount,
    messages: proc.port.messages.length,
  }
  const replacement = new Int16Array(8 * quantum).fill(-14000)
  proc.onMessage({ type: "pcm", pcm: replacement, sampleRate, epoch: 0, seq: 2, replyId: 2 })
  assert.deepEqual({
    seq: proc.seq, reply: proc.highestReply, buffered: proc.queue.buffered,
    played: proc.queue.playedFrames, resampled: proc.resampler.outCount,
    messages: proc.port.messages.length,
  }, before)
  send(proc, 0, 2, 1) // same sequence is usable by the admitted reply
  assert.equal(proc.seq, 2)
  assert.ok(render(proc, quantum).data.some(value => value > 0))

  proc.onMessage({ type: "flush", epoch: 1, cancelledThrough: 1 })
  send(proc, 1, 3, 1) // the cancelled reply cannot reclaim the new epoch
  assert.equal(proc.seq, 2)
  proc.onMessage({ type: "pcm", pcm: replacement, sampleRate, epoch: 1, seq: 3, replyId: 2 })
  assert.equal(proc.highestReply, 2)
  const next = render(proc, 2 * quantum).data
  assert.ok(next.some(value => value < 0))
  const firstProgress = proc.port.messages.find(m => m.type === "progress" && m.epoch === 1 && m.played > 0)
  assert.equal(firstProgress.played, quantum)
})
