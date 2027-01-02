"use client"

import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react"
import { amount, type AreaTile, type BriefingChart, type BriefingView, type Connection, type Gap, type Story } from "./briefing-model"

/**
 * The business briefing for the website, desktop app and phone app. Each app passes what its buttons do and how it draws
 * an app's logo; what is shown, and in which order, is the same everywhere.
 */
export type BriefingActions = {
  /** Opens a conversation about the briefing. */
  talk: () => void
  /** Reads the apps again. */
  read: () => void
  goal: (story: Story) => void
  /** Opens the app's own sign-in, or the list of apps to connect. */
  connect: (to: Connection) => void
  /** Opens one record: a page of this workspace, or the app it came from. */
  open: (href: string) => void
}
type Props = {
  view: BriefingView
  actions: BriefingActions
  /** `auto` follows the room there is. */
  layout?: "auto" | "narrow" | "desktop"
  className?: string
  /** Where an illustration is. */
  art?: (name: string) => string
  /** An app's logo. `onDark` is set where the card behind it is dark in both themes. */
  logo: (app: string, size: number, onDark?: boolean) => ReactNode
  /** What a button that was pressed is waiting for, or what went wrong. */
  asking?: boolean
  problem?: string | null
  /** The phone's own title is the page heading, so the summary's is one level down. */
  heading?: "h1" | "h2" | "h3"
}

