import { useEffect, useRef, useState } from "react"
import type { Api } from "@companion/api"
import { providerMark } from "@companion/brands"
import { briefingArt } from "@companion/../art"
import { briefingQuestion, connectPath, goalPath, type BriefingView } from "@web/components/briefing/briefing-model"
import { BusinessBriefingView } from "@web/components/briefing/briefing-view"
import { useBriefing } from "@web/components/briefing/use-briefing"
import "@web/components/briefing/briefing.css"
import { onResume } from "../lib/lifecycle"
import { currentPlatform } from "../lib/platform"
import { darkNow, onDark } from "../lib/theme"
import { Icon, Mark } from "../ui/icons"

type Props = {
  api: Pick<Api, "briefing" | "readBusiness">
  appBase: string
  stillCurrent: () => boolean
  onBack: () => void
  /** Asks the question and reads the answer aloud. */
  onTalk: (question: string) => void
  /** Opens a page of the website, or a record in its own app, in the phone's browser. */
  openPage: (path: string) => void
}

function AppLogo({ app, size, dark, base }: { app: string; size: number; dark: boolean; base: string }) {
  const [failed, setFailed] = useState(false)
  const mark = providerMark(app)
  if (app === "gravitre") return <Mark size={size} />
  if (!mark || failed) return <span aria-hidden="true" className="brief-letter" style={{ width: size, height: size }}>{app.slice(0, 1).toUpperCase()}</span>
  const plate = !dark && mark.lightPlate ? " plate-ink" : dark && mark.darkPlate ? " plate-bone" : ""
  return <img className={`brief-logo${plate}`} src={`${base}${dark ? mark.srcDark : mark.src}`} alt="" width={size} height={size} onError={() => setFailed(true)} />
}

/** The business briefing, under Today. Everything that changes something opens the website, signed in as the same person. */
export function Briefing({ api, appBase, stillCurrent, onBack, onTalk, openPage }: Props) {
  const { view, failed, asking, problem, load, readAgain } = useBriefing(api, stillCurrent)
  const [dark, setDark] = useState(darkNow)
  const heading = useRef<HTMLParagraphElement>(null)
  useEffect(() => onDark(() => setDark(darkNow())), [])
  useEffect(() => onResume(() => void load()), [load])
  useEffect(() => heading.current?.focus(), [])
  // Pulling down from the top loads what Gravitre has now. Reading the apps again is its own button.
  useEffect(() => {
    let from: number | null = null
    const start = (e: TouchEvent) => { from = window.scrollY <= 0 && !document.querySelector("dialog[open]") ? e.touches[0].clientY : null }
    const end = (e: TouchEvent) => { if (from !== null && e.changedTouches[0].clientY - from > 90) void load() }
    window.addEventListener("touchstart", start, { passive: true })
    window.addEventListener("touchend", end, { passive: true })
    return () => { window.removeEventListener("touchstart", start); window.removeEventListener("touchend", end) }
  }, [load])
  const talk = (v: BriefingView) => onTalk(briefingQuestion(v))
  return (
    <main className="screen briefing">
      <div className="dnav brief-nav">
        <button className="nav-btn" aria-label="Back to Today" onClick={onBack}><Icon name="back" /></button>
        <p className="muted" ref={heading} tabIndex={-1}>{view?.readAt ? `Read ${view.readAt.replace(/^Today/, "today")} · pull to refresh` : "Business briefing"}</p>
        {view?.time ? <button className="nav-btn" aria-label="Talk it through" onClick={() => talk(view)}><Icon name="wave" size={22} /></button> : null}
      </div>
      {!view && !failed ? <p className="muted" role="status">Loading the briefing…</p> : null}
      {failed ? (
        <div role="alert" className="note error">
          <p>{view ? "Couldn’t reach Gravitre. This is what was loaded last." : "Couldn’t load the briefing. Nothing was changed."}</p>
          <button className="btn secondary" onClick={() => void load()}>Load again</button>
        </div>
      ) : null}
      {view ? (
        <BusinessBriefingView
          view={view}
          layout="narrow"
          heading="h2"
          className={`${dark ? "bz-dark" : ""}${currentPlatform() === "android" ? " bz-android" : ""}`.trim()}
          art={briefingArt}
          asking={asking}
          problem={problem}
          logo={(app, size, onDark) => <AppLogo app={app} size={size} dark={dark || Boolean(onDark)} base={appBase} />}
          actions={{
            talk: () => talk(view),
            read: () => void readAgain(),
            goal: (story) => openPage(goalPath(story)),
            connect: (to) => openPage(connectPath(to)),
            open: openPage,
          }}
        />
      ) : null}
    </main>
  )
}
