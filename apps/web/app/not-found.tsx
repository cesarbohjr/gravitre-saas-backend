import Link from "next/link"
import { StartShell } from "@/components/connect/start-shell"

export default function NotFound() {
  return (
    <StartShell art="moment-error">
      <h1 className="text-2xl font-semibold tracking-tight">Page not found</h1>
      <p className="text-sm text-muted-foreground">It may have moved, or the address may be wrong.</p>
      <Link className="inline-flex min-h-11 items-center justify-center self-start rounded-[10px] bg-primary px-5 text-sm font-semibold text-primary-foreground" href="/">
        Return to Gravitre
      </Link>
    </StartShell>
  )
}
