import type { ReactNode } from "react"
import { GravitreMark } from "@/components/brand/gravitre-mark"
import { cn } from "@/lib/utils"

/** The frame for pages outside the app itself: the dark Gravitre bar, then one card with its illustration. */
export function StartShell({ art, wide, above, children }: { art?: string; wide?: boolean; above?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col bg-[color:var(--g-canvas)] text-foreground">
      <header className="flex h-12 shrink-0 items-center gap-2.5 bg-[#0B0C0C] px-5">
        <GravitreMark className="h-4 text-[#19C37D]" title="" aria-hidden />
        <span className="text-[15px] font-semibold text-white">Gravitre</span>
      </header>
      <main className={cn("mx-auto flex w-full flex-1 flex-col justify-center gap-6 px-4 py-8", wide ? "max-w-2xl" : "max-w-md")}>
        {above}
        <section className="overflow-hidden rounded-[18px] border border-[color:var(--g-border-default)] bg-[color:var(--g-surface-1)]">
          {/* eslint-disable-next-line @next/next/no-img-element -- a decorative local SVG */}
          {art ? <img src={`/illustrations/${art}.svg`} alt="" className="h-40 w-full bg-[color:var(--g-surface-2)] object-cover sm:h-48" /> : null}
          <div className="flex flex-col gap-4 p-5 sm:p-7">{children}</div>
        </section>
      </main>
    </div>
  )
}

/** The code shown on both screens, so the person can check they match. */
export function SignInCode({ code }: { code: string }) {
  return (
    <div className="rounded-[12px] bg-[color:var(--g-surface-2)] p-4 text-center">
      <p className="text-[13px] text-muted-foreground">Sign-in code</p>
      <p className="mt-1 font-mono text-2xl font-semibold tracking-[0.2em]">{code.replace(/^(.{3}) ?(.{3})$/, "$1 $2")}</p>
    </div>
  )
}
