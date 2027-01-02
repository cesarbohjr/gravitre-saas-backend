import type { Api } from "./api"

/** Reads one answer aloud. The returned function stops it. An answer that can't be played stays on the screen. */
export function readAloud(api: Pick<Api, "speak">, text: string, onEnd?: () => void): () => void {
  let player: HTMLAudioElement | null = null
  let url = ""
  let stopped = false
  const stop = () => {
    if (!stopped) onEnd?.()
    stopped = true
    player?.pause()
    if (url) URL.revokeObjectURL(url)
    url = ""
  }
  if (text.trim()) {
    void api.speak(text).then(async (sound) => {
      if (stopped) return
      url = URL.createObjectURL(sound)
      player = new Audio(url)
      player.onended = stop
      await player.play()
    }).catch(stop)
  }
  return stop
}
