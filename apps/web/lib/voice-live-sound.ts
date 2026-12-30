import { useSyncExternalStore } from "react"

/**
 * A value that changes many times a second while someone talks. It is kept outside React state on purpose, so that only
 * the small meter showing it is redrawn. As state of the page it redrew the whole conversation with every frame, and took
 * longer with every message, which made Voice slower to stop when talked over (scripts/ci/m2/overtalk.py measures that).
 */
export type VoiceLive<T> = {
  now: () => T
  set: (next: T) => void
  follow: (changed: () => void) => () => void
}

export function createVoiceLive<T>(first: T): VoiceLive<T> {
  let value = first
  const followers = new Set<() => void>()
  return {
    now: () => value,
    set: (next) => {
      if (next === value) return
      value = next
      followers.forEach((changed) => changed())
    },
    follow: (changed) => {
      followers.add(changed)
      return () => void followers.delete(changed)
    },
  }
}

const nothing = createVoiceLive<null>(null)
const nothingNow = () => null

/** What it is now, or null while there is nothing to follow. */
export function useVoiceLive<T>(live: VoiceLive<T> | null | undefined): T | null {
  const { follow, now }: VoiceLive<T | null> | VoiceLive<T> | VoiceLive<null> = live ?? nothing
  return useSyncExternalStore<T | null>(follow, now, nothingNow)
}

/** How loud the microphone is: seven bands for the wave, and the peak for the orb. Null when it isn't listening. */
export type VoiceSound = { levels: number[]; amplitude: number } | null
export type VoiceLiveSound = VoiceLive<VoiceSound>
