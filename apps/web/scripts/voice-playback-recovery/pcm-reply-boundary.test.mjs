import { readFileSync } from "node:fs"
import { stripTypeScriptTypes } from "node:module"
import { runInNewContext } from "node:vm"
import { test } from "node:test"
import assert from "node:assert/strict"

const source = readFileSync(new URL("../../lib/pipecat-voice-client.ts", import.meta.url), "utf8")
const client = stripTypeScriptTypes(source.replace(/^import .*$/gm, "")).replace(/^export /gm, "")
const { createPcm16StreamDecoder } = runInNewContext(client + "\n;({ createPcm16StreamDecoder })", { atob })
const audio = (...bytes) => Buffer.from(bytes).toString("base64")
const read = (decoder, packet, replyId, sampleRate = 24000) =>
  Array.from(decoder.decode(packet, { replyId, sampleRate }))

test("adjacent chunks in the same reply still reassemble an odd sample", () => {
  const d = createPcm16StreamDecoder()
  assert.deepEqual(read(d, audio(0x34), 2), [])
  assert.deepEqual(read(d, audio(0x12), 2), [0x1234])
})

test("a new reply does not inherit the previous half sample", () => {
  const d = createPcm16StreamDecoder()
  read(d, audio(0x34), 2)
  assert.deepEqual(read(d, audio(7, 0, 8, 0), 3), [7, 8])
})

test("a rate change and a change between stamped and legacy audio drop carried bytes", () => {
  const d = createPcm16StreamDecoder()
  read(d, audio(0x34), 2)
  assert.deepEqual(read(d, audio(7, 0), 2, 16000), [7])
  read(d, audio(0x34), 2, 16000)
  assert.deepEqual(read(d, audio(8, 0), null, 16000), [8])
})

test("the actual socket handler supplies reply identity and the exact playback sample rate", () => {
  const hook = readFileSync(new URL("../../hooks/use-voice-duplex-session.ts", import.meta.url), "utf8")
  assert.match(client, /decoder.decode\(msg.pcm16_b64, \{ replyId, sampleRate \}\)/)
  assert.match(hook, /decodePipecatPlaybackFrame\(pcmDecoderRef.current, msg\)/)
  assert.match(hook, /enqueuePcm\(pcm, sampleRate, replyId\)/)
})
