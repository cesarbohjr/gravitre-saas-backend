import { expect, test, type Browser, type APIRequestContext } from "@playwright/test"

// Provider-free matched comparison: Gravitre PCM (baseline) against the one
// bounded WebRTC lane, on one build. Both arms share the same harness process,
// web server, browser build, reply fixture and render witness, and run in
// alternating order. Each trial interrupts the first reply and attributes
// every audible render block to the cancelled or the replacement reply by
// correlation with the reply-tagged PCM the server actually sent.
//
// This is fixture evidence of the comparison wiring. It is not acoustic,
// human or live-provider evidence and certifies nothing.

const ARMS = ["pcm", "native"] as const
type Arm = (typeof ARMS)[number]
const FIRST_TURN = "Give me the isolated render fixture."
const REPLACEMENT_TURN = "Actually, just the next account."

type Trial = {
  arm: Arm
  order: number
  witnessSampleRate?: number
  interruptResidualMs?: number
  audibleUntilQuietMs?: number | null
  replacementOnsetAfterTriggerMs?: number
  oldAfterNew?: boolean
  error?: string
  evidenceIssues?: string[]
}

// Identity-free audible span after the trigger: the end of the last audible
// render block (128 frames) before the first quiet span of at least 50 ms.
// It needs no reply attribution, so it stays comparable where the strict
// matcher fails closed; codec tails and any old audio count against it.
// Assumes no old audio resumes after 50 ms of render silence (attributed
// trials check that separately as oldAfterNew). Finer-grained than the
// matcher's 16 ms windows, so it is not an upper bound on that figure.
// Reported only; never part of the gate.
const AUDIBLE_RMS = 48
function audibleUntilQuietMs(witness: { sampleRate: number; triggerFrames: number[];
  windows: Array<{ startFrame: number; pcm16: string }> }): number | null {
  const trigger = witness.triggerFrames?.[0]
  if (!Number.isSafeInteger(trigger)) return null
  const quietNeeded = Math.round(witness.sampleRate * 0.05)
  let lastAudibleEnd = trigger, quietRun = 0, expected: number | null = null
  for (const w of witness.windows) {
    const bytes = Buffer.from(w.pcm16, "base64")
    const n = bytes.length / 2
    if (expected !== null && w.startFrame !== expected) return null // render gap: no bound
    expected = w.startFrame + n
    if (w.startFrame + n <= trigger) continue
    let power = 0
    for (let i = 0; i < n; i++) power += bytes.readInt16LE(i * 2) ** 2
    if (power > n * AUDIBLE_RMS ** 2) { lastAudibleEnd = w.startFrame + n; quietRun = 0 }
    else if ((quietRun += n) >= quietNeeded) return 1000 * Math.max(0, lastAudibleEnd - trigger) / witness.sampleRate
  }
  return null
}

