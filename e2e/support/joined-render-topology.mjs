// Provider-free graph isolation. This diagnostic cannot clear any signed PCM,
// physical audio or latency gate, even if all its topology arms are clean.
import { createServer } from "node:http"
import { once } from "node:events"
import { writeFile } from "node:fs/promises"
import { chromium } from "@playwright/test"

const out = process.env.GRAVITRE_RENDER_TOPOLOGY_EVIDENCE
const sourceSha = process.env.GRAVITRE_JOINED_SOURCE_SHA
if (!out || !/^[0-9a-f]{40}$/.test(sourceSha ?? "")) throw Error("Missing exact diagnostic evidence target")

const module = `
class ClockComparison extends AudioWorkletProcessor {
  constructor() {
    super()
    this.previous = null
    this.sequence = 0
  }
  process(inputs, outputs) {
    const output = outputs[0][0]
    const source = inputs[0]?.[0]
    let active = false
    for (let i = 0; i < output.length; i++) {
      output[i] = source?.[i] ?? 0
      if (Math.abs(output[i]) > 0.01) active = true
    }
    const last = this.previous
    const identical = !!last && output.length === last.pcm.length && output.every((v, i) => v === last.pcm[i])
    this.port.postMessage({
      sequence: this.sequence++, frame: currentFrame, frames: output.length,
      time: currentTime, inputFrames: source?.length ?? 0, active, identical,
    })
    this.previous = { pcm: output.slice() }
    return true
  }
}
registerProcessor("gravitre-clock-comparison", ClockComparison)
`

