/** Largest per-sample change the clean signal can have (see signalAt in page.ts). */
function maxSignalStep(rate) {
  const f0 = 210
  const deriv = 0.5 * (0.6 * 2 * Math.PI * f0 + 0.3 * 2 * Math.PI * 2 * f0 + 0.1 * 2 * Math.PI * 4 * f0) + 0.5 * 0.4 * 2 * Math.PI * 1.3
  return deriv / rate
}

/** About -46 dBFS: a step into or out of silence larger than this is audible. */
const HARD_EDGE = 0.005

export function analyse({ samples, sampleRate, firstPushFrame, flushFrame, secondPushFrame, arrivals }) {
  if (!Number.isInteger(flushFrame) || !Number.isInteger(secondPushFrame) || flushFrame <= 0 || secondPushFrame <= flushFrame || secondPushFrame >= samples.length || samples.some(v => !Number.isFinite(v))) throw new Error("Invalid captured audio or clock bounds")
  const x = Float32Array.from(samples)
  const thr = 2 * maxSignalStep(sampleRate)
  const nz = (v) => Math.abs(v) > 1e-5
  // A reply "starts" once it is clearly audible, so a fade-in's first
  // near-zero samples are not mistaken for a gap.
  const firstFrom = (from) => {
    for (let i = from; i < x.length; i++) if (Math.abs(x[i]) > 0.01) return i
    return -1
  }
  let last = -1
  for (let i = x.length - 1; i >= 0; i--) if (nz(x[i])) { last = i; break }
  if (!Number.isInteger(firstPushFrame) || firstPushFrame < 0 || firstPushFrame >= flushFrame) throw new Error("Invalid first push boundary")
  const r1Start = firstFrom(firstPushFrame)
  const flushGuard = Math.round(0.35 * sampleRate)
  const r2Start = firstFrom(secondPushFrame)
  let lastResidual = flushFrame - 1
  for (let i = flushFrame; i < secondPushFrame; i++) if (Math.abs(x[i]) > HARD_EDGE) lastResidual = i
  const residualMs = Math.max(0, lastResidual - flushFrame + 1) * 1000 / sampleRate
  const windows = [
    ["reply1", r1Start, flushFrame - Math.round(0.02 * sampleRate)],
    ["reply2", r2Start, last],
  ]
  const minGap = Math.round(0.001 * sampleRate)
  const res = { threshold: thr, residualMs, firstStartupMs: r1Start < 0 ? null : (r1Start-firstPushFrame)*1000/sampleRate, secondStartupMs: r2Start < 0 ? null : (r2Start-secondPushFrame)*1000/sampleRate, secondReplySpanMs: r2Start < 0 ? 0 : (last - r2Start + 1) * 1000 / sampleRate }
  let jumpsTotal = 0
  let hardEdgesTotal = 0
  let gapsTotal = 0
  let gapMsTotal = 0
  for (const [name, a, b] of windows) {
    let jumps = 0
    let maxJump = 0
    let gaps = 0
    let gapFrames = 0
    let run = 0
    let hardEdges = 0
    const edges = []
    if (a < 0 || b <= a) {
      res[name] = { missing: true }
      continue
    }
    for (let i = a + 1; i <= b; i++) {
      const d = Math.abs(x[i] - x[i - 1])
      if (d > maxJump) maxJump = d
      if (d > thr) jumps += 1
      if (!nz(x[i])) run += 1
      else {
        if (run >= minGap) {
          gaps += 1
          gapFrames += run
          // Entering or leaving the silence on a non-faded sample is a click.
          if (Math.abs(x[i - run - 1]) > HARD_EDGE) hardEdges += 1
          if (Math.abs(x[i]) > HARD_EDGE) hardEdges += 1
          // Level just before and after the silent run: a hard cut shows here.
          edges.push([+((i - run) / sampleRate).toFixed(3), +x[i - run - 1].toFixed(4), +x[i].toFixed(4), +x[i + 1].toFixed(4)])
          if (process.env.DEBUG_DUMP) console.error("gap", (i - run) / sampleRate, run, Array.from(x.subarray(i - run - 6, i - run + 1)).map((v) => v.toFixed(5)).join(" "), "|", Array.from(x.subarray(i - 3, i + 12)).map((v) => v.toFixed(5)).join(" "))
        }
        run = 0
      }
    }
    res[name] = { missing: false, jumps, maxJump: +maxJump.toFixed(4), gaps, hardEdges, gapMs: +((gapFrames / sampleRate) * 1000).toFixed(1), gapEdges: edges }
    jumpsTotal += jumps
    hardEdgesTotal += hardEdges
    gapsTotal += gaps
    gapMsTotal += (gapFrames / sampleRate) * 1000
  }
  // The flush itself: from 20 ms before the flush to the start of reply 2.
  let flushJumps = 0
  let flushMax = 0
  const fa = Math.max(1, flushFrame - Math.round(0.02 * sampleRate))
  const fb = r2Start > 0 ? r2Start : Math.min(x.length, flushFrame + flushGuard)
  for (let i = fa; i < fb; i++) {
    const d = Math.abs(x[i] - x[i - 1])
    if (d > flushMax) flushMax = d
    if (d > thr) flushJumps += 1
  }
  res.flush = { jumps: flushJumps, maxJump: +flushMax.toFixed(4) }
  res.totals = { jumps: jumpsTotal + flushJumps, hardGapEdges: hardEdgesTotal, gaps: gapsTotal, gapMs: +gapMsTotal.toFixed(1) }
  // Optimistic supply-only counterfactual, not a DSP simulation. Actual
  // main-thread arrival frames include scheduling jitter; worklet dispatch
  // and FIR lookahead can only reduce the available reserve further.
  // Compare a constant minimum rate from audible onset, which bounds what
  // a causal controller constrained to that rate could possibly save.
  if (!Array.isArray(arrivals) || arrivals.length === 0) throw Error("Missing packet arrival evidence")
  const startFrames = [r1Start, r2Start]
  res.rateFeasibility = [0, 1].map(reply => {
    const packets = arrivals.filter(a => a.reply === reply)
    if (!packets.length || packets.some((a,i) => !Number.isSafeInteger(a.frame) || a.frame < 0 || !Number.isSafeInteger(a.byteLength) || a.byteLength <= 0 || (i && a.frame < packets[i-1].frame))) throw Error("Invalid packet arrival evidence")
    const start = startFrames[reply]
    const end = reply === 0 ? flushFrame : last
    const bounds = [1, .99, .97, .95].map(rate => {
      let bytes = 0, maxDeficitFrames = 0
      for (const a of packets) {
        if (a.frame > end) break
        if (start >= 0 && a.frame > start) {
          const supplied = Math.floor(bytes / 2) * sampleRate / 24000
          maxDeficitFrames = Math.max(maxDeficitFrames, (a.frame-start)*rate-supplied)
        }
        bytes += a.byteLength
      }
      return { rate, maxSupplyDeficitMs: maxDeficitFrames * 1000 / sampleRate }
    })
    return { reply, audibleStartFrame: start, packetCount: packets.length, bounds }
  })
  return res
}

