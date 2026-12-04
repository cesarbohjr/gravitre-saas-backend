import test from "node:test"
import assert from "node:assert/strict"
import { createJoinedNetworkPolicy } from "./joined-network.ts"

const base = "http://127.0.0.1:3021"
const fixture = "http://127.0.0.1:3801"
const authorize = createJoinedNetworkPolicy(base, fixture)

test("allows only the two isolated local HTTP and WebSocket origins", () => {
  assert.equal(authorize(base + "/e2e/voice-duplex", "http"), true)
  assert.equal(authorize(fixture + "/harness/joined-progress", "http"), true)
  assert.equal(authorize("ws://127.0.0.1:3801/api/voice/pipecat/ws", "socket"), true)
  assert.equal(authorize("ws://127.0.0.1:3021/_next/webpack-hmr", "socket"), true)
})

test("fails closed for an external origin, a different local port, or wrong protocol", () => {
  for (const target of [
    "https://example.invalid/", "http://127.0.0.1:4000/", "http://localhost:3021/",
    "http://127.0.0.1:3021.example.invalid/", "http://fixture@127.0.0.1:3021/",
    "blob:http://127.0.0.1:3021/other", "relative",
  ]) assert.equal(authorize(target, "http"), false, target)
  assert.equal(authorize(base, "socket"), false)
  assert.equal(authorize("wss://127.0.0.1:3801/", "socket"), false)
  assert.equal(authorize("wss://example.invalid/", "socket"), false)
})

test("refuses nonlocal, credentialed and path-qualified setup origins", () => {
  for (const origin of ["https://example.invalid", "http://example.invalid", base + "/path",
    "http://fixture@127.0.0.1:3021", base + "?param=1"]) {
    assert.throws(() => createJoinedNetworkPolicy(origin, fixture), /local HTTP fixtures/)
  }
})
