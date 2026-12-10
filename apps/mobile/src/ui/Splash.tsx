import { useEffect, useState, type CSSProperties, type ComponentType, type SVGProps } from "react"
import {
  AnthropicLogo,
  ClayLogo,
  HubSpotLogo,
  LinearLogo,
  NotionLogo,
  OpenAILogo,
  SalesforceLogo,
  SlackLogo,
  SupabaseLogo,
  ZapierLogo,
} from "./connector-logos"
import "./splash.css"

/*
 * The animated launch screen (founder, 2026-12-10: "use this as a splash screen to match mobile",
 * with the web CTA "Connect your stack. Put Gravitre to work."). It is the web CTA orbit
 * (apps/web/components/marketing/nodus/cta.tsx, the phone layout: a 340 px orbit above the heading)
 * with the same connector marks, rings and tiles, and the Gravitre hub at its centre. The rings open,
 * the connectors arrive and orbit, the heading rises, and the screen hands off to the app loading
 * underneath. Frame 0 matches the static frame in index.html. Plays once per cold launch.
 * With Reduce Motion it is a short crossfade.
 */
export const SPLASH_MS = 2600
export const SPLASH_REDUCED_MS = 1000

type Logo = ComponentType<SVGProps<SVGSVGElement>>

/** The web CTA's connector marks, in its order, split over three rings (2, 4, 7, inner to outer). */
const LOGOS: Logo[] = [
  HubSpotLogo, SlackLogo, SalesforceLogo, NotionLogo, ClayLogo, OpenAILogo, AnthropicLogo,
  ZapierLogo, LinearLogo, SupabaseLogo, HubSpotLogo, SalesforceLogo, ClayLogo,
]
const SIZE = 340
const RINGS = [
  { scale: 0.42, count: 2, seconds: 10 },
  { scale: 0.68, count: 4, seconds: 14 },
  { scale: 0.94, count: 7, seconds: 18 },
]

const BAR = "M6 160C1 160-2 156 1 152L59 72C91 27 138 0 186 0H628C636 0 640 6 635 13L576 94C543 137 498 160 450 160Z"

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches
}

function Orbit() {
  let cursor = 0
  let order = 0
  return (
    <div className="sp-orbit" style={{ width: SIZE, height: SIZE }}>
      {[2, 1, 0].map((r) => (
        <div key={`bg-${r}`} className={`sp-ring sp-ring-${r}`} style={{ width: Math.round(SIZE * RINGS[r].scale), height: Math.round(SIZE * RINGS[r].scale), "--r": r } as CSSProperties} />
      ))}
      {RINGS.map((ring, r) => {
        const logos = LOGOS.slice(cursor, cursor + ring.count)
        cursor += ring.count
        const diameter = Math.round(SIZE * ring.scale)
        const reverse = r % 2 === 1
        const spin = { animationDuration: `${ring.seconds}s` }
        return (
          <div key={`ring-${r}`} className={reverse ? "sp-spin rev" : "sp-spin"} style={{ width: diameter, height: diameter, ...spin }}>
            {logos.map((LogoMark, i) => {
              const angle = (360 / ring.count) * i
              const delay = { "--o": order++ } as CSSProperties
              return (
                <div key={i} className="sp-slot" style={{ transform: `rotate(${angle}deg) translateX(${diameter / 2}px)` }}>
                  <div style={{ transform: `rotate(${-angle}deg)` }}>
                    <div className={reverse ? "sp-spin-tile" : "sp-spin-tile rev"} style={spin}>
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
        <Orbit />
        <p className="sp-head">
          <span>Connect your stack.</span>
          <span>Put Gravitre to work.</span>
        </p>
      </div>
    </div>
  )
}
