"use client"

import { Copy } from "lucide-react"
import { toast } from "./overlays/toast"
import { Button } from "@/components/ui/button"

async function copyText(value: string, what: string) {
  try {
    await navigator.clipboard.writeText(value)
    toast.success(`${what} copied`)
    return true
  } catch {
    toast.error(`Could not copy the ${what.toLowerCase()}`)
    return false
  }
}

export function CopyRow({ label, value }: { label: string; value: string | null }) {
  return (
    <div className="space-y-1">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <div className="flex items-center gap-2">
        <code className="min-w-0 flex-1 break-all rounded bg-secondary px-3 py-2 text-xs">{value ?? "Loading"}</code>
        <Button
          variant="outline"
          className="min-h-11"
          aria-label={`Copy ${label}`}
          disabled={!value}
          onClick={() => value && void copyText(value, label)}
        >
          <Copy className="h-4 w-4" aria-hidden />
        </Button>
      </div>
    </div>
  )
}
