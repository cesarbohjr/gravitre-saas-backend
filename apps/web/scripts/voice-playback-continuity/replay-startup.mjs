// Offline sensitivity sweep. Measured main-thread packet timestamps are replayed
// through the real resampler and queue with constant-valued PCM. This models
// queue starvation, not browser thread scheduling, acoustics, or promotion.
import { readFileSync } from "node:fs"
import { pathToFileURL } from "node:url"
import { PcmPlayoutQueue, StreamingResampler } from "../../public/voice-worklets/voice-dsp.js"
import { comparisonJitter, comparisonKey, comparisonPacing, expectedComparisonKeys, matchesComparisonFixture } from "./comparison-matrix.mjs"

const pcmRate = 24000
const quantum = 128
const reserves = [340, 320, 300, 280, 260, 240]
const percentile = (values, fraction) => {
  const sorted = [...values].sort((a, b) => a - b)
  return sorted.length ? sorted[Math.ceil(sorted.length * fraction) - 1] : null
}

export function prepareReply(packets, sampleRate) {
  if (![44100, 48000].includes(sampleRate) || !Array.isArray(packets) || !packets.length) {
    throw new Error("Invalid sample rate or empty reply trace")
  }
  const resampler = new StreamingResampler(pcmRate, sampleRate)
  let carry = 0
  let previous = -1
  const prepared = packets.map(({ frame, byteLength }) => {
    if (!Number.isSafeInteger(frame) || frame < 0 || frame < previous || frame % quantum ||
        !Number.isSafeInteger(byteLength) || byteLength < 1 || byteLength > pcmRate * 2) {
      throw new Error("Invalid PCM packet timing or size")
    }
    previous = frame
    const bytes = carry + byteLength
    carry = bytes % 2
    return { frame, pcm: resampler.process(new Float32Array(Math.floor(bytes / 2)).fill(.5)) }
  })
  if (!prepared.some(packet => packet.pcm.length > 0)) throw new Error("No playable PCM")
  return prepared
}

export function replayReply(packets, sampleRate, reserveMs, workletLagQuanta = 0) {
  if (!reserves.includes(reserveMs) || ![0, 1].includes(workletLagQuanta)) throw new Error("Invalid replay variant")
  const queue = new PcmPlayoutQueue({ sampleRate, initialLeadS: .12, maxLeadS: .48, adaptiveStartup: true })
  const output = new Float32Array(quantum)
  const first = packets[0].frame
  const lag = workletLagQuanta * quantum
  const end = packets.at(-1).frame + lag + queue.maxLead + packets.reduce((n, packet) => n + packet.pcm.length, 0) + quantum
  let next = 0, audibleAt = null, lastAudible = null, gapFrames = 0, startedByTimeout = null
  for (let frame = first; frame <= end; frame += quantum) {
    while (next < packets.length && frame >= packets[next].frame + lag) {
      const { pcm } = packets[next++]
      if (!pcm.length) continue
      queue.push(pcm, frame)
      // Change only the guarded startup floor. Preserve accelerated detection
      // and recovery by observing the policy's original priming decision.
      if (reserveMs !== 340 && queue.state === "priming" && !queue.recovering && queue.lead > queue.initialLead) {
        queue.lead = Math.min(queue.maxLead, Math.max(queue.initialLead,
          Math.round(sampleRate * reserveMs / 1000), queue.arrivalDeficit + Math.round(sampleRate * .16)))
      }
    }
    const reserveReady = queue.buffered >= queue.lead
    const { started } = queue.process(output, frame)
    if (started && startedByTimeout === null) startedByTimeout = !reserveReady
    for (let i = 0; i < output.length; i++) {
      if (Math.abs(output[i]) <= 1e-5) continue
      const current = frame + i
      if (audibleAt === null && Math.abs(output[i]) > .01) audibleAt = current
      if (lastAudible !== null && current - lastAudible > 1) gapFrames += current - lastAudible - 1
      lastAudible = current
    }
    if (next === packets.length && queue.buffered === 0 && !queue.isActive()) break
  }
  if (audibleAt === null || queue.buffered !== 0) throw new Error("Missing onset or incomplete queue drain")
  return { startupMs: (audibleAt - first) * 1000 / sampleRate, gapMs: gapFrames * 1000 / sampleRate, startedByTimeout }
}

export function sweep(input, sha) {
  if (!/^[a-f0-9]{40}$/.test(sha ?? "") || input.sourceSha !== sha || input.synthetic !== true) {
    throw new Error("Expected a synthetic comparison from the exact evidence SHA")
  }
  const keys = expectedComparisonKeys()
  for (const { scenario } of input.results) {
    if (!matchesComparisonFixture(scenario) || !keys.delete(comparisonKey(scenario))) throw new Error("Invalid or duplicate comparison scenario")
  }
  if (keys.size) throw new Error("Incomplete comparison")
  const cells = []
  for (const row of input.results) {
    const { scenario, arrivals, metrics } = row
    if (scenario.policy !== "adaptive") continue
    if (!Array.isArray(arrivals) || arrivals.some(packet => ![0, 1].includes(packet.reply))) throw new Error("Invalid reply IDs")
    for (const reply of [0, 1]) {
      const observedStartupMs = reply === 0 ? metrics.firstStartupMs : metrics.secondStartupMs
      if (!Number.isFinite(observedStartupMs) || observedStartupMs < 0) throw new Error("No measured browser start")
      const packets = prepareReply(arrivals.filter(packet => packet.reply === reply), scenario.ctxRate)
      for (const reserveMs of reserves) for (const lagQuanta of [0, 1]) {
        cells.push({ seed: scenario.seed, pacing: scenario.pacing, jitter: scenario.jitterProfile, reserveMs,
          lagQuanta, observedStartupMs, ...replayReply(packets, scenario.ctxRate, reserveMs, lagQuanta) })
      }
    }
  }
  const summaries = []
  for (const cohort of ["development", "holdout"]) for (const reserveMs of reserves) {
    for (const pacing of comparisonPacing) for (const jitter of comparisonJitter) for (const lagQuanta of [0, 1]) {
      const rows = cells.filter(row => (row.seed === 3) === (cohort === "holdout") &&
        row.reserveMs === reserveMs && row.pacing === pacing && row.jitter === jitter && row.lagQuanta === lagQuanta)
      summaries.push({ cohort, reserveMs, pacing, jitter, lagQuanta, observations: rows.length,
        startupP95Ms: percentile(rows.map(row => row.startupMs), .95),
        browserStartupP95Ms: percentile(rows.map(row => row.observedStartupMs), .95),
        baselineReplayAbsErrorP95Ms: reserveMs === 340 ? percentile(rows.map(row => Math.abs(row.startupMs - row.observedStartupMs)), .95) : null,
        timeoutStarts: rows.filter(row => row.startedByTimeout).length,
        anyGapReplies: rows.filter(row => row.gapMs > 0).length,
        gapOver20MsReplies: rows.filter(row => row.gapMs > 20).length,
        totalGapMs: rows.reduce((n, row) => n + row.gapMs, 0) })
    }
  }
  return { evidenceSha: sha, offlineOnly: true, promotionEligible: false, summaries }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [input, sha] = process.argv.slice(2)
  if (!input) throw new Error("Usage: node replay-startup.mjs <buffer-comparison.json> <evidence SHA>")
  console.log(JSON.stringify(sweep(JSON.parse(readFileSync(input, "utf8")), sha), null, 2))
}
