// @vitest-environment jsdom
import { act, type ReactNode, useState } from "react"
import { createRoot, type Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ActionValuesForm } from "@/components/workflows/action-values-form"
import { actionInputs, chosenRecordFields, fieldHolder, isUnfinished, missingValues, otherInputs, readValue, stepConnection, stepsBefore, withoutValues, writeValue } from "@/lib/workflows/action-values"
import { connectorConfigWithBind } from "@/lib/workflows/builder-connector-bind"

const swr = vi.hoisted(() => ({ answer: {} as Record<string, unknown>, asked: [] as unknown[] }))
vi.mock("swr", () => ({ default: (key: unknown) => { swr.asked.push(key); return { mutate: vi.fn(), ...(key ? swr.answer : {}) } } }))

const ACTION = "hubspot.deals.update"
const SCHEMA = {
  type: "object", required: ["deal_id"],
  properties: {
    connector_id: { type: "string" }, limit: { type: "integer" }, properties: { type: "object" },
    deal_id: { type: ["string", "integer"], description: "The deal to change." }, tags: { type: "array", items: { type: "string" } }, dealname: { type: "string" },
  },
}
const FIELDS = [
  { name: "renewal_tier", label: "Renewal tier", type: "enumeration", custom: true, several: false, fixed_choices: true, choices: [{ value: "gold", label: "Gold" }] },
  { name: "amount", label: "Amount", type: "number", custom: false, several: false, fixed_choices: false, choices: [] },
]

describe("what a step says it sends", () => {
  it("offers what the action takes, and never the connection or the record's whole field list", () => {
    expect(actionInputs("other.update", SCHEMA).map((i) => [i.key, i.kind, i.required])).toEqual([
      ["deal_id", "text", true], ["limit", "number", false], ["properties", "json", false], ["tags", "list", false], ["dealname", "text", false]])
    // The writer sends the record's ID and its fields, so a loose "dealname" would be typed for nothing.
    expect(actionInputs(ACTION, SCHEMA).map((i) => i.key)).toEqual(["deal_id"])
    expect(actionInputs("other.thing", { properties: { properties: { type: "object" }, on: { type: "boolean" }, size: { type: "string", enum: ["big_one"] } } })
      .map((i) => [i.key, i.kind, i.choices?.[0]?.label])).toEqual([["properties", "json", undefined], ["on", "yesno", undefined], ["size", "choice", "Big one"]])
    expect(actionInputs(ACTION, undefined)).toEqual([])
  })

  it("keeps each value in the one place the run reads it from", () => {
    const start = { action: ACTION, connector_id: "c1" }
    let config = writeValue(start, "deal_id", { source: "event", path: "deal.id" })
    config = writeValue(config, "properties.amount", { source: "typed", value: "5" })
    config = writeValue(config, "properties.renewal_tier", { source: "step", stepId: "s1", path: " result . tier " })
    expect(config).toEqual({
      ...start, params: { properties: { amount: "5" } },
      param_sources: { deal_id: { from_event: ["deal", "id"] }, "properties.renewal_tier": { from_step: "s1", path: ["result", "tier"] } },
    })
    expect(readValue(config, "properties.renewal_tier")).toEqual({ source: "step", stepId: "s1", path: "result.tier" })
    // Typing a value replaces the one taken from elsewhere. Clearing everything leaves the step as it began.
    config = writeValue(config, "deal_id", { source: "typed", value: "77" })
    expect([config.params, "deal_id" in (config.param_sources as object)]).toEqual([{ properties: { amount: "5" }, deal_id: "77" }, false])
    for (const key of ["deal_id", "properties.amount", "properties.renewal_tier"]) config = writeValue(config, key, undefined)
    expect(config).toEqual(start)
  })

  it("keeps what a template set until someone changes it, and carries nothing over to another action", () => {
    const config = { action: ACTION, params: { deal_id: "$deal_id" }, param_sources: { owner: "$owner", limit: 5 } }
    expect([readValue(config, "deal_id")?.source, readValue(config, "owner")?.source, readValue(config, "limit")]).toEqual(["template", "template", { source: "typed", value: 5 }])
    expect(connectorConfigWithBind(withoutValues(config), { action: "slack.post" })).toEqual({ action: "slack.post", tool_action: "slack.post" })
  })

  it("takes a part of the item a loop is at, or the item itself", () => {
    const config = writeValue(writeValue({}, "deal_id", { source: "item", path: "" }), "owner", { source: "item", path: "owner.id" })
    expect(config).toEqual({ param_sources: { deal_id: { from_item: [] }, owner: { from_item: ["owner", "id"] } } })
    expect([readValue(config, "owner"), isUnfinished(readValue(config, "deal_id"))]).toEqual([{ source: "item", path: "owner.id" }, false])
  })

  it("empties a field only when that is chosen, and says so in one place", () => {
    const start = { params: { deal_id: "7", properties: { tier: "gold", note: "x" }, clear_fields: ["old"] } }
    const config = writeValue(start, "properties.tier", { source: "clear" })
    expect(config).toEqual({ params: { deal_id: "7", properties: { note: "x" }, clear_fields: ["old", "tier"] } })
    expect([readValue(config, "properties.tier"), readValue(config, "properties.other")]).toEqual([{ source: "clear" }, undefined])
    expect(chosenRecordFields(config, "properties")).toEqual(["note", "old", "tier"])
    expect(otherInputs(config, actionInputs(ACTION, SCHEMA), "properties")).toEqual([])
    expect(isUnfinished({ source: "clear" })).toBe(false)
    // Given a value again, or removed: it isn't emptied any more.
    const again = writeValue(writeValue(config, "properties.tier", { source: "typed", value: "silver" }), "properties.old", undefined)
    expect(again).toEqual({ params: { deal_id: "7", properties: { note: "x", tier: "silver" } } })
    // A Salesforce step that keeps its fields under the other name still shows them all.
    expect(fieldHolder("salesforce.leads.update", { params: { properties: { A__c: 1 }, clear_fields: ["B__c"] } })).toBe("properties")
  })

  it("says what is still missing", () => {
    const inputs = actionInputs("other.update", SCHEMA)
    expect(missingValues({}, inputs)).toEqual(["Deal ID"])
    expect(missingValues({ params: { deal_id: 0 }, param_sources: { limit: { from_event: [] } } }, inputs)).toEqual(["Limit"])
  })

  it("shows what the step already sends even when the action's description doesn't name it", () => {
    const config = { params: { deal_id: "7", OWNER: "x", on: false, properties: { a: 1 }, body: { b: 2 } }, param_sources: { when: { from_event: ["at"] }, "properties.c": "$c", "fields.d": "$d" } }
    expect(otherInputs(config, actionInputs(ACTION, SCHEMA), "properties").map((i) => [i.key, i.kind]))
      .toEqual([["OWNER", "text"], ["on", "yesno"], ["body", "json"], ["when", "text"], ["fields.d", "text"]])
    expect(otherInputs(config, [], undefined).map((i) => i.key)).toContain("properties")
  })

  it("lists only steps that run before this one, and ends when steps loop", () => {
    const nodes = [{ id: "a", connections: ["b"] }, { id: "b", connections: ["c", "a"] }, { id: "c", connections: ["d"] }, { id: "d", connections: [] }]
    expect(stepsBefore(nodes, "c").map((n) => n.id)).toEqual(["b", "a"])
  })
})

