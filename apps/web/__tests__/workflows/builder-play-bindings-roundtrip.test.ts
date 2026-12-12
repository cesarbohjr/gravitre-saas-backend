import { describe, expect, it } from "vitest"
import { apiGraphToCanvasNodes, canvasToSavePayload } from "@/lib/workflows/builder-persistence"

/**
 * Front half of the installed-Play canvas re-save (directive 7655573489; Core owns the save contract, claim
 * 7655553089). Opening the canvas and saving it unchanged must send every `$name` runtime-input binding
 * (invoke_tool config.params / config.param_sources) back exactly as the builder read returned it.
 * Synthetic graph shaped like GET /api/workflows/{id}/builder for a Play install (connector + pack-style task).
 */
const apiNodes = [
  {
    id: "step-lookup",
    node_type: "connector",
    type: "connector",
    name: "Look up ticket",
    config: {
      vendor: "freshservice",
      action: "freshservice.get_ticket",
      params: { ticket_id: "$ticket_id", include: "requester" },
      param_sources: { requester_email: "$requester_email" },
    },
    position: { x: 0, y: 0 },
    metadata: { vendor: "freshservice" },
  },
  {
    id: "step-note",
    node_type: "task",
    type: "task",
    name: "Write note",
    requires_connector: "hubspot",
    config: {
      action: "hubspot.create_note",
      requires_connector: "hubspot",
      params: { body: "$note_body", contact: "$hubspot_connector_id" },
    },
    position: { x: 240, y: 0 },
    metadata: {},
  },
]
const apiEdges = [{ from_node_id: "step-lookup", to_node_id: "step-note", fromNodeId: "step-lookup", toNodeId: "step-note" }]

const bindings = (nodes: Array<{ id: string; config?: Record<string, unknown> }>) =>
  Object.fromEntries(nodes.map((n) => [n.id, { params: n.config?.params, param_sources: n.config?.param_sources }]))

describe("installed Play canvas: unchanged save keeps declared runtime inputs", () => {
  it("sends every $ binding back exactly as read, on the same nodes and edge", () => {
    const canvas = apiGraphToCanvasNodes(apiNodes, apiEdges)
    const payload = canvasToSavePayload(canvas)
    expect(payload.nodes.map((n) => n.id)).toEqual(["step-lookup", "step-note"])
    expect(bindings(payload.nodes as never)).toEqual(bindings(apiNodes))
    expect(payload.edges).toEqual([{ fromNodeId: "step-lookup", toNodeId: "step-note" }])
  })

  it("a second open-and-save cycle is stable (no drift after reload)", () => {
    const first = canvasToSavePayload(apiGraphToCanvasNodes(apiNodes, apiEdges))
    const reread = first.nodes.map((n) => ({ ...n, node_type: n.type }))
    const second = canvasToSavePayload(apiGraphToCanvasNodes(reread as never, apiEdges))
    expect(bindings(second.nodes as never)).toEqual(bindings(apiNodes))
  })
})
