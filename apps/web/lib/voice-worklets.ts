/**
 * Loads the voice AudioWorklet modules served from public/voice-worklets.
 *
 * Plain files under public/ (not bundled) because the AudioWorkletGlobalScope
 * fetches them by URL; voice-dsp.js is shared with the main-thread fallbacks
 * through a normal import. Bump VOICE_WORKLET_VERSION when those files change
 * so a cached copy is never paired with newer page code. Version the DSP
 * import inside the processor too when its worklet-facing contract changes.
 */

export const VOICE_WORKLET_VERSION = "11"
export const VOICE_PCM_PLAYER_PROCESSOR = "gravitre-pcm-player"
export const VOICE_MIC_CAPTURE_PROCESSOR = "gravitre-mic-capture"

export const PCM_WORKLET_MODULE = "pcm-player-processor.js"
export const MIC_WORKLET_MODULE = "mic-capture-processor.js"
type VoiceWorkletModule = typeof PCM_WORKLET_MODULE | typeof MIC_WORKLET_MODULE
const loaded = new WeakMap<BaseAudioContext, Map<VoiceWorkletModule, Promise<boolean>>>()

export function voiceWorkletUrl(file: string): string {
  return `/voice-worklets/${file}?v=${VOICE_WORKLET_VERSION}`
}

/**
 * Register the requested processor independently: an unavailable microphone
 * processor must not downgrade playback, and the converse is also true.
 */
export function loadVoiceWorklet(ctx: BaseAudioContext, module: VoiceWorkletModule): Promise<boolean> {
  let perContext = loaded.get(ctx)
  if (!perContext) {
    perContext = new Map()
    loaded.set(ctx, perContext)
  }
  const cached = perContext.get(module)
  if (cached) return cached
  const worklet = (ctx as BaseAudioContext & { audioWorklet?: AudioWorklet }).audioWorklet
  const pending =
    !worklet || typeof AudioWorkletNode === "undefined"
      ? Promise.resolve(false)
      : Promise.resolve().then(() => worklet.addModule(voiceWorkletUrl(module)))
          .then(() => true)
          .catch((err) => {
            if (typeof console !== "undefined") {
              console.warn("[gravitre-voice] AudioWorklet unavailable, using fallback", err)
            }
            return false
          })
  perContext.set(module, pending)
  return pending
}

