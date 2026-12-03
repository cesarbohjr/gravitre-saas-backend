/**
 * Diagnostic only: render the existing Gravitre overlap gain in Chromium.
 * Inputs are labeled control events, not a speech/echo detector. Audio is
 * synthetic and render-clock timing cannot certify a device or Voice SLO.
 */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { chromium } from 'playwright'

const source = readFileSync(new URL('../../../apps/web/lib/voice-overlap-duck.ts', import.meta.url), 'utf8')
const gainModule = 'data:text/javascript;base64,' + Buffer.from(stripTypeScriptTypes(source)).toString('base64')
const browser = await chromium.launch({
  ...(process.env.GRAVITRE_CHROMIUM_PATH ? { executablePath: process.env.GRAVITRE_CHROMIUM_PATH } : {}),
})
try {
  const page = await browser.newPage()
  const rows = await page.evaluate(async gainModule => {
    const { createOverlapDuckState, rampDuckGain, resetDuckGainAt, VOICE_DUCK_GAIN } = await import(gainModule)
    const cases = [
      { label: 'true-overlap', events: [[80, 'duck', 11]], switchMs: 360 },
      { label: 'backchannel-retracted', events: [[80, 'duck', 11], [190, 'unduck', 11]] },
      { label: 'echo-rejected-upstream', events: [] },
      { label: 'cough-rejected-upstream', events: [] },
      { label: 'side-speech-rejected-upstream', events: [] },
      { label: 'stale-event-after-switch', events: [[80, 'duck', 11], [400, 'duck', 11]], switchMs: 360 },
    ]
    async function render(test, active) {
      const rate = 48000
      const context = new OfflineAudioContext(1, rate * 0.64, rate)
      const gain = context.createGain()
      gain.connect(context.destination)
      const state = createOverlapDuckState()
      state.audio(11)
      // Same gain and output route for both segments. Only the simulated
      // authoritative server boundary changes which tone is delivered.
      function play(hz, start, end) {
        const src = context.createOscillator()
        src.frequency.value = hz
        src.connect(gain)
        src.start(start / 1000)
        src.stop(end / 1000)
      }
      play(1100, 0, test.switchMs ?? 640)
      if (test.switchMs) play(1700, test.switchMs, 640)
      const actions = test.events.slice()
      if (test.switchMs) actions.push([test.switchMs, 'audio', 12])
      const accepted = []
      const pending = actions.sort((a,b) => a[0] - b[0]).map(async ([ms, action, id]) => {
        await context.suspend(ms / 1000)
        if (active && state[action](id)) {
          accepted.push(action)
          if (action === 'audio') resetDuckGainAt(gain.gain, context.currentTime, context.currentTime)
          else rampDuckGain(gain.gain, context.currentTime, action === 'duck')
        }
        await context.resume()
      })
      const buffer = (await context.startRendering()).getChannelData(0)
      await Promise.all(pending)
      return { buffer, accepted }
    }
    const energy = (buffer, ms, hz) => {
      const start = ms * 48
      let s = 0, c = 0
      for (let i = 0; i < 480; i++) {
        const rad = (2 * Math.PI * hz / 48000) * i
        s += buffer[start + i] * Math.sin(rad)
        c += buffer[start + i] * Math.cos(rad)
      }
      return Math.hypot(s, c) / 240
    }
    return Promise.all(cases.map(async test => {
      const control = await render(test, false)
      const experiment = await render(test, true)
      const ratio = (ms, hz) => energy(experiment.buffer, ms, hz) / energy(control.buffer, ms, hz)
      const firstTone = (buffer, hz, start) => {
        for (let ms = start; ms < 630; ms += 10) if (energy(buffer, ms, hz) > 0.5) return ms
        return null
      }
      return {
        label: test.label, accepted: experiment.accepted,
        settledDuckRatio: ratio(160, 1100), laterGainRatio: ratio(530, test.switchMs ? 1700 : 1100),
        maxSampleDifference: experiment.buffer.reduce((max, value, i) => Math.max(max, Math.abs(value - control.buffer[i])), 0),
        transientZeroWindows: [90,100,110,120,130,140,150,160,170,180].filter(ms => energy(experiment.buffer, ms, 1100) < 0.01),
        expectedDuckRatio: VOICE_DUCK_GAIN,
        firstReplacement: test.switchMs ? [firstTone(control.buffer, 1700, 340), firstTone(experiment.buffer, 1700, 340)] : null,
        staleOldGain: test.switchMs ? energy(experiment.buffer, 420, 1100) : null,
      }
    }))
  }, gainModule)
  assert.equal(rows.length, 6)
  for (const row of rows) {
    assert.deepEqual(row.transientZeroWindows, [], row.label)
    assert.ok(Math.abs(row.laterGainRatio - 1) <= 0.01, row.label)
    if (row.label.endsWith('-rejected-upstream')) {
      assert.deepEqual(row.accepted, [], row.label)
      assert.equal(row.maxSampleDifference, 0, row.label)
    } else {
      assert.ok(Math.abs(row.settledDuckRatio - row.expectedDuckRatio) <= 0.01, row.label)
      assert.deepEqual(row.accepted, ['duck', row.firstReplacement ? 'audio' : 'unduck'], row.label)
    }
    if (row.firstReplacement) {
      assert.deepEqual(row.firstReplacement, [360, 360], row.label)
      assert.ok(row.staleOldGain < 0.01, row.label)
    }
  }
  console.log(JSON.stringify({ chromium: browser.version(), sampleRate: 48000, synthetic: true,
    detectorTested: false, transportTested: false, promotionEligible: false, rows }, null, 2))
} finally {
  await browser.close()
}
