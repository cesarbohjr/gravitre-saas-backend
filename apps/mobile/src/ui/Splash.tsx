import { useEffect, useState, type CSSProperties, type ComponentType, type SVGProps } from "react"
import {
  AnthropicLogo,
  HubSpotLogo,
  LinearLogo,
  NotionLogo,
  OpenAILogo,
  SalesforceLogo,
  SlackLogo,
  ZapierLogo,
} from "./connector-logos"
import "./splash.css"

/*
 * The animated launch screen (founder, 2026-12-10: "use this as a splash screen to match mobile",
 * with the web CTA "Connect your stack. Put Gravitre to work."). It is the web CTA orbit
 * (apps/web/components/marketing/nodus/cta.tsx, the phone layout: a 340 px orbit above the heading)
 * with the same rings and tiles, its most important connector marks once each,, and the Gravitre hub at its centre. The rings open,
 * the connectors arrive and orbit, the heading rises, and the screen hands off to the app loading
 * underneath. Frame 0 matches the static frame in index.html. Plays once per cold launch.
 * With Reduce Motion it is a short crossfade.
 */
export const SPLASH_MS = 2600
export const SPLASH_REDUCED_MS = 1000

type Logo = ComponentType<SVGProps<SVGSVGElement>>

/*
 * Eight connectors, each once (founder: only the most important, no duplicates), placed
 * symmetrically: 2 on the inner ring, 2 on the middle ring a quarter turn round, 4 on the outer ring
 * between them. All rings turn together, one slow turn, so the pattern stays symmetrical.
 */
/* One turn takes 16 s (splash.css). */
const SIZE = 340
const RINGS: { scale: number; offset: number; logos: Logo[] }[] = [
  { scale: 0.42, offset: 0, logos: [SlackLogo, HubSpotLogo] },
  { scale: 0.68, offset: 90, logos: [SalesforceLogo, NotionLogo] },
  { scale: 0.94, offset: 45, logos: [OpenAILogo, LinearLogo, AnthropicLogo, ZapierLogo] },
]

const BAR = "M6 160C1 160-2 156 1 152L59 72C91 27 138 0 186 0H628C636 0 640 6 635 13L576 94C543 137 498 160 450 160Z"

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches
}

function Orbit() {
  let order = 0
  return (
    <div className="sp-orbit" style={{ width: SIZE, height: SIZE }}>
      {[2, 1, 0].map((r) => (
        <div key={`bg-${r}`} className={`sp-ring sp-ring-${r}`} style={{ width: Math.round(SIZE * RINGS[r].scale), height: Math.round(SIZE * RINGS[r].scale), "--r": r } as CSSProperties} />
      ))}
      {RINGS.map((ring, r) => {
        const logos = ring.logos
        const diameter = Math.round(SIZE * ring.scale)
        return (
          <div key={`ring-${r}`} className="sp-spin" style={{ width: diameter, height: diameter }}>
            {logos.map((LogoMark, i) => {
              const angle = ring.offset + (360 / logos.length) * i
              const delay = { "--o": order++ } as CSSProperties
              return (
                <div key={i} className="sp-slot" style={{ transform: `rotate(${angle}deg) translateX(${diameter / 2}px)` }}>
                  <div style={{ transform: `rotate(${-angle}deg)` }}>
                    <div className="sp-spin-tile rev">
                      <div className="sp-tile" style={delay}><LogoMark className="sp-logo" /></div>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        )
      })}
      <div className="sp-hub">
        <svg viewBox="0 0 640 367" aria-hidden="true" focusable="false">
          <path d={BAR} />
          <path d={BAR} transform="translate(0 207)" />
        </svg>
      </div>
    </div>
  )
}

export function Splash({ onDone }: { onDone?: () => void }) {
  const [done, setDone] = useState(false)
  const [reduced] = useState(prefersReducedMotion)

  useEffect(() => {
    if (done) return
    const timer = window.setTimeout(() => {
      setDone(true)
      onDone?.()
    }, reduced ? SPLASH_REDUCED_MS : SPLASH_MS)
    return () => window.clearTimeout(timer)
  }, [reduced, onDone, done])

  // A tap skips it: nobody waits on an animation to reach their approvals.
  const skip = () => {
    setDone(true)
    onDone?.()
  }

  if (done) return null
  return (
    <div className={reduced ? "splash reduced" : "splash"} data-testid="splash" role="status" onPointerDown={skip}>
      <span className="sr-only">Gravitre is starting</span>
      <div className="sp-stage" aria-hidden="true">
        <Orbit />
        <p className="sp-head">
          <span>Connect your stack.</span>
          <span>Put Gravitre to work.</span>
        </p>
      </div>
    </div>
  )
}
