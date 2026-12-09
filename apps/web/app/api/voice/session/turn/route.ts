import { NextRequest, NextResponse } from "next/server"
import { forwardAuthHeaders, voiceFastApiBase } from "@/lib/voice-api-proxy"

const unavailable = (detail: string) =>
  NextResponse.json({ error: "Voice service unavailable", detail }, { status: 502 })

/**
 * NDJSON proxy for full-duplex voice session turns (same CognitiveTurnKernel path).
 *
 * DEC-016: a 200 whose stream closes before its first byte is not an answer. The proxy waits for
 * the first non-empty chunk, then passes that chunk on first, followed by the rest, unchanged. If
 * the stream ends or fails first, it answers 502 "Voice service unavailable". It never retries: the
 * turn may already have been acted on upstream. Refusals keep their status. Cancelling the
 * caller's request cancels the upstream one.
 */
export async function POST(request: NextRequest) {
  const base = voiceFastApiBase()
  const headers = forwardAuthHeaders(request, { accept: "application/x-ndjson" })
  headers.set("content-type", "application/json")
  const body = await request.text()
  let upstream: Response
  try {
    upstream = await fetch(`${base}/api/voice/session/turn`, {
      method: "POST", headers, body, cache: "no-store", signal: request.signal,
    })
  } catch {
    return unavailable("no answer from the Voice service")
  }
  if (!upstream.ok) {
    const detail = await upstream.text().catch(() => "")
    return NextResponse.json({ error: "Voice session turn failed", detail: detail.slice(0, 800) }, { status: upstream.status })
  }
  if (!upstream.body) return unavailable("the Voice service answered without a stream")

  const reader = upstream.body.getReader()
  let first: Uint8Array | undefined
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      if (value && value.byteLength > 0) { first = value; break }
    }
  } catch {
    return unavailable("the Voice stream failed before its first frame")
  }
  if (!first) return unavailable("the Voice service closed the stream without a frame")

  const head = first
  const stream = new ReadableStream<Uint8Array>({
    start(controller) { controller.enqueue(head) },
    async pull(controller) {
      try {
        const { done, value } = await reader.read()
        if (done) controller.close()
        else if (value) controller.enqueue(value)
      } catch (err) {
        controller.error(err)
      }
    },
    cancel(reason) { return reader.cancel(reason) },
  })
  return new NextResponse(stream, { status: 200, headers: {
    "content-type": upstream.headers.get("content-type") || "application/x-ndjson",
    "cache-control": "no-store", "x-voice-session": "1", "x-originating-modality": "voice",
    "x-write-confirm-policy": upstream.headers.get("x-write-confirm-policy") || "nl_yes_same_path_as_text",
  }})
}
