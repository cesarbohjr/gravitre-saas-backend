import { useId, type ReactNode } from "react"
import { cn } from "@/lib/utils"
import "@/components/workspace/workspace.css"
import "@/components/workspace/ops-v4.css"
import "@/components/workspace/band-panel.css"

/** A white card with the pale band header used under the hero. */
export function BandPanel({ title, note, children, className }: { title: ReactNode; note?: ReactNode; children: ReactNode; className?: string }) {
  const id = useId()
  return (
    <div className="gv-ws bp-scope">
      <section className={cn("ov-panel", className)} aria-labelledby={id}>
        <div className="ov-band">
          <div className="ov-band-l">
            <span className="ov-dots" aria-hidden>
              <i />
              <i />
              <i />
            </span>
            <h2 id={id}>{title}</h2>
          </div>
          {note ? <span className="note">{note}</span> : null}
        </div>
        <div className="bp-body">{children}</div>
      </section>
    </div>
  )
}
