// What an approval card says: the change first, people as people, never ids or JSON.
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"
import vm from "node:vm"

const source = readFileSync(new URL("../ui.js", import.meta.url), "utf8")
const page = { document: { documentElement: { dataset: {} }, addEventListener() {} }, window: {}, chrome: { storage: { onChanged: { addListener() {} } }, runtime: {} }, navigator: {}, gvProvider: () => null, setTimeout, console }
vm.createContext(page)
vm.runInContext(source, page)
const read = (raw) => page.gvApproval({ id: "a1", title: "SLA Rescue", ...raw })
const write = { text: "Set the ticket status", access: "write", app: "freshservice", action: "freshservice.tickets.update_status", arguments: { ticket_id: 4242, status: 3 } }

test("leads with the change and names the Play", () => {
  const a = read({ steps: [write], context: { workflow_name: "SLA Rescue" } })
  assert.equal(a.title, "Set Freshservice ticket 4242 to Pending")
  assert.deepEqual([...a.rows[0]], ["Play", "SLA Rescue"])
})

test("a plan that doesn't fix its change keeps the request's own title", () => {
  assert.equal(read({ steps: [write, { ...write, may_change: true }] }).title, "SLA Rescue")
  assert.equal(read({ steps: [{ ...write, inputs_from_steps: ["ticket_id"] }] }).title, "SLA Rescue")
})

test("only viewer_can_approve: false takes Approve away", () => {
  assert.equal(read({}).canApprove, true)
  assert.equal(read({ viewer_can_approve: true }).canApprove, true)
  assert.equal(read({ viewer_can_approve: false }).canApprove, false)
})

test("no ids as names and no JSON as values", () => {
  assert.equal(read({ requested_by: "7f3b2c1a-1111-4222-8333-944455556666" }).requester, "A teammate")
  const shown = read({ context: { args: { owner: { first_name: "Ada", ok: true } } } }).rows.map((r) => r[1]).join(" ")
  assert.equal(shown, "First name: Ada, Ok: Yes")
})

test("a job that only partly worked is never shown as done", () => {
  const pill = (status, outcome) => page.gvStatus(page.gvJob({ jobId: "j", status, result: { outcome: { status: outcome } } }).status)
  assert.deepEqual([...pill("completed", "partial_success")], ["st-wait", "Partly done"])
  assert.deepEqual([...pill("completed", "verification_inconclusive")], ["st-wait", "Not confirmed"])
  assert.deepEqual([...pill("completed", "failed")], ["st-fail", "Failed"])
  assert.deepEqual([...pill("completed", "verified")], ["st-done", "Done"])
})
