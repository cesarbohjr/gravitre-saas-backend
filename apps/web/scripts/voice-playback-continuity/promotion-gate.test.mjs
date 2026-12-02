import assert from "node:assert/strict"
import { spawnSync } from "node:child_process"
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import test from "node:test"
import { fileURLToPath } from "node:url"

const gate = fileURLToPath(new URL("./promotion-gate.mjs", import.meta.url))
const sha = "a".repeat(40)

function fixture() {
  const results = []
  for (const policy of ["baseline", "fixed", "adaptive"])
    for (const jitterProfile of ["clean", "uniform", "burst"])
      for (const seed of [1, 2, 3])
        for (const ctxRate of [44100, 48000])
          for (const oddSplit of [false, true])
            for (const pacing of [1, 2]) {
              const ms = policy === "adaptive" ? (pacing === 1 ? 90 : 60) : 100
              results.push({
                scenario: { impl: "after", policy, jitterProfile, seed, ctxRate, oddSplit, pacing,
                  replyS: 6, flushAtS: 3.2, secondReplyDelayS: .4, secondReplyS: 2.5, jitterMaxMs: 300 },
                playerKind: "worklet",
                arrivals: [{ frame: 0, reply: 0, byteLength: 1920 }],
                metrics: {
                  firstStartupMs: ms, secondStartupMs: ms, residualMs: 0, secondReplySpanMs: 2500,
                  totals: { gapMs: 0, jumps: 0, hardGapEdges: 0 }, flush: { jumps: 0 }, reply1: {}, reply2: {},
                  rateFeasibility: [0, 1].map(reply => ({
                    reply, packetCount: 1,
                    bounds: [1, .99, .97, .95].map(rate => ({ rate, maxSupplyDeficitMs: 0 })),
                  })),
                },
              })
            }
  return { sourceSha: sha, synthetic: true, results }
}

function evaluate(data, expectedSha = sha) {
  const dir = mkdtempSync(join(tmpdir(), "voice-promotion-test-"))
  try {
    const input = join(dir, "input.json"), output = join(dir, "output.json")
    writeFileSync(input, JSON.stringify(data))
    const env = { ...process.env }
    delete env.VOICE_DUPLEX_SOURCE_SHA
    if (expectedSha !== null) env.VOICE_DUPLEX_SOURCE_SHA = expectedSha
    const result = spawnSync(process.execPath, [gate, input, output], { env, encoding: "utf8" })
    assert.equal(result.stderr, "")
    return { status: result.status, report: JSON.parse(readFileSync(output, "utf8")) }
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}

test("reports matched startup deltas separately for real-time and accelerated delivery", () => {
  const { status, report } = evaluate(fixture())
  assert.equal(status, 0)
  assert.equal(report.promotionEligible, true)
  assert.equal(report.liveCertification, "NOT RUN")
  assert.equal(report.pairedStartupByDelivery.length, 6)
  for (const result of report.pairedStartupByDelivery) {
    assert.equal(result.observations, 24)
    assert.equal(result.fixedP95Ms, 100)
    const expectedAdaptive = result.pacing === 1 ? 90 : 60
    assert.equal(result.adaptiveP95Ms, expectedAdaptive)
    assert.equal(result.pairedDeltaP50Ms, expectedAdaptive - 100)
    assert.equal(result.pairedDeltaP95Ms, expectedAdaptive - 100)
  }
})

test("fails closed if both source identities are omitted or matching but invalid", () => {
  for (const value of [null, "not-a-sha"]) {
    const data = fixture()
    if (value === null) delete data.sourceSha
    else data.sourceSha = value
    const { status, report } = evaluate(data, value)
    assert.equal(status, 1)
    assert.equal(report.promotionEligible, false)
    assert.ok(report.issues.includes("invalid evidence identity or count"))
  }
})

test("fails closed on a drifted scenario even if every matrix key matches", () => {
  const data = fixture()
  data.results[0].scenario.flushAtS = 3.3
  const { status, report } = evaluate(data)
  assert.equal(status, 1)
  assert.equal(report.promotionEligible, false)
  assert.ok(report.issues.some(issue => issue.startsWith("invalid or duplicate scenario")))
})
