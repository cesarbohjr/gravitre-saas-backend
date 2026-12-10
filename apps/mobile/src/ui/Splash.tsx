/// <reference types="vite/client" />
import { useEffect, useState, type CSSProperties } from "react"
import campaigns from "../assets/art/market-campaigns.svg"
import finance from "../assets/art/market-finance.svg"
import schedules from "../assets/art/spot-schedules.svg"
import security from "../assets/art/market-security.svg"
import revenue from "../assets/art/market-revenue.svg"
import support from "../assets/art/market-support.svg"
import "./splash.css"

/*
 * "Gravity", the animated launch screen, drawn from Gravitre's illustration library (founder,
 * 2026-12-10: "use the artwork and graphic libraries"; no people). The library's hub, the dark tile
 * with three green bars, sits on the library's textured sand. Six object cards from the library
 * (revenue, security, schedules, support, campaigns, finance) arrive, connect to the hub over the
 * library's grey cables with a green flow, get their green check, and are pulled into the hub before
 * it hands off to the app loading underneath. Frame 0 matches the static frame in index.html.
 * Plays once per cold launch. With Reduce Motion it is a short crossfade.
 */
export const SPLASH_MS = 2600
export const SPLASH_REDUCED_MS = 1000

/** The library cards, clockwise from the top right, on an ellipse around the hub. */
const CARDS: { id: string; src: string }[] = [
  { id: "revenue", src: revenue },
  { id: "security", src: security },
  { id: "schedules", src: schedules },
  { id: "support", src: support },
  { id: "campaigns", src: campaigns },
  { id: "finance", src: finance },
]
const SPOTS = [
  { x: 66, y: -176 }, { x: 124, y: 0 }, { x: 66, y: 176 },
  { x: -66, y: 176 }, { x: -124, y: 0 }, { x: -66, y: -176 },
]

function place(i: number) {
  return SPOTS[i]
}

/** The library's hub: a dark tile with three green bars. */
export function LibraryHub({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 64 64" aria-hidden="true" focusable="false">
      <rect width="64" height="64" rx="16" fill="#22272D" />
      <rect className="sp-bar" x="14" y="16" width="36" height="7" rx="3.5" fill="#4CC27F" />
      <rect className="sp-bar" x="14" y="29" width="28" height="7" rx="3.5" fill="#2E9E5B" />
      <rect className="sp-bar" x="14" y="42" width="20" height="7" rx="3.5" fill="#1F7A4A" />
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
        <svg className="sp-grain" width="100%" height="100%">
          <filter id="sp-grain-f" x="0" y="0" width="100%" height="100%">
            <feTurbulence type="fractalNoise" baseFrequency="1.1" numOctaves="2" stitchTiles="stitch" />
            <feColorMatrix values="0 0 0 0 0.15 0 0 0 0 0.13 0 0 0 0 0.1 0.9 0 0 0 -0.38" />
          </filter>
          <rect width="100%" height="100%" filter="url(#sp-grain-f)" />
        </svg>
        <div className="sp-blob" />
        <div className="sp-field">
        <svg className="sp-cables" width="1" height="1">
          {CARDS.map((card, i) => {
            const { x, y } = place(i)
            const d = `M${x} ${y}Q0 ${y} 0 0`
            const style = { "--i": i } as CSSProperties
            return (
              <g key={card.id} style={style}>
                <path className="sp-cable" d={d} pathLength={1} />
                <path className="sp-flow" d={d} pathLength={1} />
              </g>
            )
          })}
        </svg>
        {CARDS.map((card, i) => {
          const { x, y } = place(i)
          const style = { "--x": `${x}px`, "--y": `${y}px`, "--i": i } as CSSProperties
          return (
            <div key={card.id} className="sp-tw" style={style}>
              <div className="sp-card">
                <img src={card.src} alt="" draggable={false} />
                <b className="sp-tick">
                  <svg viewBox="0 0 24 24" width="12" height="12"><path d="M6 12.5l4 4L18 8" /></svg>
                </b>
              </div>
            </div>
          )
        })}
        </div>
        <div className="sp-hubx">
          <div className="sp-hubbeat">
            <div className="sp-halo" />
            <LibraryHub className="sp-hub" />
          </div>
        </div>
        <div className="sp-word">Gravitre</div>
        <div className="sp-tag">Your agents, connected</div>
      </div>
    </div>
  )
}
