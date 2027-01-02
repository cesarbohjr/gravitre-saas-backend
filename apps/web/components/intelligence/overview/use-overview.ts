import { useRef } from "react"
import useSWR from "swr"
import { stillWaiting } from "@/components/briefing/briefing-model"
import { unloaded } from "@/components/briefing/use-briefing"
import { intelligenceApi, type IntelligenceOverviewSweep } from "@/lib/api"
import { ApiError } from "@/lib/fetcher"

/**
 * The Overview contract. While a briefing is being written, or the one just asked for hasn't shown up yet, the page
 * follows it app by app. One refresh that fails doesn't end that: it is tried again until the briefing is done.
 */
export function useOverview(key: [string, string | null | undefined] | null, asked: IntelligenceOverviewSweep | null, every = 4_000) {
  const waiting = useRef(false)
  return useSWR(key, () => intelligenceApi.overview(), {
    revalidateOnFocus: false,
    refreshInterval: (latest) => {
      // An answer that came without the briefing it says is finished isn't the end of it either.
      waiting.current = (waiting.current && Boolean(latest && unloaded(latest))) || stillWaiting(asked, latest?.latest_sweep)
      return waiting.current ? every : 0
    },
    onErrorRetry: (error, _key, _config, revalidate, attempt) => {
      // A sign-in being renewed can be turned away for a moment; the other two are answers.
      const refused = error instanceof ApiError && ([402, 403].includes(error.status) || (error.status === 401 && attempt.retryCount > 3))
      if (waiting.current && !refused) setTimeout(() => void revalidate(attempt), every)
    },
  })
}
