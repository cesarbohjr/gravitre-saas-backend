import { useEffect, useImperativeHandle, useState, type Ref } from "react"
import { createRoot } from "react-dom/client"
import { flushSync } from "react-dom"
import { answerSources } from "../../lib/context-sources"
import { briefingQuestion, connectPath, goalPath } from "./briefing-model"
import { BusinessBriefingView } from "./briefing-view"
import { useBriefing, type BriefingApi } from "./use-briefing"

/**
 * The briefing in the browser extension's side panel, and how the panel reads an answer's sources. The extension has no build of its own, so
 * scripts/build-extension-briefing.mjs turns this file and what it imports into apps/extension/briefing.js.
 */
type Logo = { src: string; srcDark: string; lightPlate: boolean; darkPlate: boolean } | null
type Host = {
  api: BriefingApi
  current: () => boolean
  /** Where the pictures are served from: the website. */
  base: string
  logo: (app: string) => Logo
  /** Asks the question and reads the answer aloud. */
  talk: (question: string) => void
  /** Opens a page of the website, or a record in its own app, in a new tab. */
  open: (to: string) => void
}
type Handle = { question: (ask: string) => string }

function AppLogo({ host, app, size, dark }: { host: Host; app: string; size: number; dark: boolean }) {
  const [failed, setFailed] = useState(false)
  const mark = app === "gravitre" ? null : host.logo(app)
  if (app === "gravitre") return <svg width={size} height={Math.round(size * 0.573)} viewBox="0 0 640 367" aria-hidden="true" fill="#19c37d"><path d={BAR} /><path d={BAR} transform="translate(0 207)" /></svg>
  if (!mark || failed) return <span className="logo" aria-hidden="true" style={{ width: size, height: size }}>{app.slice(0, 1).toUpperCase()}</span>
  const plate = !dark && mark.lightPlate ? " plate-ink" : dark && mark.darkPlate ? " plate-bone" : ""
  return <img className={`brief-logo${plate}`} src={`${host.base}${dark ? mark.srcDark : mark.src}`} alt="" width={size} height={size} onError={() => setFailed(true)} />
}
const BAR = "M6 160C1 160-2 156 1 152L59 72C91 27 138 0 186 0H628C636 0 640 6 635 13L576 94C543 137 498 160 450 160Z"

function Panel({ host, dark, handle }: { host: Host; dark: boolean; handle: Ref<Handle> }) {
  const { view, failed, asking, problem, load, readAgain } = useBriefing(host.api, host.current)
  useImperativeHandle(handle, () => ({ question: (ask) => (view ? briefingQuestion(view, ask) : ask) }), [view])
  // Coming back from signing in to an app in another tab shows what changed.
  useEffect(() => {
    const again = () => { if (!document.hidden) void load() }
    document.addEventListener("visibilitychange", again)
    return () => document.removeEventListener("visibilitychange", again)
  }, [load])
  if (!view) {
    return failed
      ? <div className="err" role="alert"><span className="grow">Couldn’t load the briefing. Nothing was changed.</span><button className="link" onClick={() => void load()}>Try again</button></div>
      : <p className="sub" role="status">Loading the briefing…</p>
  }
  return (
    <BusinessBriefingView
      view={view}
      layout="narrow"
      className={dark ? "bz-dark" : ""}
      art={(name) => `${host.base}/illustrations/${name}.svg`}
      asking={asking}
      problem={problem ?? (failed ? "Couldn’t reach Gravitre. This is what was loaded last." : null)}
      logo={(app, size, onDark) => <AppLogo host={host} app={app} size={size} dark={dark || Boolean(onDark)} />}
      actions={{
        talk: () => host.talk(briefingQuestion(view)),
        read: () => void readAgain(),
        goal: (story) => host.open(goalPath(story)),
        connect: (to) => host.open(connectPath(to)),
        open: host.open,
      }}
    />
  )
}

function mount(el: HTMLElement, host: Host, dark: boolean) {
  const root = createRoot(el)
  const handle: { current: Handle | null } = { current: null }
  const show = (on: boolean) => flushSync(() => root.render(<Panel host={host} dark={on} handle={handle} />))
  show(dark)
  return { theme: show, question: (ask: string) => handle.current?.question(ask) ?? ask, stop: () => root.unmount() }
}

Object.assign(window, { GvBriefing: { mount }, GvAnswerSources: answerSources })
