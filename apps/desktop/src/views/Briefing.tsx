import { useEffect, useState } from "react"
import { briefingQuestion, connectPath, goalPath } from "@web/components/briefing/briefing-model"
import { BusinessBriefingView } from "@web/components/briefing/briefing-view"
import { useBriefing } from "@web/components/briefing/use-briefing"
import "@web/components/briefing/briefing.css"
import { useStore } from "../store"
import { briefingArt } from "../art"
import { Logo, Mark } from "../ui"

/** Owners and admins only, as Core decides; anyone else is told so instead of seeing an empty briefing. */
export function Briefing() {
  const { api, me, session, go, web, dark, scopeCheck } = useStore()
  const [current] = useState(scopeCheck)
  const { view, failed, asking, problem, load, readAgain } = useBriefing(api, current)
  const role = me?.organizations.find((o) => o.id === session.orgId)?.role
  // Coming back from signing in to an app in the browser shows what changed.
  useEffect(() => {
    const again = () => void load()
    window.addEventListener("focus", again)
    return () => window.removeEventListener("focus", again)
  }, [load])

  const say = (title: string, text: string, retry = false) => (
    <div className="briefing-none">
      <h1>{title}</h1>
      <p className="sub">{text}</p>
      {retry ? <button className="btn btn-k" onClick={() => void load()}>Try again</button> : null}
    </div>
  )
  return (
    <main className="scroll fade briefing" aria-label="Business briefing">
      {role && role !== "owner" && role !== "admin"
        ? say("The business briefing is for owners and admins", "Ask an owner or admin of this workspace to share what it says.")
        : !view
          ? failed ? say("Couldn’t load the briefing", "Nothing was changed.", true) : <p className="sub" role="status">Loading the briefing…</p>
          : (
            <BusinessBriefingView
              view={view}
              layout="desktop"
              className={dark ? "bz-dark" : ""}
              art={briefingArt}
              asking={asking}
              problem={problem ?? (failed ? "Couldn’t reach Gravitre. This is what was loaded last." : null)}
              logo={(app, size, onDark) => (app === "gravitre" ? <Mark width={size} height={Math.round(size * 0.573)} /> : <span aria-hidden="true"><Logo system={app} onDark={onDark} style={{ width: size, height: size }} /></span>)}
              actions={{
                talk: () => go({ view: "ask", ask: briefingQuestion(view), aloud: true }),
                read: () => void readAgain(),
                goal: (story) => web(goalPath(story)),
                connect: (to) => web(connectPath(to)),
                open: (href) => web(href),
              }}
            />
          )}
    </main>
  )
}