describe("the form", () => {
  let host: HTMLDivElement
  let root: Root
  let saved: Record<string, unknown>
  beforeEach(() => {
    ;(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true
    host = document.body.appendChild(document.createElement("div")); root = createRoot(host); swr.asked = []
    swr.answer = { data: { action: ACTION, inputs: SCHEMA, state: "ready", holder: "properties", fields: FIELDS } }
  })
  afterEach(() => { act(() => root.unmount()); host.remove() })

  function Held({ start, action = ACTION }: { start: Record<string, unknown>; action?: string }): ReactNode {
    const [config, setConfig] = useState(start)
    saved = config
    return <ActionValuesForm action={action} changesRecords config={config} earlier={[{ id: "s1", name: "Find deal" }]} onChange={setConfig} />
  }
  const show = (start = {}, action?: string) => act(() => root.render(<Held key={JSON.stringify([start, action])} start={start} action={action} />))
  const box = (name: string) => [...host.querySelectorAll<HTMLInputElement | HTMLSelectElement>("input,select,textarea")]
    .find((el) => el.getAttribute("aria-label") === name || (el.id && host.querySelector(`label[for="${el.id}"]`)?.textContent?.startsWith(name)))!
  const enter = (name: string, value: string) => act(() => {
    const el = box(name)
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value")!.set!.call(el, value)
    el.dispatchEvent(new Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true }))
  })

  it("saves what is typed on the step itself", () => {
    show()
    enter("Deal ID", "77")
    expect(saved).toEqual({ params: { deal_id: "77" } })
    expect(host.textContent).toContain("Still needed: at least one field.")
    show({}, "other.update")
    enter("Limit", "5")
    enter("Tags", "a\n b \n")
    expect(saved).toMatchObject({ params: { limit: 5, tags: ["a", "b"] } })
  })

  it("adds a custom field, offers the app's own choices, and removes it again", () => {
    show({ params: { deal_id: "77" } })
    enter("Add a field", "renewal_tier")
    expect(host.textContent).toContain("Still needed: Renewal tier.")
    expect([...(box("Renewal tier (custom)") as HTMLSelectElement).options].map((o) => o.text)).toEqual(["Choose…", "Gold"])
    enter("Renewal tier (custom)", "gold")
    expect(saved).toEqual({ params: { deal_id: "77", properties: { renewal_tier: "gold" } } })
    act(() => host.querySelector<HTMLButtonElement>('[aria-label="Remove Renewal tier (custom)"]')!.click())
    expect(saved).toEqual({ params: { deal_id: "77" } })
  })

  it("can empty a field of a record that exists, and not of one being made", () => {
    const start = { params: { deal_id: "7", properties: { dealname: "Acme" } } }
    show(start)
    const name = [...host.querySelectorAll("select")].map((el) => el.getAttribute("aria-label")).find((l) => l?.startsWith("Where") && !l.includes("Deal ID"))!
    enter(name, "clear")
    expect(saved).toEqual({ params: { deal_id: "7", clear_fields: ["dealname"] } })
    expect(host.textContent).toContain("Whatever the record holds here is removed.")
    expect(host.textContent).not.toContain("Still needed")
    show(start, "hubspot.deals.create")
    expect([...host.querySelectorAll("option")].map((o) => o.textContent)).not.toContain("Empty this field")
  })

  it("takes a value from the event, and says someone has to approve it", () => {
    show()
    enter("Where Deal ID comes from", "event")
    enter("Deal ID", "deal.id")
    expect(saved).toEqual({ param_sources: { deal_id: { from_event: ["deal", "id"] } } })
    expect(host.textContent).toContain("Put an approval step before this one")
  })

  it("shows and removes a value the description doesn't name", () => {
    swr.answer = { data: { action: "x.y", inputs: null, state: "ready", fields: [] } }
    show({ params: { text: "hi" } }, "x.y")
    expect(host.textContent).toContain("only what this step already sends is shown")
    expect(box("Text").value).toBe("hi")
    act(() => host.querySelector<HTMLButtonElement>('[aria-label="Remove Text"]')!.click())
    expect(saved).toEqual({})
  })

  it("marks a field the app no longer has, and keeps what the step says", () => {
    show({ params: { deal_id: "77", properties: { gone: "x" } } })
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("no longer has this field")
    expect(box("gone").value).toBe("x")
  })

  it("reads the fields of the connection the step uses, and knows a Salesforce field in any case", () => {
    swr.answer = { data: { inputs: {}, state: "ready", holder: "fields", fields: [{ name: "Tier__c", label: "Tier", type: "picklist", custom: true, several: false, fixed_choices: false, choices: [] }] } }
    show({ params: { connector_id: "00000000-0000-0000-0000-000000000007", fields: { tier__c: "Gold" } } }, "salesforce.leads.update")
    expect(swr.asked.at(-1)).toBe("/api/connectors/catalog/fields/salesforce.leads.update?connector_id=00000000-0000-0000-0000-000000000007")
    expect(host.textContent).toContain("Tier (custom)")
    expect(host.textContent).not.toContain("no longer has this field")
  })

  it("adds to the fields a Salesforce step already keeps, so none of them is dropped", () => {
    const update = "salesforce.leads.update"
    expect([{}, { params: { properties: { a: 1 } } }, { param_sources: { "properties.a": "$a" } }, { params: { properties: { a: 1 }, fields: { b: 1 } } }].map((c) => fieldHolder(update, c)))
      .toEqual(["fields", "properties", "properties", "fields"])
    expect(fieldHolder(ACTION, {})).toBe("properties")
  })

  it("finds the connection in either place a step can name it, and ignores one a template fills in", () => {
    const id = "00000000-0000-0000-0000-000000000007"
    expect([stepConnection({ connector_id: id }), stepConnection({ params: { connector_id: id } }), stepConnection({ params: { connector_id: "$hubspot" } })]).toEqual([id, id, undefined])
  })

  it("takes a step's whole result, and reads both spellings of a step link", () => {
    for (const spec of [{ from_step: "s1", path: [] }, { fromStep: "s1" }]) {
      const value = readValue({ param_sources: { note: spec } }, "note")
      expect(value).toEqual({ source: "step", stepId: "s1", path: "" })
      expect([isUnfinished(value, true), isUnfinished(value)]).toEqual([false, true])
    }
  })

  it("always asks for a new contact's email, and won't let it be removed", () => {
    swr.answer = { data: { inputs: {}, state: "ready", holder: "properties", fields: [{ ...FIELDS[1], name: "email", label: "Email" }, FIELDS[0]] } }
    show({}, "hubspot.contacts.create")
    expect(host.textContent).toContain("Still needed: Email.")
    expect(host.querySelector('[aria-label="Remove Email"]')).toBeNull()
    enter("Email", "a@example.com")
    expect(saved).toEqual({ params: { properties: { email: "a@example.com" } } })
    expect(host.textContent).not.toContain("Still needed")
  })

  it("says why fields can't be chosen, and still takes the record's ID", () => {
    swr.answer = { data: { inputs: SCHEMA, state: "sign_in_again", fields: [] } }
    show()
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Sign in to the app again")
    expect(box("Deal ID")).toBeTruthy()
    swr.answer = { data: { inputs: { type: "object", properties: {} }, state: "ready", fields: [] } }
    show({}, "slack.ping")
    expect(swr.asked.at(-1)).toBe("/api/connectors/catalog/fields/slack.ping")
    expect(host.textContent).toBe("This action needs no other details.")
  })
})
