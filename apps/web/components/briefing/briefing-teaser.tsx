import Link from "next/link"
import { latest, viewOf } from "@/components/briefing/use-briefing"
import { APP_ROUTES } from "@/lib/app-routes"
import type { IntelligenceOverviewResponse } from "@/lib/api"
import "./briefing.css"

/** The briefing's first lines on Intelligence, leading to its own page. */
export function BriefingTeaser({ overview }: { overview: IntelligenceOverviewResponse }) {
  if (!latest(null, overview)) return null // The page says what didn't load.
  const view = viewOf(overview, null)
  const art = view.mood === "ready" ? "team" : view.mood === "quiet" ? "operations" : "easel"
  return (
    <div className="bz">
      <section className="bz-hero bz-teaser" aria-labelledby="briefing-teaser">
        <div>
          <p className="bz-eyebrow">Business briefing{view.eyebrow ? ` · ${view.eyebrow}` : ""}</p>
          <h2 id="briefing-teaser">{view.title}</h2>
          <p className="bz-lead">{view.lead}</p>
          {view.meta ? <p className="bz-meta"><span className={`bz-dot bz-${view.incomplete ? "amber" : "green"}`} aria-hidden="true" /><span>{view.meta}</span></p> : null}
          {view.notice ? <p className="bz-meta" role="status"><span>{view.notice}</span></p> : null}
          <div className="bz-btns"><Link className="bz-b bz-solid" href={APP_ROUTES.businessBriefing}>Open the briefing</Link></div>
        </div>
        <div className="bz-art" aria-hidden="true"><img src={`/illustrations/briefing-${art}.svg`} alt="" /></div>
      </section>
    </div>
  )
}