const arms = ["stream-only", "active-recorder", "recorder-plus-input-context", "recorder-after-warmup"]
const repetitions = 6
const server = createServer((_req, res) => {
  res.writeHead(200, { "content-type": "text/html" }).end("<!doctype html><title>Offline clock fixture</title>")
})
server.listen(0, "127.0.0.1")
await once(server, "listening")
const base = `http://127.0.0.1:${server.address().port}`
let browser
try {
  browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] })
  const results = []
  for (let repeat = 0; repeat < repetitions; repeat++) {
    // Rotate to guard against monotonic runner warm-up effects.
    const rotation = repeat % arms.length
    for (const arm of [...arms.slice(rotation), ...arms.slice(0, rotation)]) {
      const context = await browser.newContext({ serviceWorkers: "block" })
      try {
        await context.route("**/*", route => route.request().url() === base + "/" ? route.continue() : route.abort())
        const page = await context.newPage()
        await page.goto(base + "/")
        const result = await page.evaluate(async ({ arm, module }) => {
          const ctx = new AudioContext({ sampleRate: 44100 })
          let input, recorder, outputBlob, recorderStartFrame = null
          let activeAtRecorderStart = null
          try {
            const blob = URL.createObjectURL(new Blob([module], { type: "text/javascript" }))
            try { await ctx.audioWorklet.addModule(blob) } finally { URL.revokeObjectURL(blob) }
            const sink = ctx.createMediaStreamDestination()
            const tone = ctx.createOscillator(), gain = ctx.createGain()
            tone.frequency.value = 713
            gain.gain.value = 0.2
            // Keep ordinary output and the inline witness/recording branch as
            // two sinks, matching the shape of the joined harness.
            tone.connect(gain)
            gain.connect(ctx.destination)
            const witness = new AudioWorkletNode(ctx, "gravitre-clock-comparison", {
              channelCount: 1, channelCountMode: "explicit", outputChannelCount: [1],
            })
            gain.connect(witness).connect(sink)
            const stats = { blocks: 0, active: 0, repeatsIdentical: 0, repeatsDifferent: 0,
              gaps: 0, reversed: 0, sequenceErrors: 0, clockErrors: 0, incomplete: 0 }
            let previous, firstActiveFrame = null
            const frameFaults = []
            const startRecorder = () => {
              recorderStartFrame = Math.round(ctx.currentTime * ctx.sampleRate)
              activeAtRecorderStart = stats.active
              recorder.start()
            }
            witness.port.onmessage = ({ data: row }) => {
              stats.blocks++
              if (row.active) {
                if (firstActiveFrame === null) firstActiveFrame = row.frame
                stats.active++
              }
              if (row.sequence !== (previous?.sequence ?? -1) + 1) stats.sequenceErrors++
              if (Math.abs(row.time * ctx.sampleRate - row.frame) > 0.5) stats.clockErrors++
              if (row.frames !== 128 || (row.active && row.inputFrames !== 128)) stats.incomplete++
              if (previous) {
                const advance = row.frame - previous.frame
                if (advance === 0) stats[row.identical ? "repeatsIdentical" : "repeatsDifferent"]++
                else if (advance < 0) stats.reversed++
                else if (advance !== previous.frames) stats.gaps++
                if (advance !== previous.frames && frameFaults.length < 12) {
                  frameFaults.push({ previousFrame: previous.frame, frame: row.frame, advance,
                    sequenceAdvance: row.sequence - previous.sequence, samplesIdentical: row.identical,
                    previousActive: previous.active, active: row.active })
                }
              }
              previous = row
            }
            if (arm !== "stream-only") {
              recorder = new MediaRecorder(sink.stream)
              outputBlob = new Promise((resolve, reject) => {
                const chunks = []
                recorder.addEventListener("dataavailable", e => chunks.push(e.data.size))
                recorder.addEventListener("error", reject, { once: true })
                recorder.addEventListener("stop", () => resolve(chunks.reduce((a, b) => a + b, 0)), { once: true })
              })
              if (arm !== "recorder-after-warmup") startRecorder()
            }
            if (arm === "recorder-plus-input-context") {
              input = new AudioContext({ sampleRate: 44100 })
              const inputSink = input.createMediaStreamDestination()
              const inputOscillator = input.createOscillator(), inputGain = input.createGain()
              inputGain.gain.value = 0.2
              inputOscillator.connect(inputGain).connect(inputSink)
              const inputReader = ctx.createMediaStreamSource(inputSink.stream)
              const muted = ctx.createGain()
              muted.gain.value = 0
              inputReader.connect(muted).connect(ctx.destination)
              inputOscillator.start()
              await input.resume()
            }
            await ctx.resume()
            tone.start()
            if (arm === "recorder-after-warmup") {
              const deadline = performance.now() + 2500
              while (stats.active < 64 && performance.now() < deadline)
                await new Promise(resolve => setTimeout(resolve, 10))
              if (stats.active < 64) throw Error("Recorder warmup never observed 64 active quanta")
              startRecorder()
            }
            await new Promise(resolve => setTimeout(resolve, 1500))
            tone.stop()
            let recorded = false
            if (recorder) {
              recorder.stop()
              recorded = (await outputBlob) > 0
            }
            witness.port.close()
            if (stats.active < 200 || ctx.sampleRate !== 44100 || Boolean(recorder) !== recorded)
              throw Error("Incomplete offline render topology diagnostic")
            if (arm === "recorder-after-warmup" && activeAtRecorderStart < 64)
              throw Error("Recorder warmup did not precede capture")
            return { ...stats, sampleRate: ctx.sampleRate, recorded, firstActiveFrame, recorderStartFrame,
              activeAtRecorderStart, frameFaults }
          } finally {
            if (recorder?.state === "recording") recorder.stop()
            await input?.close()
            await ctx.close()
          }
        }, { arm, module })
        results.push({ arm, repeat, ...result })
      } finally {
        await context.close()
      }
    }
  }
  await writeFile(out, JSON.stringify({
    schema: "gravitre.voice-render-topology.v2", sourceSha, chromium: browser.version(),
    scope: "diagnostic_only", results,
  }, null, 2) + "\n", { mode: 0o600 })
} finally {
  await browser?.close()
  await new Promise(resolve => server.close(resolve))
}
