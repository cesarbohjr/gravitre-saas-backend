import { useEffect, useState, type CSSProperties } from "react"
import "./splash.css"

/*
 * "Gravity", the animated launch screen (founder, 2026-12-10). Built from the web app's Nodus parts:
 * the white hub with the black bar mark, a dot field, hairlines with a travelling pulse, and tool
 * tiles. The tools connect to the hub, the bars latch, and gravity pulls everything into the mark,
 * which then hands off to the app loading underneath. Frame 0 matches the static frame in
 * index.html, so the native launch screen, the web view and this overlay read as one picture.
 * Plays once per cold launch. With Reduce Motion it is a short crossfade.
 */
export const SPLASH_MS = 2600
export const SPLASH_REDUCED_MS = 1000

const BAR = "M6 160C1 160-2 156 1 152L59 72C91 27 138 0 186 0H628C636 0 640 6 635 13L576 94C543 137 498 160 450 160Z"

/** The six tools that connect, clockwise from the top right. */
const TOOLS: { id: string; d: string }[] = [
  { id: "mail", d: "M4 6.5h16v11H4z|M4.5 7l7.5 6 7.5-6" },
  { id: "chat", d: "M12 4.5c4.4 0 8 2.9 8 6.5s-3.6 6.5-8 6.5c-.9 0-1.8-.1-2.6-.4L5 19l1.2-3.3C4.8 14.5 4 12.9 4 11c0-3.6 3.6-6.5 8-6.5z" },
  { id: "crm", d: "M12 4.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z|M5 19.5c.8-3.2 3.6-5 7-5s6.2 1.8 7 5" },
  { id: "calendar", d: "M4.5 6h15v13.5h-15z|M4.5 10h15|M8.5 4v3.5|M15.5 4v3.5" },
  { id: "doc", d: "M6.5 3.5h7.5l4 4v13h-11.5z|M13.5 3.5v4.5h4.5|M9 12.5h6|M9 16h6" },
  { id: "data", d: "M12 4c4.1 0 7 1.2 7 2.8S16.1 9.6 12 9.6 5 8.4 5 6.8 7.9 4 12 4z|M5 6.8v10.4C5 18.8 7.9 20 12 20s7-1.2 7-2.8V6.8|M5 12c0 1.6 2.9 2.8 7 2.8s7-1.2 7-2.8" },
]

export function GravitreBars({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 640 367" aria-hidden="true" focusable="false">
      <path className="sp-b1" d={BAR} />
      <g transform="translate(0 207)">
        <path className="sp-b2" d={BAR} />
      </g>
    </svg>
  )
}

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches
}

export function Splash({ onDone }: { onDone?: () => void }) {
  const [done, setDone] = useState(false)
  const [reduced] = useState(prefersReducedMotion)

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDone(true)
      onDone?.()
    }, reduced ? SPLASH_REDUCED_MS : SPLASH_MS)
    return () => window.clearTimeout(timer)
  }, [reduced, onDone])

  if (done) return null
  return (
    <div className={reduced ? "splash reduced" : "splash"} data-testid="splash" role="status">
      <span className="sr-only">Gravitre is starting</span>
      <div className="sp-stage" aria-hidden="true">
        <div className="sp-dots" />
        <svg className="sp-orbit" viewBox="0 0 264 264"><circle cx="132" cy="132" r="128" /></svg>
        <div className="sp-swirl">
          {TOOLS.map((tool, i) => (
            <div key={tool.id} className="sp-spoke" style={{ "--a": `${-60 + 60 * i}deg`, "--i": i } as CSSProperties}>
              <div className="sp-line"><i className={i % 2 ? "sp-pulse info" : "sp-pulse"} /></div>
              <div className="sp-tw">
                <div className="sp-up">
                <div className="sp-tile">
                  <svg viewBox="0 0 24 24" className="ic line" width="22" height="22">
                    {tool.d.split("|").map((d) => <path key={d} d={d} />)}
                  </svg>
                  <b className="sp-tick">
                    <svg viewBox="0 0 24 24" width="12" height="12"><path d="M6 12.5l4 4L18 8" /></svg>
                  </b>
                </div>
                </div>
              </div>
            </div>
          ))}
        </div>
        <div className="sp-sys" />
        <div className="sp-hubx">
          <div className="sp-hubbeat">
            <div className="sp-rim"><i /></div>
            <div className="sp-hub"><GravitreBars className="sp-mark" /></div>
          </div>
        </div>
        <div className="sp-word">Gravitre</div>
        <div className="sp-tag">Your agents, connected</div>
      </div>
    </div>
  )
}
