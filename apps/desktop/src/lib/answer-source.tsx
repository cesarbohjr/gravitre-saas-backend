import { useState } from "react"
import type { ContextSourceUsed } from "@web/lib/context-sources"
import { ApiError } from "./api"
import { errorText } from "./receipt"

type Props = {
  source: ContextSourceUsed
  passage: (id: string) => Promise<string>
  openPage: (url: string) => void
}

/** A source of an answer, in the desktop and phone apps. It opens at the text the answer used, like on the website. */
export function AnswerSource({ source, passage, openPage }: Props) {
  const [open, setOpen] = useState(false)
  const [read, setRead] = useState<string[] | null>(source.passages?.length ? null : (source.texts ?? null))
  const [error, setError] = useState<string | null>(null)
  const line = <>{source.name}<span className="src-k"> · {source.kind}{source.freshness ? ` · ${source.freshness}` : ""}</span></>
  if (!source.passages?.length && !source.texts?.length) return <div className="src-row">{line}</div>

  const load = async () => {
    setError(null)
    try {
      setRead(await Promise.all(source.passages!.map((id) => passage(id))))
    } catch (err) {
      setError(err instanceof ApiError && [403, 404].includes(err.status) ? "This passage has changed or been removed since, or you can't open its document." : errorText(err, "The passage couldn't be opened."))
    }
  }
  return (
    <div className="src-row">
      <button type="button" className="src-b" aria-expanded={open} onClick={() => { setOpen(!open); if (!open && !read) void load() }}>{line}</button>
      {open ? (
        <div className="src-t">
          {read?.map((text, i) => <blockquote key={i}>{text}</blockquote>)}
          {error ? <p role="alert">{error}</p> : read ? null : <p role="status">Opening the passage…</p>}
          {source.url?.startsWith("https://") ? <button type="button" className="link" onClick={() => openPage(source.url!)}>Open page</button> : null}
        </div>
      ) : null}
    </div>
  )
}
