/**
 * The business briefing as people see it: one template of five blocks in one order (summary, start here, what else stood
 * out, by area, what was read) for the website, desktop app, phone app and side panel. Plain functions with no imports, so
 * every app uses the same words and the same rules.
 */

export type BusinessMetric = {
  id: string
  area: string
  app?: string
  label: string
  value: number | null
  unit: "money" | "count" | "share" | (string & {})
  /** Empty when the app didn't name one. */
  currency: string | null
  period: string
  before: number | null
  change: number | null
  better: boolean | null
  meaning: string
  source: string
  confidence: "measured" | "partial"
  /** When this app was read. */
  as_of?: string | null
}
export type BriefingRecord = { id?: string; name?: string; value?: string; date?: string; when?: string; href?: string }
/** What a finding's figures look like: part of a whole, or two amounts next to each other. */
export type BriefingChart = { unit: string; currency: string | null } & (
  | { kind: "share"; part: number; whole: number; of: string; part_label: string; rest_label: string }
  | { kind: "compare"; rows: Array<{ label: string; value: number }>; change?: boolean }
)
export type BusinessFinding = {
  id: string
  areas: string[]
  kind: "risk" | "opportunity" | "strength" | "conflict"
  title: string
  /** A few words for it inside a sentence, such as "late deals". */
  short?: string
  detail: string
  why: string
  metrics: string[]
  chart?: BriefingChart | null
  records: BriefingRecord[]
  record_count: number
  /** What the records are and how they're ordered, such as "6 deals" and "Largest first". */
  records_label?: string
  records_order?: string | null
  sources: string[]
  confidence?: "measured" | "partial"
  /** The detail lists customers by name. */
  names?: boolean
  /** Whether the records themselves show it, or comparing them suggests it. */
  basis: "observed" | "inferred"
}
export type BusinessRecommendation = {
  id: string
  area: string
  title: string
  why_this_place: string
  why_it_matters: string
  finding_id: string
  goal: { text: string; metric: string; baseline: number; target: number; unit: string; days: number; needs: string[]; play?: string } | null
  /** How what the goal suggests can be asked for: the Play that does it, or why not now. Absent when this workspace has no such Play. */
  start?: { play?: string; item?: string; about?: string; listing?: string; waiting?: string }
}
export type BriefingAreaState = "checked" | "partly" | "couldnt_check" | "not_connected"
export type BriefingApp = { connector?: string | string[] | null; sign_in?: boolean; app: string; label: string; state: string; records: number | null; reason: string | null; counted?: string | null }
/** What "Analyze my business" found in the apps' own records. Owners and admins only. */
export type BusinessBriefing = {
  /** The saved analysis this is, as the address of anything started from it. */
  sweep_id?: string
  generated_at: string
  complete: boolean
  summary: string[]
  /** What an app removed since took with it, in sentences. */
  removed?: string[]
  coverage: {
    areas: Array<{ area: string; label: string; state: BriefingAreaState; apps: BriefingApp[] }>
    connected_but_not_read: string[]
  }
  metrics: BusinessMetric[]
  findings: BusinessFinding[]
  recommendations: BusinessRecommendation[]
  no_action: string
  limits: string[]
}
export type BriefingSweep = {
  id: string
  status: string
  created_at?: string | null
  results?: { progress?: { reading: string; done: number; total: number; apps?: Array<{ app: string; label: string }> } } | null
}

