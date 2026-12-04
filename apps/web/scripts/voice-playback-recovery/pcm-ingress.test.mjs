import { readFileSync } from "node:fs"
import { stripTypeScriptTypes } from "node:module"
import { runInNewContext } from "node:vm"
import { test } from "node:test"
import assert from "node:assert/strict"

const source = readFileSync(new URL("../../lib/pipecat-voice-client.ts", import.meta.url), "utf8")
const js = stripTypeScriptTypes(source.replace(/^import .*$/gm, "")).replace(/^export /gm, "")
const { createPcm16StreamDecoder, parsePipecatMessage, decodePipecatPlaybackFrame } =
  runInNewContext(js + "\n;({ createPcm16StreamDecoder, parsePipecatMessage: (typeof parsePipecatMessage === 'function' ? parsePipecatMessage : null), decodePipecatPlaybackFrame: (typeof decodePipecatPlaybackFrame === 'function' ? decodePipecatPlaybackFrame : null) })", { atob })

test("only a typed object reaches socket dispatch", () => {
  for (const bad of ["null", "[]", "1", '"audio"', '{}', '{"type":1}']) assert.equal(parsePipecatMessage(bad), null)
  assert.equal(parsePipecatMessage('{"type":"session.ready"}').type, "session.ready")
})

test("the tagged mono audio shape is decoded and legacy defaults are explicit", () => {
  const d = createPcm16StreamDecoder()
  const tagged = decodePipecatPlaybackFrame(d, {type:"audio", pcm16_b64:"BwA=", sample_rate:24000, num_channels:1, reply_id:7})
  assert.equal(tagged.replyId, 7)
  assert.equal(tagged.sampleRate, 24000)
  assert.deepEqual(Array.from(tagged.pcm), [7])
  const legacy = decodePipecatPlaybackFrame(d, {type:"audio", pcm16_b64:"CAA="})
  assert.equal(legacy.replyId, null)
  assert.equal(legacy.sampleRate, 16000)
})

test("invalid metadata or corrupted encoding does not leave partial data in the next packet", () => {
  for (const invalid of [{num_channels:2}, {sample_rate:-1}, {sample_rate:Infinity}, {reply_id:"7"}, {pcm16_b64:"!"}]) {
    const d = createPcm16StreamDecoder()
    const base = { type:"audio", pcm16_b64:"NA==", sample_rate:24000, reply_id:7 }
    assert.equal(decodePipecatPlaybackFrame(d,base).pcm.length,0)
    assert.equal(decodePipecatPlaybackFrame(d,{...base,...invalid}),null)
    const next=decodePipecatPlaybackFrame(d,{...base,pcm16_b64:"BwA="})
    assert.deepEqual(Array.from(next.pcm),[7])
  }
})

test("the real socket handler guards playback before ducking and counters", () => {
  const hook = readFileSync(new URL("../../hooks/use-voice-duplex-session.ts", import.meta.url), "utf8")
  assert.match(hook, /const msg = parsePipecatMessage\(String\(ev.data\)\)\s+if \(!msg\) return/)
  assert.match(hook, /decodePipecatPlaybackFrame\(pcmDecoderRef\.current, msg\)\s+if \(!frame\) return[\s\S]{0,330}overlapDuckRef\.current\.audio\(replyId\)/)
})
