"use client"

/**
 * The briefing "Analyze my business" writes from the connected apps' own records: what stands out first, then the
 * figures, each finding with its records, and what was and wasn't checked. Nothing here changes an app. A suggested Goal
 * only opens the New goal form, and goes through its usual review.
 */
import { useState } from "react"
import { useRouter } from "next/navigation"
import { IO_TEXT, relativeTime } from "@/components/intelligence/overview/overview-sections"
import { suggestGoal } from "@/lib/goal-suggestion"
import type { BusinessBriefing, BusinessMetric, IntelligenceOverviewSweep } from "@/lib/api"
import "./business-briefing.css"

const UNDER_WAY = new Set(["queued", "running"])
const KINDS = { risk: "Needs attention", opportunity: "Opportunity", strength: "Going well", conflict: "Doesn't add up" } as const
const SHOWN = 3

export const briefingUnderWay = (sweep?: IntelligenceOverviewSweep | null) => Boolean(sweep && UNDER_WAY.has(sweep.status))

export function figure(m: Pick<BusinessMetric, "unit" | "currency">, value: number | null): string {
  if (value == null) return "Not known"
  if (m.unit === "share") return `${Math.round(value * 100)}%`
  const shown = value.toLocaleString("en-US", { maximumFractionDigits: m.unit === "hours" ? 1 : 0 })
  return m.unit === "money" && m.currency ? `${shown} ${m.currency}` : shown
}

export function change(m: BusinessMetric): string | null {
  if (m.before == null) return null
  const before = `${figure(m, m.before)} in the 30 days before`
  if (m.change == null || m.change === 0) return before
  return `${m.change > 0 ? "Up" : "Down"} ${Math.abs(Math.round(m.change * 100))}%, from ${before}`
}

function Progress({ sweep }: { sweep: IntelligenceOverviewSweep }) {
  const at = sweep.results?.progress
  return (
    <p role="status" className="bb-note">
      {sweep.status === "queued"
        ? "Waiting to start. This usually takes less than a minute."
        : at
          ? `Reading ${at.reading}, app ${Math.min(at.done + 1, at.total)} of ${at.total}.`
          : "Getting ready to read your apps."}
    </p>
  )
}

