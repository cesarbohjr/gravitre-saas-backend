import { describe, expect, it } from "vitest"

import { saveProblem } from "@/lib/workflows/save-problem"

const nodes = [{ id: "n1", name: "Create ticket" }]

// Core's own words, from workflows/schema.py and workflows/binding_validation.py.
describe("what stopped a workflow from being saved", () => {
  it.each([
    ["definition.steps must not be empty", "Add at least one step first.", undefined],
    ["definition.steps exceeds maximum (50 steps)", "A workflow can have up to 50 steps. Remove some, or split it in two.", undefined],
    ["definition.graph has 3 nodes but zero edges — connections appear missing", "The steps aren’t connected. Drag a line from each step to the next one.", undefined],
    ["step 'n1' invoke_tool is missing config.action", "“Create ticket”: choose what it should do.", "n1"],
    ["step 'n1' action 'x.y' is not in the tool catalog", "“Create ticket”: its action isn’t available any more. Choose another.", "n1"],
    ["step 'n1' param 'due_by' from_step 'n9' does not exist", "“Create ticket”: check “due by”. It uses a value that isn’t there when this step runs.", "n1"],
    ["step 'n1' config must be an object", "“Create ticket”: open it and check its settings.", "n1"],
  ])("%s", (said, message, nodeId) => {
    expect(saveProblem(said, nodes)).toEqual(nodeId ? { message, nodeId } : { message })
  })

  it("leaves anything else as it was said", () => {
    for (const said of ["You don’t have permission to edit this workflow.", "step 'gone' config must be an object"]) {
      expect(saveProblem(said, nodes)).toEqual({ message: said })
    }
  })
})
