"use client"

import { useState } from "react"

/** Copies the ids support needs. The ids themselves are never on screen. Put it last, inside a page's details. */
export function SupportReference({ ids, className }: { ids: Record<string, string | null | undefined>; className?: string }) {
  const [said, setSaid] = useState("")
  const text = Object.entries(ids).filter(([, id]) => id).map(([name, id]) => `${name}: ${id}`).join("\n")
  if (!text) return null
  return (
    <span className={className}>
      <button
        type="button"
        className="min-h-6 text-sm underline underline-offset-2"
        onClick={() => {
          void navigator.clipboard.writeText(text).then(() => setSaid("Copied"), () => setSaid("Couldn’t copy. Try again."))
        }}
      >
        Copy support reference
      </button>
      <span role="status" className="ml-2 text-sm">{said}</span>
    </span>
  )
}
