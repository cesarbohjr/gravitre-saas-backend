/** What stopped a workflow from being saved, in the words of the canvas. Core names steps by id and settings by field. */
export function saveProblem(message: string, nodes: ReadonlyArray<{ id: string; name: string }>): { message: string; nodeId?: string } {
  if (/steps must (not be empty|be an array)/.test(message)) return { message: "Add at least one step first." }
  if (/exceeds maximum \((\d+) steps\)/.test(message)) {
    return { message: `A workflow can have up to ${message.match(/\((\d+) steps\)/)?.[1]} steps. Remove some, or split it in two.` }
  }
  if (/zero edges/.test(message)) return { message: "The steps aren’t connected. Drag a line from each step to the next one." }
  const id = message.match(/\bstep ['"]([^'"]+)['"]/)?.[1]
  const node = nodes.find((n) => n.id === id)
  if (!node) return { message }
  const setting = message.match(/\bparam ['"]([^'"]+)['"]/)?.[1]?.replace(/[_.]+/g, " ")
  const what = /missing config\.action/.test(message)
    ? "choose what it should do"
    : /not in the tool catalog/.test(message)
      ? "its action isn’t available any more. Choose another"
      : setting
        ? `check “${setting}”. It uses a value that isn’t there when this step runs`
        : "open it and check its settings"
  return { message: `“${node.name}”: ${what}.`, nodeId: node.id }
}
