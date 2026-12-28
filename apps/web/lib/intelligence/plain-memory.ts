import { plainLabel } from "@/lib/display-names"

const ID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"

/** Written text without the ids and stored keys some older records carry inside it. */
export function withoutCodes(text: string | null | undefined): string {
  return (text ?? "")
    .replace(new RegExp(`(\\bthe |\\ba |\\ban )?\\b(workflow|recommendation|agent|run|goal|play|task|approval|connector|assignment|model)s?\\s+["“]?${ID}["”]?`, "gi"), (match: string, article: string | undefined, noun: string, at: number, all: string) => {
      const word = noun.toLowerCase()
      const phrase = `${article ?? (/^[aeiou]/.test(word) ? "an " : "a ")}${word}`
      return /^[A-Z]/.test(match) && (at === 0 || /[.!?:]\s*$/.test(all.slice(0, at))) ? phrase[0].toUpperCase() + phrase.slice(1) : phrase
    })
    .replace(new RegExp(`\\s*[(\\[]?${ID}[)\\]]?`, "gi"), "")
    .replace(/\b[a-z][a-z0-9]*(?:[_:][a-z0-9]+)+\b/g, (key, at: number, all: string) => {
      const words = plainLabel(key)
      return at === 0 || /[.!?]\s*$/.test(all.slice(0, at)) ? words : words[0].toLowerCase() + words.slice(1)
    })
    .trim()
}

/** What an agent remembered, as a sentence. Results are stored as "Outcome (workflow_failed); action=…; status=error". */
export function plainMemory(content: string): string {
  const parts = content.split(/;\s+/)
  if (!/^Outcome \([\w.:-]+\)$/.test(parts[0])) return withoutCodes(content)
  const field = (name: string) => parts.find((part) => part.startsWith(`${name}=`))?.slice(name.length + 1).trim()
  const action = field("action")
  const what = !action || action === "execute_task" ? "A task" : plainLabel(action, "A task")
  const status = (field("status") ?? "").toLowerCase()
  const error = withoutCodes(field("error"))
  if (error || ["error", "failed", "false"].includes(status)) return `${what} failed${error ? `: ${error}` : "."}`
  if (["completed", "true", "success"].includes(status)) return `${what} completed.`
  return status ? `${what}: ${plainLabel(status).toLowerCase()}.` : `${what}: no result recorded.`
}

/** Where a memory came from. Null when all that's stored is an internal key. */
export function plainMemorySource(source: string | null | undefined): string | null {
  const text = (source ?? "").trim()
  if (!text || text === "Not reported" || text === "Not available") return null
  if (/^(learn_outcome|outcome_learning)\b/.test(text)) return "Its own past work"
  return /\s/.test(text) ? withoutCodes(text) || null : plainLabel(text) || null
}