export type Tone = "red" | "amber" | "green" | "grey"
export type Story = {
  id: string
  app: string
  source: string
  /** Not every record behind it was read. */
  partly: boolean
  tone: Tone
  status: string
  title: string
  /** One line of figures, for the lists. */
  line: string
  why: string
  detail: string
  chart: BriefingChart | null
  figures: Array<{ id: string; label: string; value: string; change: string; meaning: string }>
  records: BriefingRecord[]
  /** The detail holds words from a record, such as a ticket's subject or a customer's name. */
  names: boolean
  /** What the evidence allows. How customers sound is a score Gravitre gave their messages, so it says that. */
  basis: string
  recordsLabel: string
  /** Set when only the first ones are listed. */
  recordsShown: string | null
  order: string
  reason: string | null
  goal: BusinessRecommendation["goal"]
  /** The briefing it is in, so a goal made from it is counted over the same records. */
  briefing: string | null
  /** The page that asks for approval of what this suggests, or why it isn't offered now. */
  start: { path: string; label: string } | { waiting: string } | null
  area: string
}
export type AreaTile = { area: string; label: string; apps: string; tone: Tone; status: string; connected: boolean; /** What it opens: the first thing found there, or what wasn't read. */ story: string | null; gap: boolean }
/** Where a button about an app leads: that connection, one to add, or the list of them. */
export type Connection = { connector?: string | null; app?: string | null }
export type Gap = { key: string; app: string | null; title: string; text: string; action: "sign_in" | "check" | "connect" | null; to: Connection }
export type ReadApp = { app: string; label: string; counted: string; partly: boolean; reason: string | null }
export type Mood = "ready" | "quiet" | "reading" | "failed" | "first" | "start"
export type BriefingView = {
  mood: Mood
  eyebrow: string
  time: string
  /** "Today at 8:02 AM" */
  readAt: string
  title: string
  lead: string
  /** Under the lead: when it was read, and what's missing from it. */
  meta: string
  /** The same without the time, where the time is already shown. */
  gap: string
  incomplete: boolean
  /** A newer look that is under way or didn't finish, while an earlier briefing is shown. */
  notice: string | null
  busy: boolean
  progress: Array<{ app: string; label: string; state: "done" | "now" | "waiting" }>
  start: Story | null
  others: Story[]
  good: Story[]
  areas: AreaTile[]
  read: ReadApp[]
  gaps: Gap[]
  figures: Array<{ id: string; label: string; meaning: string; value: string; change: string | null; period: string; from: string; readAt: string }>
  limits: string[]
  noAction: string
}

const KINDS: Record<BusinessFinding["kind"], { tone: Tone; status: string }> = {
  risk: { tone: "red", status: "Needs attention" },
  conflict: { tone: "amber", status: "Doesn’t add up" },
  opportunity: { tone: "green", status: "Opportunity" },
  strength: { tone: "green", status: "Going well" },
}
const SIGNS: Record<string, string> = { USD: "$", EUR: "€", GBP: "£" }

export const underWay = (sweep?: { status: string } | null): boolean => sweep?.status === "queued" || sweep?.status === "running"

/** The briefing that was asked for, or a newer one that took its place. An earlier one being finished doesn't count. */
export const answers = (asked: BriefingSweep, latest?: BriefingSweep | null): boolean =>
  Boolean(latest && (latest.id === asked.id || Date.parse(latest.created_at ?? "") > Date.parse(asked.created_at ?? "")))

/** Whether to keep asking how the briefing is going. */
export const stillWaiting = (asked: BriefingSweep | null, latest?: BriefingSweep | null): boolean =>
  underWay(latest) || Boolean(asked && !answers(asked, latest))

/** An app's own id without the number a second account of it gets. */
export const appOf = (id: string): string => id.split(":")[0].split("-")[0]

export function amount(value: number | null, unit: string, currency: string | null): string {
  if (value == null) return "Not known"
  if (unit === "share") return `${Math.round(value * 100)}%`
  const cents = unit === "money" && Math.abs(value) > 0 && Math.abs(value) < 1 // Forty cents isn't nothing.
  const shown = Math.abs(value).toLocaleString("en-US", cents ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : { maximumFractionDigits: unit === "hours" || unit === "score" ? 1 : 0 })
  const sign = value < 0 ? "−" : ""
  if (unit !== "money" || !currency) return sign + shown
  return SIGNS[currency] ? `${sign}${SIGNS[currency]}${shown}` : `${sign}${shown} ${currency}`
}