async function runTrial(browser: Browser, request: APIRequestContext, baseURL: string, harness: string,
  arm: Arm, order: number): Promise<Trial> {
  const { randomBytes } = await import("node:crypto")
  const { attributeRenderedVoice, attributionEvidenceIssues } = await import("../backend/tests/e2e/attribute_rendered_voice.mjs")
  const context = await browser.newContext({ permissions: ["microphone"], bypassCSP: true })
  const page = await context.newPage()
  const captureId = randomBytes(16).toString("hex")
  let stage = "open_session"
  let evidenceIssues: string[] = []
  let boundMs: number | null | undefined
  try {
    const q = new URLSearchParams({ transport: "pipecat", ws: harness, playback: arm,
      frameWitness: "1", replyReference: captureId })
    if (arm === "native") q.set("nativeActivation", "muted-element")
    await page.goto(baseURL + "/e2e/voice-duplex?" + q)
    const h = page.getByTestId("voice-duplex-harness")
    const toggle = page.getByTestId("voice-duplex-start")
    await expect(h).toHaveAttribute("data-ready", "true")
    await toggle.click()
    await expect(h).toHaveAttribute("data-session-ready", "true")
    stage = "start_render_witness"
    await page.getByTestId("acoustic-capture-start").click()
    await expect(page.getByTestId("acoustic-capture-stop")).toBeEnabled()
    stage = "old_reply_audible"
    await page.evaluate(text => window.__voiceDuplexHarness!.submitFinal(text), FIRST_TURN)
    await expect.poll(() => page.evaluate(() => window.__voiceDuplexHarness?.renderedAudibleBlocks?.() ?? 0),
      { timeout: 12000 }).toBeGreaterThanOrEqual(12)
    stage = "cancel_old_reply"
    await page.getByTestId("voice-duplex-interrupt").click()
    await expect.poll(async () => Number(await h.getAttribute("data-interrupted-reply"))).toBeGreaterThanOrEqual(0)
    stage = "replacement_turn"
    const done = async () => Number(await h.getAttribute("data-turn-complete-messages") ?? 0)
    const before = await done()
    await page.evaluate(text => window.__voiceDuplexHarness!.submitFinal(text), REPLACEMENT_TURN)
    await expect.poll(done, { timeout: 15000 }).toBeGreaterThan(before)
    // Keep rendering past the replacement so the witness covers its tail.
    await page.waitForTimeout(700)
    stage = "collect_witness"
    await page.getByTestId("acoustic-capture-stop").click()
    const link = page.getByRole("link", { name: "Save timing manifest" })
    await expect(link).toBeVisible()
    const manifest = await link.evaluate(async el => (await fetch((el as HTMLAnchorElement).href)).json())
    const witness = manifest.renderWitness
    if (witness?.captureId !== captureId || witness.truncated ||
        !Number.isSafeInteger(witness.cancelledReplyId) || witness.cancelledReplyId < 0)
      throw Error("Missing exact cancellation witness")
    boundMs = audibleUntilQuietMs(witness)
    if (boundMs !== null) boundMs = Math.round(boundMs * 10) / 10
    stage = "seal_reference"
    const seal = new URL(harness + "/harness/reply-reference/" + captureId + "/seal")
    seal.searchParams.set("cancelled_reply_id", String(witness.cancelledReplyId))
    const res = await request.post(seal.toString())
    if (!res.ok()) throw Error("Could not seal reply reference (HTTP " + res.status() + ")")
    const reference = await res.json()
    stage = "check_attribution_evidence"
    evidenceIssues = attributionEvidenceIssues(witness, reference)
    if (evidenceIssues.length) throw Error("Invalid attribution evidence")
    stage = "attribute_rendered_audio"
    // Synthetic chirp fixture only: #610's edge-split matcher. Provider speech
    // keeps the full-window matcher until it is calibrated separately.
    const result = attributeRenderedVoice(witness, reference, { fixtureEdgeSplits: true })
    stage = "stop_session"
    await toggle.click()
    await expect(h).toHaveAttribute("data-active", "false")
    return {
      arm, order, witnessSampleRate: witness.sampleRate,
      interruptResidualMs: Math.round(result.interruptResidualMs * 10) / 10,
      audibleUntilQuietMs: boundMs,
      replacementOnsetAfterTriggerMs: Math.round(1000 * (result.firstNewFrame - result.triggerFrame) / witness.sampleRate),
      oldAfterNew: result.oldAfterNew,
    }
  } catch (error) {
    // Fixed labels only: no capture IDs, PCM or reply IDs in evidence.
    const detail = error instanceof Error ? error.message.replace(/[a-f0-9]{32}/g, "<id>").slice(0, 160) : "error"
    return { arm, order, audibleUntilQuietMs: boundMs, error: stage + ": " + detail, evidenceIssues }
  } finally {
    await context.close()
  }
}