export function BusinessBriefingCard({ briefing, sweep }: { briefing: BusinessBriefing | null; sweep: IntelligenceOverviewSweep | null }) {
  const router = useRouter()
  const [all, setAll] = useState(false)
  const [details, setDetails] = useState(false)
  const busy = briefingUnderWay(sweep)
  const failed = sweep?.status === "failed"
  if (!briefing && !busy && !failed) return null
  const byId = new Map(briefing?.metrics.map((m) => [m.id, m]))
  const advice = new Map(briefing?.recommendations.map((r) => [r.finding_id, r]))
  const findings = briefing ? (all ? briefing.findings : briefing.findings.slice(0, SHOWN)) : []
  const gaps = briefing?.coverage.areas.flatMap((a) => a.apps.filter((x) => x.reason).map((x) => `${x.label}: ${x.reason}`)) ?? []
  return (
    <section aria-labelledby="bb-h" className="io-card bb-card io-rise">
      <div className="bb-top">
        <h2 id="bb-h" className="io-h2">
          Your business briefing
        </h2>
        {briefing ? (
          <span data-io-muted style={{ fontSize: 13, ...IO_TEXT.muted }}>
            {`Read ${relativeTime(Date.parse(briefing.generated_at)).replace("Yesterday", "yesterday")}. ${!briefing.complete ? "Not everything could be read." : briefing.coverage.areas.some((area) => area.apps.some((app) => app.app !== "gravitre")) ? "Everything connected was read." : "No connected app was read, only Gravitre's own runs."}`}
          </span>
        ) : null}
      </div>
      {busy && sweep ? <Progress sweep={sweep} /> : null}
      {failed ? (
        <p role="status" className="bb-note">
          {`The last analysis didn't finish${briefing ? ", so this is the one before it" : ""}. Choose “Analyze my business” to try again.`}
        </p>
      ) : null}
      {briefing ? (
        <>
          <ul className="bb-summary" data-io-body style={IO_TEXT.body}>
            {briefing.summary.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          {findings.length > 0 ? (
            <ol className="bb-findings">
              {findings.map((f) => {
                const next = advice.get(f.id)
                const goal = next?.goal
                return (
                  <li key={f.id} className="bb-finding">
                    <span className={`bb-kind ${f.kind}`}>{KINDS[f.kind]}</span>
                    <h3>{f.title}</h3>
                    <p data-io-body style={IO_TEXT.body}>{f.detail}</p>
                    <p data-io-muted style={IO_TEXT.muted}>{f.why}</p>
                    {f.metrics.length > 0 ? (
                      <dl className="bb-figures">
                        {f.metrics.flatMap((id) => {
                          const m = byId.get(id)
                          return m
                            ? [
                                <div key={id}>
                                  <dt title={m.meaning}>{`${m.label}, ${m.source}`}</dt>
                                  <dd>{figure(m, m.value)}</dd>
                                  <dd data-io-muted className="bb-change">{change(m) ?? m.period}</dd>
                                </div>,
                              ]
                            : []
                        })}
                      </dl>
                    ) : null}
                    {f.records.length > 0 ? (
                      <details className="bb-records">
                        <summary>{f.record_count > f.records.length ? `See ${f.records.length} of ${f.record_count} records` : `See the ${f.record_count === 1 ? "record" : `${f.record_count} records`}`}</summary>
                        <ul>
                          {f.records.map((r, i) => (
                            <li key={r.id ?? i}>
                              {r.href ? (
                                <a href={r.href} {...(r.href.startsWith("/") ? {} : { target: "_blank", rel: "noreferrer" })}>
                                  {r.name || r.id}
                                </a>
                              ) : (
                                <span>{r.name || r.id}</span>
                              )}
                              <span data-io-muted style={IO_TEXT.muted}>{[r.value, r.date].filter(Boolean).join(", ")}</span>
                            </li>
                          ))}
                        </ul>
                      </details>
                    ) : null}
                    {next ? (
                      <div className="bb-next">
                        {goal ? (
                          <button
                            type="button"
                            className="io-btn"
                            onClick={() => {
                              suggestGoal({ objective: `${goal.text} within ${goal.days} days`, area: next.area, metric: byId.get(f.metrics[0])?.label })
                              router.push("/goals")
                            }}
                          >
                            Make this a goal
                          </button>
                        ) : null}
                        <span data-io-muted style={{ fontSize: 12.5, ...IO_TEXT.muted }}>{next.why_this_place}</span>
                      </div>
                    ) : null}
                  </li>
                )
              })}
            </ol>
          ) : null}
          <div className="bb-foot">
            {briefing.findings.length > SHOWN ? (
              <button type="button" className="io-link" aria-expanded={all} onClick={() => setAll((v) => !v)}>
                {all ? "Show fewer" : `Show all ${briefing.findings.length}`}
              </button>
            ) : null}
            <button type="button" className="io-link" aria-expanded={details} onClick={() => setDetails((v) => !v)}>
              {details ? "Hide figures and what was checked" : "See all figures and what was checked"}
            </button>
          </div>
          {details ? (
            <div className="bb-details">
              {briefing.metrics.length > 0 ? (
                <div className="bb-scroll" tabIndex={0} role="region" aria-label="All figures">
                  <table>
                    <thead>
                      <tr>
                        <th scope="col">Figure</th>
                        <th scope="col">Value</th>
                        <th scope="col">Period</th>
                        <th scope="col">From</th>
                      </tr>
                    </thead>
                    <tbody>
                      {briefing.metrics.map((m) => (
                        <tr key={m.id}>
                          <th scope="row">
                            {m.label}
                            <small data-io-muted style={IO_TEXT.muted}>{m.meaning}</small>
                          </th>
                          <td>
                            {figure(m, m.value)}
                            {change(m) ? <small data-io-muted style={IO_TEXT.muted}>{change(m)}</small> : null}
                          </td>
                          <td>{m.period}</td>
                          <td>{m.confidence === "partial" ? `${m.source}, partly read` : m.source}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
              <h3>What was checked</h3>
              <ul className="bb-coverage">
                {briefing.coverage.areas.map((a) => (
                  <li key={a.area}>
                    <span>{a.label}</span>
                    <span data-io-muted style={IO_TEXT.muted}>
                      {a.state === "not_connected"
                        ? "Nothing connected"
                        : a.apps.map((x) => `${x.label} (${x.records == null ? "not read" : `${x.records.toLocaleString("en-US")} ${x.records === 1 ? "record" : "records"}`})`).join(", ")}
                    </span>
                  </li>
                ))}
              </ul>
              {[
                ...gaps,
                ...(briefing.coverage.connected_but_not_read.length > 0
                  ? [`Connected, but this briefing can't read them yet: ${briefing.coverage.connected_but_not_read.join(", ")}.`]
                  : []),
                ...briefing.limits,
              ].map((line) => (
                <p key={line} data-io-muted style={IO_TEXT.muted}>{line}</p>
              ))}
            </div>
          ) : null}
          <p data-io-muted style={{ margin: 0, fontSize: 12.5, ...IO_TEXT.muted }}>{briefing.no_action}</p>
        </>
      ) : null}
    </section>
  )
}