export function change(m: Pick<BusinessMetric, "unit" | "currency" | "before" | "change">): string | null {
  if (m.before == null) return null
  const before = `${amount(m.before, m.unit, m.currency)} in the 30 days before`
  if (m.change == null || m.change === 0) return before
  return `${m.change > 0 ? "Up" : "Down"} ${Math.abs(Math.round(m.change * 100))}%, from ${before}`
}

const listed = (names: string[]): string => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`)

/** "Dec 4", or with the year when it isn't this one. A date has no time zone, so it's never shifted by one. */
export function day(date: string, now: Date): string {
  const [y, m, d] = date.slice(0, 10).split("-").map(Number)
  if (!y || !m || !d) return date
  const at = new Date(y, m - 1, d)
  const near = Math.abs(now.getTime() - at.getTime()) < 180 * 86_400_000
  return at.toLocaleDateString("en-US", { month: "short", day: "numeric", ...(near ? {} : { year: "numeric" }) })
}

function clock(at: Date, now: Date): { time: string; eyebrow: string; read: string } {
  const time = at.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })
  const today = at.toDateString() === now.toDateString()
  return {
    time: today ? time : `${at.toLocaleDateString("en-US", { month: "short", day: "numeric" })}, ${time}`,
    eyebrow: at.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" }),
    read: today ? `Read today at ${time}` : `Read ${at.toLocaleDateString("en-US", { month: "long", day: "numeric" })} at ${time}`,
  }
}

function line(f: BusinessFinding): string {
  const c = f.chart
  if (!c) return f.detail
  const show = (v: number) => amount(v, c.unit, c.currency)
  if (c.kind === "share") return `${show(c.part)} of ${show(c.whole)} ${c.of}`
  const [a, b] = c.rows
  return c.change ? `${show(a.value)}, ${a.value >= b.value ? "up" : "down"} from ${show(b.value)}` : `${a.label} ${show(a.value)}, ${b.label} ${show(b.value)}`
}

function startOf(start: BusinessRecommendation["start"], sweep: string | undefined): Story["start"] {
  if (start?.waiting) return { waiting: start.waiting }
  if (start?.play && sweep) {
    const path = `/plays/${encodeURIComponent(start.play)}?briefing=${encodeURIComponent(sweep)}`
    if (!start.item) return { path, label: "Ask to move budget" }
    const label = start.play === "deliveries_plan_earlier" ? `Ask to plan ${start.about ? `order ${start.about}` : "this order"} for its promised date` : `Ask for a follow-up with ${start.about || "this customer"}`
    return { path: `${path}&item=${encodeURIComponent(start.item)}`, label }
  }
  return start?.listing ? { path: `/marketplace/assets/${encodeURIComponent(start.listing)}`, label: start.listing.endsWith("renewals_follow_up") ? "Set up renewal follow-ups" : start.listing.endsWith("deliveries_plan_earlier") ? "Set up earlier deliveries" : "Set up budget moves" } : null
}

function story(f: BusinessFinding, briefing: BusinessBriefing, now: Date): Story {
  const advice = briefing.recommendations.find((r) => r.finding_id === f.id)
  const metrics = f.metrics.flatMap((id) => briefing.metrics.find((m) => m.id === id) ?? [])
  return {
    id: f.id,
    app: appOf(f.id),
    source: listed(f.sources),
    partly: f.confidence === "partial",
    ...KINDS[f.kind],
    title: f.title,
    line: f.confidence !== "partial" ? line(f) : f.chart ? `${line(f)}, partly read` : `Partly read. ${line(f)}`,
    why: f.why,
    detail: f.detail,
    chart: f.chart ?? null,
    figures: metrics.map((m) => ({ id: m.id, label: `${m.label}, ${m.source}`, value: amount(m.value, m.unit, m.currency), change: change(m) ?? m.period, meaning: m.meaning })),
    records: f.records.map((r) => ({ ...r, date: r.date ? [r.when, day(r.date, now)].filter(Boolean).join(" ") : undefined })),
    basis: f.basis === "inferred" ? "Inferred by comparing your records" : f.basis !== "observed" ? "" : metrics.some((m) => m.unit === "score") ? "Observed in your customers’ messages, scored by Gravitre" : "Observed in your records",
    names: Boolean(f.names) || f.detail.includes("“"),
    recordsLabel: f.records_label ?? `${f.record_count} ${f.record_count === 1 ? "record" : "records"}`,
    recordsShown: f.record_count > f.records.length ? `The first ${f.records.length} of ${f.record_count.toLocaleString("en-US")} are listed.` : null,
    order: f.records_order ?? "The records",
    reason: advice?.why_this_place ?? null,
    goal: advice?.goal ?? null,
    briefing: briefing.sweep_id ?? null,
    start: startOf(advice?.start, briefing.sweep_id),
    area: advice?.area ?? f.areas[0] ?? "",
  }
}

const EMPTY = { time: "", readAt: "", meta: "", gap: "", incomplete: false, notice: null, busy: false, progress: [], start: null, others: [], good: [], areas: [], read: [], gaps: [], figures: [], limits: [], noAction: "" }

function progressOf(sweep: BriefingSweep): BriefingView["progress"] {
  const at = sweep.results?.progress
  return (at?.apps ?? []).map((a, i) => ({ ...a, app: appOf(a.app), state: i < (at?.done ?? 0) ? "done" : i === at?.done ? "now" : "waiting" }))
}

/**
 * What to show. `connected` is how many usable apps the workspace has, or null when that isn't known.
 * Nothing that wasn't read is shown as a zero, and nothing is called quiet unless something was read.
 */
export function briefingView(briefing: BusinessBriefing | null, sweep: BriefingSweep | null, connected: number | null, now: Date = new Date()): BriefingView {
  const busy = underWay(sweep)
  const at = sweep?.results?.progress
  const reading = sweep?.status === "queued" || !at ? "Waiting to start. This usually takes less than a minute." : `Reading ${at.reading}, app ${Math.min(at.done + 1, at.total)} of ${at.total}.`
  if (!briefing) {
    if (busy && sweep) return { ...EMPTY, mood: "reading", eyebrow: "", title: "Reading your apps", lead: `${reading} The briefing appears here when every app has answered.`, busy, progress: progressOf(sweep) }
    if (sweep?.status === "failed") return { ...EMPTY, mood: "failed", eyebrow: "", title: "Your apps couldn’t be read", lead: "There’s no briefing yet. This doesn’t mean your numbers are zero." }
    if (connected === 0) return { ...EMPTY, mood: "first", eyebrow: "", title: "Connect an app to get your first briefing", lead: "Start with the app that holds your deals. Gravitre reads it and changes nothing." }
    return {
      ...EMPTY, mood: "start", eyebrow: "", title: "Get your first briefing",
      lead: `Gravitre reads deals, invoices, tickets, incidents, ads and open roles from ${connected ? `your ${connected === 1 ? "connected app" : `${connected} connected apps`}` : "your connected apps"}, and says what stands out. Nothing in them is changed.`,
    }
  }
  const all = briefing.coverage.areas.flatMap((a) => a.apps.map((x) => ({ ...x, area: a.label, out: a.state === "couldnt_check" })))
  const read = all.filter((x) => x.records != null)
  const failed = all.filter((x) => x.records == null)
  const stories = briefing.findings.map((f) => story(f, briefing, now))
  const good = stories.filter((_, i) => briefing.findings[i].kind === "strength")
  const rest = stories.filter((_, i) => briefing.findings[i].kind !== "strength")
  const risks = briefing.findings.filter((f) => f.kind === "risk").length
  const { time, eyebrow, read: readAt } = clock(new Date(briefing.generated_at), now)
  const partly = read.filter((x) => x.state === "partly")
  const unread = briefing.coverage.connected_but_not_read
  const gap = [
    failed.length ? `${listed([...new Set(failed.map((x) => x.label))])} couldn’t be read, so this is incomplete.` : "",
    partly.length ? `Only part of ${listed([...new Set(partly.map((x) => x.label))])} was read.` : "",
    unread.length ? `${listed(unread)} can’t be read yet, so ${unread.length === 1 ? "it isn’t" : "they aren’t"} included.` : "",
    ...(briefing.removed ?? []),
  ].filter(Boolean).join(" ") || (briefing.complete ? "" : "Not everything could be read, so this is incomplete.")
  const first = briefing.findings.filter((f) => f.kind !== "strength").slice(0, 2).flatMap((f) => f.short ?? [])
  const lead = [first.length ? `Start with ${listed(first)}.` : "", good[0] ? `${good[0].title}.` : ""].filter(Boolean).join(" ")
  // Gravitre's own runs are always read. Alone, they say nothing about a connected app.
  const apps = new Set(read.filter((x) => x.app !== "gravitre").map((x) => x.app)).size
  // With nothing found and no connected app read, an app that failed is the news, not a quiet day.
  const nothing = read.length === 0 || (apps === 0 && failed.length > 0 && rest.length === 0)
  const mood: Mood = nothing ? "failed" : rest.length === 0 ? "quiet" : "ready"
  const looked = read.filter((x) => x.records)
  const empty = [...new Set(read.filter((x) => !x.records).map((x) => x.label))]
  const connectable = briefing.coverage.areas.filter((a) => a.state === "not_connected")
  return {
    mood,
    eyebrow,
    time,
    readAt: readAt.replace(/^Read t/, "T").replace(/^Read /, ""),
    title: nothing ? "Your apps couldn’t be read"
      : rest.length === 0 ? (gap || !apps ? "Nothing stood out in what was read" : looked.some((x) => x.app !== "gravitre") ? "Nothing needs you right now" : "There were no recent records to look at")
      : risks ? `${risks} ${risks === 1 ? "thing needs" : "things need"} your attention`
      : `${rest.length} ${rest.length === 1 ? "thing is" : "things are"} worth a look`,
    lead: nothing ? "This doesn’t mean your numbers are zero."
      : rest.length === 0 ? [looked.length ? `Nothing stood out in ${listed(looked.map((x) => x.counted ?? x.label))}. That covers only what was read.` : "", empty.length ? `There were no recent records to look at in ${listed(empty)}.` : "", good[0] ? `${good[0].title}.` : ""].filter(Boolean).join(" ")
      : lead || stories[0].detail,
    meta: [`${readAt}${apps ? ` from ${apps} ${apps === 1 ? "app" : "apps"}` : read.length === 0 ? "" : ". No connected app was read, only Gravitre’s own runs"}.`, gap].filter(Boolean).join(" "),
    gap: gap || (apps ? "Everything connected was read." : ""),
    incomplete: !briefing.complete || Boolean(gap),
    notice: busy ? `Reading again. ${reading}` : sweep?.status === "failed" ? "The last look didn’t finish, so this is the one before it. You can read again." : null,
    busy,
    progress: [],
    start: rest[0] ?? null,
    others: rest.slice(1),
    good,
    areas: briefing.coverage.areas.map((a) => {
      const mine = briefing.findings.filter((f) => f.areas.includes(a.area))
      const names = [...new Set(a.apps.map((x) => x.label))]
      const say = (tone: Tone, status: string): AreaTile => ({ area: a.area, label: a.label, apps: names.length ? names.join(", ") : "Nothing connected", tone, status, connected: a.state !== "not_connected" && a.state !== "couldnt_check", story: mine[0]?.id ?? null, gap: a.state === "not_connected" || a.state === "couldnt_check" })
      if (a.state === "not_connected") return say("grey", "Not connected")
      if (a.state === "couldnt_check") return say("amber", "Couldn’t check")
      if (mine.some((f) => f.kind === "risk")) return say("red", "Needs attention")
      if (mine.some((f) => f.kind === "conflict")) return say("amber", "Doesn’t add up")
      if (a.state === "partly") return say("amber", "Partly read")
      if (mine.some((f) => f.kind === "opportunity")) return say("green", "Opportunity")
      if (!mine.length && a.apps.every((x) => !x.records)) return say("grey", "No recent records")
      return mine.length ? say("green", "Going well") : say("grey", "Nothing stood out")
    }),
    read: read.map((x) => ({ app: appOf(x.app), label: x.label, counted: x.counted ?? `${x.records!.toLocaleString("en-US")} ${x.records === 1 ? "record" : "records"}`, partly: x.state === "partly", reason: x.reason })),
    gaps: [
      ...failed.map((x): Gap => ({ key: `${x.app}:${x.area}`, app: appOf(x.app), title: x.label, text: `${x.reason ?? "It couldn’t be read."} ${x.area} isn’t ${x.out ? "" : "complete "}in this briefing.`, action: x.sign_in ? "sign_in" : "check", to: { connector: typeof x.connector === "string" ? x.connector : null } })),
      ...connectable.map((a): Gap => ({ key: a.area, app: null, title: a.label, text: "No app connected yet", action: "connect", to: {} })),
      ...briefing.coverage.connected_but_not_read.map((name): Gap => ({ key: name, app: name, title: name, text: "Connected, but this briefing can’t read it yet", action: null, to: {} })),
    ],
    figures: briefing.metrics.map((m) => ({
      id: m.id, label: m.label, meaning: m.meaning, value: amount(m.value, m.unit, m.currency), change: change(m), period: m.period,
      from: m.confidence === "partial" ? `${m.source}, partly read` : m.source, readAt: m.as_of ? clock(new Date(m.as_of), now).read : "",
    })),
    limits: briefing.limits,
    noAction: briefing.no_action,
  }
}

/** Pages of the website, for the apps that open them there. */
export const BRIEFING_PAGE = "/intelligence/briefing"
export const connectPath = (to: Connection): string => (to.connector ? `/connectors/${encodeURIComponent(to.connector)}` : to.app ? `/connectors?connect=${encodeURIComponent(to.app)}` : "/connectors")
/** The website fills in the Goal from the briefing it reads itself, so no number goes into the address. */
export const goalPath = (story: Pick<Story, "id">): string => `${BRIEFING_PAGE}?goal=${encodeURIComponent(story.id)}`

/** Why the apps couldn't be read again, for every app. */
export function readProblem(status: number | null, message = ""): string {
  if (status === 403) return "Only owners and admins can read the apps again."
  if (status === 409) return "No connected app can be read right now. Connect one, or sign in to one again."
  if (status === 429 || (status === 402 && /quota/i.test(message))) return "This month’s business briefings are used up."
  if (status === 402) return "This workspace’s plan needs attention before the apps can be read again."
  if (status === 503) return "Business briefings aren’t switched on for this workspace yet."
  return "Couldn’t start reading just now. Try again in a moment."
}

/** What Chat is sent for "Talk it through": the briefing's own words, so the answer starts from what is on the screen.
 *  A ticket's subject or another name from a record is left out: someone outside wrote it, and this is sent as the person's own message. */
export function briefingQuestion(view: BriefingView, ask?: string): string {
  const points = [view.start, ...view.others, ...view.good].flatMap((s) => (s ? `- ${s.title} (${s.source}${s.partly ? ", partly read" : ""}). ${!s.names ? s.detail : s.chart ? `${s.line}.` : ""}`.trim() : [])).slice(0, 5)
  const start = [
    ask?.trim() || "Talk me through my business briefing. What should I do first, and why?",
    `\n\nWhat the briefing says (${view.meta})\n`,
  ].join("")
  let said = start
  for (const p of points.length ? points : [`- ${view.lead}`]) if (said.length + p.length < 1500) said += `${said === start ? "" : "\n"}${p}` // Whole points only: half a number is a wrong one.
  return said
}