const PATHS = {
  voice: "M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4",
  refresh: "M20 11a8 8 0 0 0-14.6-4.5M4 4v4h4M4 13a8 8 0 0 0 14.6 4.5M20 20v-4h-4",
  goal: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zM12 7.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9z",
  chev: "m9 6 6 6-6 6",
  check: "m5 12.5 4.5 4.5L19 7.5",
  plug: "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4",
  x: "M6 6l12 12M18 6 6 18",
}
const Icon = ({ name, className = "bz-i" }: { name: keyof typeof PATHS; className?: string }) => (
  <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={name === "check" ? 2.2 : 1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={PATHS[name]} />
  </svg>
)

const PICTURES: Record<string, string> = { sales: "sales", finance: "finance", customers: "support", marketing: "marketing", operations: "operations", engineering: "product", people: "onboarding" }
const pct = (part: number, whole: number) => (whole > 0 ? `${Math.min(100, Math.max(0, (part / whole) * 100))}%` : "0%")
const Pill = ({ tone, children }: { tone: string; children: ReactNode }) => <span className={`bz-pill bz-${tone}`}>{children}</span>

/** The figures of a finding, drawn from the numbers it came with. */
function Chart({ chart, tone, dark = false }: { chart: BriefingChart; tone: string; dark?: boolean }) {
  const show = (v: number) => amount(v, chart.unit, chart.currency)
  if (chart.kind === "share") {
    if (dark) {
      return (
        <>
          <div className="bz-split" aria-hidden="true"><i style={{ width: pct(chart.part, chart.whole) }} />{chart.part < chart.whole ? <i /> : null}</div>
          <div className="bz-split-n bz-num">
            <div><b>{show(chart.part)}</b><span>{chart.part_label}</span></div>
            <div><b>{show(chart.whole - chart.part)}</b><span>{chart.rest_label}, of {show(chart.whole)}</span></div>
          </div>
        </>
      )
    }
    return (
      <>
        <p className="bz-fig bz-num"><b>{show(chart.part)}</b><span>of {show(chart.whole)} {chart.of}</span></p>
        <div className={`bz-meter bz-${tone}`} aria-hidden="true"><i style={{ width: pct(chart.part, chart.whole) }} /></div>
      </>
    )
  }
  const most = Math.max(...chart.rows.map((r) => r.value))
  if (dark) {
    return <div className="bz-rows bz-num">{chart.rows.map((r) => <div key={r.label}><span>{r.label} <b>{show(r.value)}</b></span><i style={{ width: pct(r.value, most) }} /></div>)}</div>
  }
  return (
    <div className={`bz-vs bz-num${chart.change ? " bz-then" : ""}${tone === "green" ? " bz-up" : ""}`}>
      {chart.rows.map((r) => <div key={r.label}><span>{r.label}</span><b>{show(r.value)}</b><i style={{ width: pct(r.value, most) }} /></div>)}
    </div>
  )
}

function Records({ story, open, all }: { story: Story; open?: (href: string) => void; all?: boolean }) {
  return (
    <ul>
      {story.records.slice(0, all ? undefined : 4).map((r, i) => (
        <li key={r.id ?? i} className="bz-rec bz-num">
          <b>{r.href && open ? <a href={r.href} onClick={(e) => { e.preventDefault(); open(r.href!) }}>{r.name || "No name"}</a> : r.name || "No name"}</b>
          {r.date || !r.value ? <span>{r.date}</span> : null}
          {r.value ? <strong>{r.value}</strong> : null}
        </li>
      ))}
    </ul>
  )
}

const GoalButton = ({ story, actions, small, ghost }: { story: Story; actions: BriefingActions; small?: boolean; ghost?: boolean }) =>
  story.goal ? (
    <button type="button" className={`bz-b${small ? " bz-sm" : ""}${ghost ? " bz-ghost" : ""}`} onClick={() => actions.goal(story)}>
      {small ? null : <Icon name="goal" />}Make this a goal{small ? <span className="bz-sr">: {story.title}</span> : null}
    </button>
  ) : null

/** Opens the page where a person asks for it. Nothing changes until it's approved there. */
const StartButton = ({ story, actions, ghost }: { story: Story; actions: BriefingActions; ghost?: boolean }) =>
  story.start && "path" in story.start ? (
    <button type="button" className={`bz-b${ghost ? " bz-ghost" : ""}`} onClick={() => story.start && "path" in story.start && actions.open(story.start.path)}>{story.start.label}</button>
  ) : null
const waiting = (story: Story) => (story.start && "waiting" in story.start ? story.start.waiting : null)

function StorySheet({ story, actions, logo, onClose }: { story: Story; actions: BriefingActions; logo: Props["logo"]; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const title = useId()
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal?.()
  }, [])
  return (
    <dialog ref={ref} aria-labelledby={title} onClose={onClose} onClick={(e) => { if (e.target === ref.current) ref.current?.close() }}>
      <div className="bz-d-top">
        <div><Pill tone={story.tone}>{story.status}</Pill><span className="bz-src">{logo(story.app, 16)}{from(story)}</span></div>
        <button type="button" className="bz-x" aria-label="Close" onClick={() => ref.current?.close()}><Icon name="x" /></button>
      </div>
      <div className="bz-d-body" tabIndex={0} role="group" aria-labelledby={title}>
        <h2 id={title}>{story.title}</h2>
        <p>{story.detail}</p>
        {story.chart ? <Chart chart={story.chart} tone={story.tone} /> : null}
        <Basis of={story} />
        <h3>Why it may matter</h3>
        <p>{story.why}</p>
        {waiting(story) ? <p>{waiting(story)}</p> : null}
        {story.reason ? <><h3>Why it’s placed here</h3><p>{story.reason}</p></> : null}
        {story.records.length ? (
          <div className="bz-recs">
            <h3>{story.recordsLabel}{story.order ? `. ${story.order}` : ""}</h3>
            <Records story={story} open={actions.open} all />
            {story.recordsShown ? <p className="bz-small">{story.recordsShown} The rest are in {story.source}.</p> : null}
          </div>
        ) : null}
        {story.figures.length ? (
          <>
            <h3>The figures behind it</h3>
            <dl className="bz-figs">{story.figures.map((f) => <div key={f.id}><dt>{f.label}</dt><dd className="bz-num">{f.value}</dd><dd>{f.meaning} {f.change}</dd></div>)}</dl>
          </>
        ) : null}
      </div>
      {story.goal ? <div className="bz-d-foot"><StartButton story={story} actions={actions} /><GoalButton story={story} actions={actions} /></div> : null}
    </dialog>
  )
}

function useNarrow(ref: RefObject<HTMLElement | null>, layout: Props["layout"]): boolean {
  const [narrow, setNarrow] = useState(false)
  useLayoutEffect(() => {
    const el = ref.current
    if (layout !== "auto" || !el) return
    const look = () => setNarrow(el.clientWidth > 0 && el.clientWidth < 640)
    look()
    if (typeof ResizeObserver === "undefined") return
    const watch = new ResizeObserver(look)
    watch.observe(el)
    return () => watch.disconnect()
  }, [ref, layout])
  return layout === "auto" ? narrow : layout === "narrow"
}

