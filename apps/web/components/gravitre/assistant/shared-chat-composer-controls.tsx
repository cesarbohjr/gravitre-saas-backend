"use client"

/**
 * SHARED_CHAT_COMPOSER_CONTROLS — sole chat composer chrome for `/ai` and agent chat.
 *
 * Layout (text view):
 *   [ waveform | textarea | Browse | ↑/■ ]   ← everything inside the input pill
 *
 * Voice can run in two presentations:
 * - text view (composer + waveform)
 * - orb view (immersive voice-to-voice)
 * Both presentations are driven by the same live session state.
 *
 * Submit: green ArrowUp when ready; yellow Square (stop) while streaming,
 * listening, or TTS speaking — one button, no separate Stop row.
 */

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react"
import { createPortal } from "react-dom"
import { ArrowUp, Lock, Square } from "lucide-react"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useSpeechRecognition } from "@/hooks/use-speech-recognition"
import type { SpeechRecognitionStatus } from "@/lib/speech-recognition"
import type { VoicePresenceState } from "@/components/gravitre/assistant/voice-session-presence"
import {
  GravitreWave,
  VoiceOrbTakeover,
  type VoiceSpeaker,
} from "@/components/gravitre/assistant/voice-presentation"
import type { ChatModality } from "@/components/gravitre/assistant/voice-mode-toggle"
import { primeVoicePlaybackUnlock, unlockVoicePlayback } from "@/lib/voice-playback-unlock"
import "@/components/gravitre/ai-chat.css"

export type SharedChatComposerControlsProps = {
  input: string
  onInputChange: (value: string) => void
  /** Fires when the user arms voice (first mic open) or explicitly returns to text-only. */
  modality?: ChatModality
  onModalityChange?: (next: ChatModality) => void
  voiceEntitled: boolean
  unavailableReason?: string
  disabled?: boolean
  isStreaming?: boolean
  ttsSpeaking?: boolean
  onStop?: () => void
  onSubmit?: () => void
  canSubmit?: boolean
  showSubmit?: boolean
  onMicStatusChange?: (status: SpeechRecognitionStatus) => void
  voicePresence?: VoicePresenceState
  voiceBilling?: boolean
  voicePresenceDetail?: string
  onClearVoiceError?: () => void
  onVoiceInputError?: (message: string) => void
  /** Display name for the speaking agent (orb + in-input pill). */
  agentLabel?: string
  /**
   * `contained` renders the voice orb inside the nearest positioned ancestor
   * instead of over the viewport. Required for the float window, docked shell and
   * mobile sheet — a 520x560 window must not launch a full-screen takeover.
   */
  voiceOrbVariant?: "fullscreen" | "contained"
  /**
   * Where a `contained` orb is rendered. Required for that variant, because the
   * orb must fill the surface's body — portaling avoids it filling only the
   * composer strip, which is the nearest positioned ancestor of this component.
   * The element must be positioned (`relative`).
   */
  voiceOrbContainer?: HTMLElement | null
  /** Live activity label from the chat status matrix (voice thinking). */
  activityLabel?: string | null
  className?: string
  /** Right-side extras inside the pill, before submit (e.g. Browse files icon). */
  trailingExtras?: ReactNode
  /** @deprecated Prefer trailingExtras — leading slot removed with Text|Voice toggle. */
  leadingExtras?: ReactNode
  placeholder?: string
  inputRef?: RefObject<HTMLTextAreaElement | null>
  onKeyDown?: (event: KeyboardEvent<HTMLTextAreaElement>) => void
  textareaRows?: number
  textareaClassName?: string
  /** When false, omit the outer bordered shell (parent already wraps). Default true. */
  bordered?: boolean
  /**
   * Full-duplex One Brain voice session. When provided, waveform mic control
   * drives live STT → session/turn instead of batch MediaRecorder STT.
   */
  duplex?: {
    active: boolean
    presence: VoicePresenceState
    levels?: number[] | null
    amplitude?: number | null
    toggle: () => void
    bargeIn: () => void
    supported?: boolean
    /** The server's explanation for a failed session, when it sent one. */
    lastServerError?: string | null
    /** Browser autoplay gate tripped — reply audio held, not dropped. */
    playbackBlocked?: boolean
    /** Fresh user gesture — retries the held-back reply and unlocks future turns. */
    resumeBlockedPlayback?: () => void
    /** Mic muted with the session still connected. Distinct from `!active`. */
    micMuted?: boolean
    /** Mute/unmute the mic without ending the call. */
    toggleMicMute?: () => void
  } | null
}

