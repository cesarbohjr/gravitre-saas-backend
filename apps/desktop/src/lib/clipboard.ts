export type Attachment = { id: string; label: string; text: string; icon: "clip" }

/** Reads the clipboard as an attachment ("Clipboard · 6 lines"); null when it is empty or unreadable. */
export async function clipboardAttachment(): Promise<Attachment | null | "denied"> {
  try {
    const text = (await navigator.clipboard.readText()).trim()
    if (!text) return null
    const lines = text.split(/\r?\n/).filter((l) => l.trim()).length
    return { id: `clip-${Date.now()}`, label: `Clipboard · ${lines} ${lines === 1 ? "line" : "lines"}`, text: text.slice(0, 8000), icon: "clip" }
  } catch {
    return "denied"
  }
}

/** The message sent to the assistant: what was typed, then each attachment as quoted context. */
export function withAttachments(text: string, attachments: Attachment[]): string {
  if (!attachments.length) return text
  const blocks = attachments.map((a) => `${a.label}:\n"""\n${a.text}\n"""`)
  return `${text}\n\n${blocks.join("\n\n")}`
}