/** Always right after the figures: it speaks for them, not for why they may matter. */
const Basis = ({ of }: { of: Story }) => (of.basis ? <span className="bz-basis">{of.basis}</span> : null)
const from = (s: Story) => `${s.source}${s.partly ? ", partly read" : ""}`

export function BusinessBriefingView({ view, actions, layout = "auto", className = "", art = (name) => `/illustrations/${name}.svg`, logo, asking = false, problem, heading: H = "h1" }: Props) {
  const root = useRef<HTMLDivElement>(null)
  const readTitle = useRef<HTMLHeadingElement>(null)
  const narrow = useNarrow(root, layout)
  const desktop = layout === "desktop"
  const [openId, setOpenId] = useState<string | null>(null)
  const [why, setWhy] = useState(false)
  const id = useId()
  const told = view.mood === "ready" || view.mood === "quiet"
  const stories = [...(view.start ? [view.start] : []), ...view.others, ...view.good]
  const opened = stories.find((s) => s.id === openId)
  const busy = view.busy || asking
  const toRead = () => {
    readTitle.current?.focus({ preventScroll: true })
    readTitle.current?.scrollIntoView?.({ behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" })
  }
  const picture = (name: string) => art(`briefing-${name}`)

  const again = (label: string, solid = false) => (
    <button type="button" className={`bz-b${solid ? " bz-solid" : ""}`} onClick={actions.read} disabled={busy}><Icon name="refresh" />{busy ? "Reading…" : label}</button>
  )
  const meta = (text: string) => (
    <p className="bz-meta"><span className={`bz-dot bz-${view.incomplete ? "amber" : "green"}`} aria-hidden="true" /><span>{text} <button type="button" onClick={toRead}>What was read</button></span></p>
  )
  const buttons = <div className="bz-btns"><button type="button" className="bz-b bz-solid" onClick={actions.talk}><Icon name="voice" />Talk it through</button>{again("Read again")}</div>

  const hero = (
    <section className="bz-hero" aria-labelledby={`${id}-h`} aria-busy={view.mood === "reading" || undefined}>
      <div>
        <p className="bz-eyebrow">Business briefing{view.eyebrow ? ` · ${narrow ? view.time : view.eyebrow}` : ""}</p>
        <H className="bz-title" id={`${id}-h`}>{view.title}</H>
        <p className="bz-lead">{view.lead}</p>
        {view.mood === "reading" && view.progress.length ? (
          <ul className="bz-prog">
            {view.progress.map((p) => (
              <li key={`${p.app}${p.label}`} className={`bz-${p.state}`}>
                {logo(p.app, 16)}<b>{p.label}</b>
                {p.state === "now" ? <><i className="bz-spin" aria-hidden="true" /><em className="bz-sr">Reading now</em></> : <em>{p.state === "done" ? "Done" : "Waiting"}</em>}
              </li>
            ))}
          </ul>
        ) : null}
        {told ? <>{meta(narrow ? view.gap : view.meta)}{buttons}</> : null}
        {view.mood === "failed" ? <><div className="bz-btns">{again("Try again", true)}<button type="button" className="bz-b" onClick={() => actions.connect({})}>Check connectors</button></div>{view.meta ? meta(view.meta) : null}</> : null}
        {view.mood === "first" ? <div className="bz-btns"><button type="button" className="bz-b bz-go" onClick={() => actions.connect({ app: "hubspot" })}>{logo("hubspot", 16)}Connect HubSpot</button><button type="button" className="bz-b" onClick={() => actions.connect({})}>See all apps</button></div> : null}
        {view.mood === "start" ? <div className="bz-btns"><button type="button" className="bz-b bz-solid" onClick={actions.read} disabled={busy}><Icon name="refresh" />{busy ? "Starting…" : "Analyze my business"}</button></div> : null}
      </div>
      {view.mood === "reading" ? <div className="bz-skel" aria-hidden="true">{[90, 70, 80, 55].map((w) => <i key={w} style={{ width: `${w}%` }} />)}</div>
        : view.mood === "failed" ? <div className="bz-art bz-none" aria-hidden="true"><Icon name="plug" /></div>
        : <div className="bz-art" aria-hidden="true"><img src={picture(view.mood === "quiet" ? "operations" : view.mood === "ready" ? "team" : "easel")} alt="" /></div>}
    </section>
  )

  const head = (
    <header className="bz-d-head">
      <div><p className="bz-eyebrow">Business briefing · {view.eyebrow}</p><H className="bz-title" id={`${id}-h`}>{view.title}</H><p className="bz-lead">{view.lead}</p>{meta(view.meta)}</div>
      {buttons}
    </header>
  )

  const s = view.start
  const start = s ? (
    <section className="bz-start dark" aria-labelledby={`${id}-s`}>
      <div>
        <div className="bz-start-top"><span className="bz-kicker">Start here</span><span className="bz-src">{logo(s.app, 14, true)}{from(s)}</span></div>
        <h2 id={`${id}-s`}>{s.title}</h2>
        {s.chart ? <Chart chart={s.chart} tone={s.tone} dark /> : <p className="bz-point">{s.detail}</p>}
        <Basis of={s} />
        <p className="bz-point">{s.why}</p>
        {waiting(s) ? <p className="bz-point">{waiting(s)}</p> : null}
        <div className="bz-btns">
          <button type="button" className="bz-b bz-go" onClick={() => setOpenId(s.id)}>{s.records.length ? `See the ${s.recordsLabel}` : "See the figures"}</button>
          <StartButton story={s} actions={actions} ghost />
          <GoalButton story={s} actions={actions} ghost />
          {s.reason ? <button type="button" className="bz-why" aria-expanded={why} aria-controls={`${id}-w`} onClick={() => setWhy(!why)}>Why is this first?</button> : null}
        </div>
        {s.reason ? <p className="bz-reason" id={`${id}-w`} hidden={!why}>{s.reason}</p> : null}
      </div>
      {s.records.length && !narrow && !desktop ? (
        <div className="bz-start-list">
          <h3>{s.order}</h3>
          <Records story={s} open={actions.open} />
          <button type="button" className="bz-link" onClick={() => setOpenId(s.id)}>{s.recordsShown || s.records.length > 4 ? `See more of the ${s.recordsLabel}` : `See the ${s.recordsLabel}`} <Icon name="chev" /></button>
        </div>
      ) : null}
    </section>
  ) : null

  const extra = view.others.length + view.good.length
  const count = [view.others.length ? `${view.others.length} more` : "", view.good.length ? (view.good.length === 1 ? "one good sign" : `${view.good.length} good signs`) : ""].filter(Boolean).join(", then ")
  const row = (x: Story) => (
    <li key={x.id}>
      <button type="button" className={`bz-row${view.good.includes(x) ? " bz-good" : ""}`} onClick={() => setOpenId(x.id)}>
        <span className="bz-tile">{logo(x.app, 18)}</span>
        <span className="bz-t"><b>{x.title}</b><span className="bz-num">{x.line}</span><Basis of={x} /></span>
        <span className={`bz-dot bz-${x.tone}`} aria-hidden="true" /><span className="bz-sr">{x.status}</span><Icon name="chev" className="bz-chev" />
      </button>
    </li>
  )
  const more = !extra ? null : narrow || desktop ? (
    <section aria-labelledby={`${id}-o`}>
      {desktop ? null : <div className="bz-sec"><h2 id={`${id}-o`}>{s ? "What else stood out" : "What’s going well"}</h2></div>}
      <div className="bz-list">{desktop ? <h2 id={`${id}-o`}>{s ? "What else stood out" : "What’s going well"}</h2> : null}<ul>{[...view.others, ...view.good].map(row)}</ul></div>
    </section>
  ) : (
    <section aria-labelledby={`${id}-o`}>
      <div className="bz-sec"><h2 id={`${id}-o`}>{s ? "What else stood out" : "What’s going well"}</h2>{s ? <span>{count}</span> : null}</div>
      {view.others.length ? (
        <div className="bz-grid">
          {view.others.map((x) => (
            <article key={x.id} className="bz-card">
              <div className="bz-card-top"><Pill tone={x.tone}>{x.status}</Pill><span className="bz-src">{logo(x.app, 14)}{from(x)}</span></div>
              <h3>{x.title}</h3>
              {x.chart ? <Chart chart={x.chart} tone={x.tone} /> : null}
              {x.chart ? null : <p className="bz-note">{x.detail}</p>}
              <Basis of={x} />
              <p className="bz-note">{x.why}</p>
              <div className="bz-foot"><GoalButton story={x} actions={actions} small /><button type="button" className="bz-link" onClick={() => setOpenId(x.id)}>{x.records.length ? "See the records" : "See the figures"}<span className="bz-sr">: {x.title}</span></button></div>
            </article>
          ))}
        </div>
      ) : null}
      {view.good.map((x) => {
        const rows = x.chart?.kind === "compare" ? [...x.chart.rows].reverse() : []
        const most = Math.max(1, ...rows.map((r) => r.value))
        return (
          <div key={x.id} className="bz-win">
            <span className="bz-tile">{logo(x.app, 18)}</span>
            <div className="bz-t"><b>{x.title}</b><span className="bz-num">{x.detail}</span><Basis of={x} /></div>
            {rows.length ? <span className="bz-bars" aria-hidden="true">{rows.map((r) => <i key={r.label} style={{ height: pct(r.value, most) }} />)}</span> : null}
            <button type="button" className="bz-link" onClick={() => setOpenId(x.id)}>See the records<span className="bz-sr">: {x.title}</span></button>
          </div>
        )
      })}
    </section>
  )

  const go = (a: AreaTile) => (a.story ? () => setOpenId(a.story) : a.gap ? toRead : undefined)
  const thumb = (a: AreaTile) => (
    <span className={`bz-thumb${a.connected ? "" : " bz-empty"}`} aria-hidden="true">{a.connected ? <img src={["product", "onboarding"].includes(PICTURES[a.area]) ? art(`market-${PICTURES[a.area]}`) : picture(PICTURES[a.area] ?? "operations")} alt="" loading="lazy" /> : <Icon name="plug" />}</span>
  )
  const tile = (a: AreaTile, name: string, inside: ReactNode) => {
    const act = go(a)
    return act ? <button type="button" className={name} onClick={act}>{inside}</button> : <div className={name}>{inside}</div>
  }
  const areas = view.areas.length ? (
    <section aria-labelledby={`${id}-a`}>
      <div className="bz-sec"><h2 id={`${id}-a`}>Your business by area</h2>{narrow ? null : <span>Each area shows the apps it was read from</span>}</div>
      <ul className="bz-areas" onFocus={(e) => (e.target as HTMLElement).scrollIntoView?.({ block: "nearest", inline: "nearest" })} {...(narrow ? { tabIndex: 0, "aria-label": "Areas, scroll sideways" } : {})}>
        {view.areas.map((a) => <li key={a.area}>{tile(a, "bz-area", <>{thumb(a)}<b>{a.label}</b><small>{a.apps}</small><Pill tone={a.tone}>{a.status}</Pill></>)}</li>)}
      </ul>
    </section>
  ) : null
  const chips = (
    <ul className="bz-chips7" aria-label="Areas">
      {view.areas.map((a) => <li key={a.area}>{tile(a, "bz-chip7", <>{thumb(a)}{a.label}<span className={`bz-dot bz-${a.tone}`} aria-hidden="true" /><span className="bz-sr">: {a.status}</span></>)}</li>)}
    </ul>
  )

  const fix = (g: Gap, short = false) => g.action ? (
    <button type="button" className="bz-b bz-sm" onClick={() => actions.connect(g.to)}>
      {g.action === "connect" ? "Connect" : g.action === "sign_in" ? (short ? "Sign in" : "Sign in again") : short ? "Check" : "Check the connection"}<span className="bz-sr"> {g.title}</span>
    </button>
  ) : null
  const figures = view.figures.length ? (
    <details className="bz-more">
      <summary>Every figure and what it means</summary>
      <dl className="bz-figs">
        {view.figures.map((f) => <div key={f.id}><dt>{f.label}</dt><dd className="bz-num">{f.value}</dd><dd>{[f.meaning, f.change ? `${f.change}.` : "", `${f.from}. ${f.period}.`, f.readAt ? `${f.readAt}.` : ""].filter(Boolean).join(" ")}</dd></div>)}
      </dl>
      {view.limits.length ? <ul className="bz-limits">{view.limits.map((l) => <li key={l}>{l}</li>)}</ul> : null}
    </details>
  ) : null
  const fine = <p className="bz-fine"><span>Figures come from your apps’ own records. Two things happening together doesn’t mean one caused the other.</span>{" "}<span>{view.noAction || "Nothing is changed unless you start it."}</span></p>
  const whole = view.read.filter((r) => !r.partly)
  const read = !view.areas.length ? null : narrow ? (
    <section aria-labelledby={`${id}-r`}>
      <div className="bz-sec"><h2 id={`${id}-r`} ref={readTitle} tabIndex={-1}>What was read</h2><span>{view.time}</span></div>
      <ul className="bz-list">
        {whole.length ? (
          <li><div className="bz-row"><span className="bz-tile">{logo(whole[0].app, 18)}</span><span className="bz-t"><b>{whole.length === 1 ? `${whole[0].label} was read` : `${whole.length} sources read`}</b><span className="bz-num">{whole.map((r) => `${r.label}, ${r.counted}`).join("; ")}</span></span><Icon name="check" className="bz-ok" /></div></li>
        ) : null}
        {view.read.filter((r) => r.partly).map((r) => (
          <li key={`${r.app}${r.label}`}><div className="bz-row"><span className="bz-tile">{logo(r.app, 18)}</span><span className="bz-t"><b>{r.label}</b><span className="bz-num">{r.counted}. {r.reason ?? "Only part of it was read."}</span></span><span className="bz-dot bz-amber" aria-hidden="true" /></div></li>
        ))}
        {view.gaps.map((g) => <li key={g.key}><div className="bz-row"><span className="bz-tile">{g.app ? logo(g.app, 18) : <Icon name="plug" />}</span><span className="bz-t"><b>{g.title}</b><span>{g.text}</span></span>{fix(g, true)}</div></li>)}
      </ul>
      {fine}{figures}
    </section>
  ) : (
    <section className="bz-read" aria-labelledby={`${id}-r`}>
      <div className="bz-sec"><h2 id={`${id}-r`} ref={readTitle} tabIndex={-1}>What was read</h2><span>{view.readAt}</span></div>
      <ul className="bz-chips">
        {view.read.map((r) => (
          <li key={`${r.app}${r.label}`} className={`bz-chip${r.partly ? " bz-partly" : ""}`}><span className="bz-tile">{logo(r.app, 18)}</span><span className="bz-t"><b>{r.label}</b><span className="bz-num">{r.counted}{r.partly ? `. ${r.reason ?? "Only part of it was read."}` : ""}</span></span>{r.partly ? null : <Icon name="check" className="bz-ok" />}</li>
        ))}
      </ul>
      {view.gaps.length ? <ul className="bz-gaps">{view.gaps.map((g) => <li key={g.key} className={`bz-gap${g.action === "connect" || !g.action ? " bz-open" : ""}`}><span className="bz-tile">{g.app ? logo(g.app, 18) : <Icon name="plug" />}</span><span className="bz-t"><b>{g.title}</b><span>{g.text}</span></span>{fix(g)}</li>)}</ul> : null}
      {fine}{figures}
    </section>
  )

  const broken = view.gaps.filter((g) => g.action === "sign_in" || g.action === "check")
  return (
    <div ref={root} className={`bz${narrow ? " bz-narrow" : ""}${desktop ? " bz-desktop" : ""}${className ? ` ${className}` : ""}`}>
      <div className="bz-stack">
        <div role="status" aria-live="polite" className={problem || view.notice ? undefined : "bz-sr"}>
          {problem ? <p className="bz-say bz-bad">{problem}</p> : view.notice ? <p className="bz-say">{view.busy ? <i className="bz-spin" aria-hidden="true" /> : null}{view.notice}</p> : view.mood === "reading" ? view.lead : null}
        </div>
        {desktop && told ? <>{head}{chips}<div className="bz-two">{start}{more}</div>{broken.length ? <div className="bz-notice">{logo(broken[0].app ?? "", 18)}<p><b>{broken.length === 1 ? `${broken[0].title} couldn’t be read.` : `${broken.length} apps couldn’t be read.`}</b> {broken[0].text}</p>{fix(broken[0])}</div> : null}</> : <>{hero}{start}{more}</>}
        {areas}
        {read}
      </div>
      {opened ? <StorySheet key={opened.id} story={opened} actions={actions} logo={logo} onClose={() => setOpenId(null)} /> : null}
    </div>
  )
}
