// F-03: companion Talk (desktop and phone) is push to talk, one turn at a time, through
// /api/voice/stt and /api/voice/tts. It is not duplex: no voice barge-in, no streaming partials.
// Copy outside the gated Driving code (D1–D10) must not claim more. See FRONT_002_CAPABILITY_MAP.md, Voice.
import { test } from "node:test"
import assert from "node:assert/strict"
import { readdirSync, readFileSync, statSync } from "node:fs"
import { join, relative, dirname } from "node:path"
import { fileURLToPath } from "node:url"

const here = dirname(fileURLToPath(import.meta.url))
const roots = [join(here, "../src"), join(here, "../../mobile/src")]
const CLAIMS = /\b(real[- ]?time|live (voice|conversation|talk)|hands[- ]free|duplex|barge[- ]?in|talk over|interrupt (it|gravitre|the agent) by speaking|just start talking|always listening)\b/i

function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === "__tests__" || name === "node_modules" ? [] : files(path)
    return /\.tsx?$/.test(name) ? [path] : []
  })
}

test("F-03: no companion string outside Driving claims live or hands-free voice", () => {
  const hits = []
  for (const root of roots) {
    for (const file of files(root)) {
      if (/driving|car-|audio-session|native-socket|pcm/i.test(file)) continue
      readFileSync(file, "utf8").split("\n").forEach((line, i) => {
        for (const s of line.match(/(["'`])(?:(?!\1).)*\1|>[^<>{}]+</g) ?? []) {
          if (CLAIMS.test(s)) hits.push(`${relative(root, file)}:${i + 1}: ${s.trim()}`)
        }
      })
    }
  }
  assert.deepEqual(hits, [])
})

test("F-03: the guard catches a claim and allows click-to-stop", () => {
  assert.equal(CLAIMS.test("Talk to Gravitre in real time"), true)
  assert.equal(CLAIMS.test("Hands-free, never approves anything"), true)
  assert.equal(CLAIMS.test("Speaking. Click to interrupt and talk"), false)
})