test.describe("provider-free matched PCM versus WebRTC comparison", () => {
  test("both arms interrupt and attribute on one build", async ({ browser, request, baseURL }, info) => {
    test.skip(process.env.VOICE_SCRIPTED_RENDER_SMOKE !== "1" || process.env.VOICE_MATCHED_COMPARISON !== "1",
      "Opt-in comparison on the dedicated provider-free harness only")
    const repeats = Number(process.env.VOICE_MATCHED_REPEATS ?? "3")
    expect(Number.isSafeInteger(repeats) && repeats >= 1 && repeats <= 20).toBe(true)
    test.setTimeout(repeats * 2 * 60_000 + 30_000)
    const harness = process.env.PIPECAT_HARNESS_URL ?? "http://127.0.0.1:8799"
    expect(new URL(harness).hostname).toBe("127.0.0.1")
    const health = await (await request.get(harness + "/health")).json()
    expect(health).toEqual({ ok: "true", mode: "synthetic", stt: "scripted_flux", scripted_render_smoke: "true" })

    const { execFileSync } = await import("node:child_process")
    const { createHash } = await import("node:crypto")
    const { readFile, writeFile } = await import("node:fs/promises")
    const source = process.env.GITHUB_SHA
      ?? execFileSync("git", ["rev-parse", "HEAD"], { encoding: "utf8" }).trim()
    // Pin the fixture to the exact harness (replies, tones) and matcher bytes.
    const fixture = createHash("sha256").update(JSON.stringify({ FIRST_TURN, REPLACEMENT_TURN }))
    for (const file of ["backend/tests/e2e/pipecat_voice_harness_server.py", "backend/tests/e2e/attribute_rendered_voice.mjs",
      "backend/tests/e2e/matched_voice_sample_clock.mjs"]) fixture.update(await readFile(file))
    const fixtureDigest = fixture.digest("hex")
    const build = { sourceSha: source, browserBuild: browser.version(), harness: health,
      fixtureDigest, networkProfile: "loopback", providerMode: "provider-free" }

    const trials: Trial[] = []
    let order = 0
    for (let repeat = 1; repeat <= repeats; repeat++) {
      for (const arm of repeat % 2 ? ARMS : [...ARMS].reverse()) {
        trials.push(await runTrial(browser, request, baseURL!, harness, arm, ++order))
      }
    }

    const summary = Object.fromEntries(ARMS.map(arm => {
      const ok = trials.filter(t => t.arm === arm && !t.error)
      const residuals = ok.map(t => t.interruptResidualMs!).sort((a, b) => a - b)
      const bounds = trials.filter(t => t.arm === arm && typeof t.audibleUntilQuietMs === "number")
        .map(t => t.audibleUntilQuietMs as number).sort((a, b) => a - b)
      return [arm, { trials: trials.filter(t => t.arm === arm).length, attributed: ok.length,
        residualMsMedian: residuals.length ? residuals[Math.floor(residuals.length / 2)] : null,
        residualMsMax: residuals.at(-1) ?? null,
        // Reported only; never a substitute for attribution in the gate below.
        audibleUntilQuietBounded: bounds.length,
        audibleUntilQuietMsMedian: bounds.length ? bounds[Math.floor(bounds.length / 2)] : null,
        audibleUntilQuietMsMax: bounds.at(-1) ?? null }]
    }))
    const evidence = JSON.stringify({ build, arms: summary, trials,
      scope: "provider-free fixture comparison; not acoustic, human or live evidence" }, null, 2)
    if (process.env.VOICE_MATCHED_OUT) await writeFile(process.env.VOICE_MATCHED_OUT, evidence)
    await info.attach("matched-comparison", { body: evidence, contentType: "application/json" })

    // The comparison is only valid when both arms produce complete, attributed
    // evidence on the same build. No latency threshold is applied here.
    expect(trials.filter(t => t.error)).toEqual([])
    expect(trials).toHaveLength(repeats * 2)
    expect(trials.filter(t => t.oldAfterNew)).toEqual([])
  })
})