export function SharedChatComposerControls({
  input,
  onInputChange,
  modality = "text",
  onModalityChange,
  voiceEntitled,
  unavailableReason = "Voice is turned off for this organization, or your seat cannot use voice here. An admin can enable voice under Meson Addons / Billing.",
  disabled = false,
  isStreaming = false,
  ttsSpeaking = false,
  onStop,
  onSubmit,
  canSubmit = false,
  showSubmit = true,
  onMicStatusChange,
  voicePresence = "idle",
  voiceBilling = false,
  voicePresenceDetail,
  onClearVoiceError,
  onVoiceInputError,
  agentLabel = "Gravitre",
  className,
  trailingExtras,
  leadingExtras,
  placeholder = "Ask, delegate, or search…",
  inputRef,
  onKeyDown,
  textareaRows = 1,
  textareaClassName,
  bordered = true,
  duplex = null,
  voiceOrbVariant = "fullscreen",
  voiceOrbContainer = null,
  activityLabel,
}: SharedChatComposerControlsProps) {
  const actions = trailingExtras ?? leadingExtras
  const useDuplex = Boolean(duplex)

  // The box grows as you type (onInput below). When the message is sent and the
  // input clears, shrink it back so it doesn't stay two lines tall.
  const textareaRef = useRef<HTMLTextAreaElement | null>(null)
  const setTextareaRef = useCallback(
    (el: HTMLTextAreaElement | null) => {
      textareaRef.current = el
      if (inputRef) (inputRef as { current: HTMLTextAreaElement | null }).current = el
    },
    [inputRef],
  )
  useEffect(() => {
    if (!input && textareaRef.current) textareaRef.current.style.height = ""
  }, [input])

  const { isListening, isSupported, toggleListening, status } = useSpeechRecognition({
    value: input,
    disabled: disabled || !voiceEntitled || useDuplex,
    onTranscript: (text) => onInputChange(text),
    onError: onVoiceInputError,
  })

  useEffect(() => {
    if (useDuplex && duplex) {
      const mapped: SpeechRecognitionStatus =
        duplex.presence === "listening" ||
        duplex.presence === "understanding" ||
        duplex.presence === "interrupted"
          ? "listening"
          : duplex.presence === "error" || duplex.presence === "disconnected"
            ? "audio-capture"
            : "idle"
      onMicStatusChange?.(mapped)
      return
    }
    onMicStatusChange?.(status)
  }, [status, onMicStatusChange, useDuplex, duplex])

  const duplexListening =
    useDuplex &&
    duplex &&
    (duplex.active ||
      duplex.presence === "listening" ||
      duplex.presence === "understanding" ||
      duplex.presence === "thinking" ||
      duplex.presence === "speaking" ||
      duplex.presence === "interrupted")
  const effectiveListening = useDuplex ? Boolean(duplexListening) : isListening
  const effectivePresence = useDuplex && duplex ? duplex.presence : voicePresence
  const duplexSupported = duplex?.supported !== false
  const canUseVoiceInput = useDuplex ? duplexSupported : isSupported
  // Collapsed = still in voice mode, still connected, orb hidden. Distinct from
  // leaving voice mode: the fullscreen orb previously had no exit but "end call".
  const [orbCollapsed, setOrbCollapsed] = useState(false)
  const showVoiceOrb = modality === "voice" && voiceEntitled && !orbCollapsed

  // Leaving voice mode must not leave a stale collapse behind, or the next session
  // would open minimized with no orb.
  useEffect(() => {
    if (modality !== "voice") setOrbCollapsed(false)
  }, [modality])

  // 11a/11b speaker chrome only while Voice owns the floor (mic or TTS / voice stream).
  // Idle Text replies must not paint a graphite agent pill.
  const isLiveVoice =
    effectivePresence === "listening" ||
    effectivePresence === "understanding" ||
    effectivePresence === "thinking" ||
    effectivePresence === "speaking" ||
    effectivePresence === "interrupted" ||
    effectiveListening ||
    ttsSpeaking ||
    (modality === "voice" && isStreaming)
  const speaker: VoiceSpeaker =
    effectivePresence === "speaking" ||
    effectivePresence === "thinking" ||
    ttsSpeaking ||
    (modality === "voice" && isStreaming && !effectiveListening)
      ? "agent"
      : "user"
  const waveActive = isLiveVoice

  const isBusy = isStreaming || ttsSpeaking || effectiveListening

  useEffect(() => {
    primeVoicePlaybackUnlock()
  }, [])

  const armVoice = () => {
    onModalityChange?.("voice")
  }

  const stopVoiceCapture = () => {
    if (useDuplex && duplex?.active) {
      duplex.toggle()
      return
    }
    if (!useDuplex && isListening) {
      toggleListening()
    }
  }

  const startVoiceCapture = () => {
    if (disabled || !voiceEntitled) return
    void unlockVoicePlayback()
    if (useDuplex && duplex) {
      if (!duplexSupported) {
        onVoiceInputError?.("Live voice is not supported in this browser.")
        return
      }
      if (
        duplex.presence === "speaking" ||
        duplex.presence === "thinking" ||
        ttsSpeaking
      ) {
        duplex.bargeIn()
        onStop?.()
        armVoice()
        if (!duplex.active) duplex.toggle()
        return
      }
      armVoice()
      if (!duplex.active) duplex.toggle()
      return
    }
    if (!isSupported) {
      onVoiceInputError?.("Voice input is not supported in this browser.")
      return
    }
    if (ttsSpeaking || voicePresence === "speaking") {
      onStop?.()
    }
    armVoice()
    if (!isListening) toggleListening()
  }

  const handleWaveformClick = () => {
    if (disabled || !voiceEntitled) return
    // While collapsed the waveform is the way back to the orb. Treating it as
    // "stop" there would make minimize a trap: the only tap that looks like
    // restore would hang up instead.
    if (orbCollapsed && effectiveListening) {
      setOrbCollapsed(false)
      return
    }
    if (effectiveListening) {
      stopVoiceCapture()
      return
    }
    startVoiceCapture()
  }

  // The orb's mic control is a MUTE, not a hang-up. It used to call
  // handleWaveformClick, which ended the session outright -- so muting dropped the
  // call and left the orb reading "voice paused" beside "voice channel is live".
  const canMuteMic = Boolean(useDuplex && duplex?.active && duplex?.toggleMicMute)
  const micMuted = Boolean(useDuplex && duplex?.micMuted)

  // A contained orb without a container would position against the composer strip
  // and render as an unreadable sliver, so fall back to fullscreen rather than
  // paint something broken.
  const effectiveOrbVariant = voiceOrbVariant === "contained" && voiceOrbContainer ? "contained" : "fullscreen"
  const renderVoiceOrb = (orb: ReactNode) =>
    effectiveOrbVariant === "contained" && voiceOrbContainer ? createPortal(orb, voiceOrbContainer) : orb

  const handleMicMuteToggle = () => {
    if (disabled || !voiceEntitled) return
    if (canMuteMic) {
      duplex?.toggleMicMute?.()
      return
    }
    // No live duplex session to mute (Web Speech fallback, or not started yet).
    handleWaveformClick()
  }
  const exitVoiceMode = () => {
    stopVoiceCapture()
    onModalityChange?.("text")
    onClearVoiceError?.()
  }

  const waveformButton = (
    <TooltipProvider>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            onClick={handleWaveformClick}
            disabled={disabled || !voiceEntitled}
            aria-label={
              !voiceEntitled
                ? "Voice unavailable"
                : effectiveListening
                  ? "Stop voice"
                  : "Start voice"
            }
            aria-pressed={effectiveListening}
            className={cn(
              "flex h-8 w-8 shrink-0 items-center justify-center rounded-full transition-colors",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40",
              voiceEntitled
                ? "hover:bg-muted/60"
                : "cursor-not-allowed opacity-50",
              disabled && "opacity-40",
            )}
          >
            {!voiceEntitled ? (
              <Lock className="h-3.5 w-3.5 text-muted-foreground" aria-hidden />
            ) : (
              <GravitreWave
                speaker={speaker}
                active={waveActive}
                compact
                levels={duplex?.levels}
              />
            )}
          </button>
        </TooltipTrigger>
        <TooltipContent className="max-w-xs text-xs">
          {!voiceEntitled
            ? unavailableReason
            : !canUseVoiceInput
              ? "Voice input is not supported in this browser."
            : effectiveListening
              ? "Tap to stop voice input."
              : "Tap to start voice input. You can always type in the box."}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )

  const voiceErrorMessage = (
    voiceBilling
      ? "Voice paused — credits or payment needed"
      : (voicePresenceDetail || "").trim() || "Voice unavailable right now. Try again in a moment."
  ).trim()
  // Prefer the hook's own flag (works even when the parent hasn't wired
  // voicePresence/voicePresenceDetail down, e.g. the pre-conversation landing
  // composer) and fall back to the message-text match for the legacy path.
  const playbackBlocked = useDuplex
    ? Boolean(duplex?.playbackBlocked)
    : /playback.+blocked/i.test(voiceErrorMessage)
  const enableSound = () => {
    void unlockVoicePlayback()
    duplex?.resumeBlockedPlayback?.()
    onClearVoiceError?.()
  }

  return (
    <div className={cn("flex flex-col gap-2", className)} data-shared-chat-composer-controls="">
      {voicePresence === "error" ? (
        <div className="flex flex-wrap items-center gap-2" role="status">
          <p className={cn("text-xs", voiceBilling ? "text-warning" : "text-muted-foreground")}>
            {voiceErrorMessage}
          </p>
          {playbackBlocked ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-6 rounded-full px-2 text-[11px]"
              onClick={enableSound}
            >
              Enable sound
            </Button>
          ) : null}
        </div>
      ) : null}

      <div
        data-gvc-composer={bordered ? "" : undefined}
        className={cn(
          "flex items-end gap-1.5 pb-[max(0.375rem,env(safe-area-inset-bottom))]",
          bordered
            ? "gvc-composer min-h-[44px] px-1.5 py-1.5"
            : "min-h-[44px] rounded-[var(--np-radius-lg)] border border-transparent bg-[color:var(--g-surface-1)] px-2 py-1.5",
        )}
      >
        {waveformButton}

        <textarea
          aria-label="Message Gravitre"
          ref={setTextareaRef}
          value={input}
          onChange={(e) => onInputChange(e.target.value)}
          onKeyDown={(event) => {
            if (event.nativeEvent.isComposing) return
            if (event.key === "Enter" && !event.shiftKey) {
              void unlockVoicePlayback()
            }
            onKeyDown?.(event)
          }}
          rows={textareaRows}
          disabled={disabled}
          placeholder={placeholder}
          className={cn(
            "max-h-[160px] min-h-[32px] w-full flex-1 resize-none bg-transparent px-1 py-1.5 text-[14px] leading-snug outline-none placeholder:text-[color:var(--chat-surface-muted)] text-[color:var(--g-text-primary)]",
            textareaClassName,
          )}
          onInput={(event) => {
            const target = event.target as HTMLTextAreaElement
            target.style.height = "32px"
            target.style.height = `${Math.min(Math.max(target.scrollHeight, 32), 160)}px`
          }}
        />

        {actions}

        {showSubmit ? (
          isBusy ? (
            <button
              type="button"
              className="gvc-send"
              data-stop="true"
              aria-label="Stop"
              onClick={() => {
                if (isListening) toggleListening()
                onStop?.()
              }}
            >
              <Square className="h-3 w-3 fill-current" />
            </button>
          ) : (
            <button
              type={onSubmit ? "button" : "submit"}
              disabled={disabled || !canSubmit}
              className="gvc-send"
              aria-label="Send message"
              onClick={() => {
                void unlockVoicePlayback()
                onSubmit?.()
              }}
            >
              <ArrowUp className="h-4 w-4" strokeWidth={2.25} />
            </button>
          )
        ) : null}
      </div>

      {showVoiceOrb ? (
        renderVoiceOrb(
          <VoiceOrbTakeover
            speaker={speaker}
            agentLabel={agentLabel}
            onExitVoice={exitVoiceMode}
            onMicToggle={handleMicMuteToggle}
            onMinimize={() => setOrbCollapsed(true)}
            micActive={effectiveListening && !micMuted}
            micMuted={micMuted}
            sessionLive={Boolean(effectiveListening)}
            presence={useDuplex ? effectivePresence : null}
            failureReason={useDuplex ? duplex?.lastServerError : null}
            variant={effectiveOrbVariant}
            amplitude={duplex?.amplitude}
            playbackBlocked={playbackBlocked}
            onEnableSound={enableSound}
            activityLabel={activityLabel}
          />,
        )
      ) : null}
    </div>
  )
}
