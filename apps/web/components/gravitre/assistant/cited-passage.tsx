"use client"

import { useState } from "react"
import Link from "next/link"
import useSWR from "swr"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { ApiError, fetcher } from "@/lib/fetcher"

type Passage = { text: string; document_title: string | null; source_title: string | null; source_id: string; position: number; passages: number }

/**
 * A cited source's name. A document opens at the exact passage the answer used, if the person may still read it.
 * A web page, an app's record or a library article opens at the text that came with the answer.
 */
export function CitedPassage({ name, passages, texts, url }: { name: string; passages?: string[]; texts?: string[]; url?: string }) {
  const [open, setOpen] = useState(false)
  const [at, setAt] = useState(0)
  const id = passages?.[at]
  const many = passages?.length ? passages : (texts ?? [])
  const { data, error, mutate } = useSWR<Passage>(open && id ? `/api/rag/passages/${encodeURIComponent(id)}` : null, fetcher, {
    revalidateOnFocus: false,
    shouldRetryOnError: false,
  })
  if (!many.length) return <span className="text-foreground">{name}</span>
  const text = id ? data?.text : texts?.[at]
  const gone = error instanceof ApiError && [403, 404].includes(error.status)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className="text-left text-foreground underline underline-offset-2">
        {name}
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        {/* Above the Chat window (z-[85]), which it is opened from. */}
        <DialogContent className="z-[90]" overlayClassName="z-[90]">
          <DialogHeader>
            <DialogTitle>{data?.document_title || name}</DialogTitle>
            <DialogDescription>
              {data ? `Passage ${data.position} of ${data.passages}${data.source_title ? ` in ${data.source_title}` : ""}` : "The passage this answer used"}
            </DialogDescription>
          </DialogHeader>
          {text ? (
            <blockquote className="max-h-[50vh] overflow-y-auto whitespace-pre-wrap border-l-2 border-border pl-3 text-sm text-foreground">{text}</blockquote>
          ) : error ? (
            <div role="alert" className="text-sm text-muted-foreground">
              {gone ? "This passage has changed or been removed since, or you can't open its document." : "The passage couldn't be opened."}{" "}
              {gone ? null : (
                <button type="button" onClick={() => void mutate()} className="text-foreground underline underline-offset-2">
                  Try again
                </button>
              )}
            </div>
          ) : (
            <p role="status" className="text-sm text-muted-foreground">Opening the passage…</p>
          )}
          <div className="flex flex-wrap items-center gap-3 text-sm">
            {many.length > 1
              ? many.map((passage, index) => (
                  <button
                    key={passage}
                    type="button"
                    aria-pressed={index === at}
                    onClick={() => setAt(index)}
                    className={index === at ? "font-medium text-foreground" : "text-muted-foreground underline underline-offset-2"}
                  >
                    Passage used {index + 1}
                  </button>
                ))
              : null}
            {url ? (
              <a href={url} target="_blank" rel="noreferrer" className="text-foreground underline underline-offset-2">
                Open page
              </a>
            ) : null}
            {data ? (
              <Link href={`/sources/${data.source_id}`} className="text-foreground underline underline-offset-2">
                Open source
              </Link>
            ) : null}
          </div>
        </DialogContent>
      </Dialog>
    </>
  )
}
