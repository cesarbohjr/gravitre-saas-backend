"use client"

/**
 * GravitreAIWorkspaceProvider — Phase 1 of the AI Agent Workspace redesign.
 *
 * See docs/delivery/ai-agent-floating-workspace-architecture-2026-09-07.md
 * (Part B3, Part C6 "1. State-hoisting refactor") for the approved plan this
 * file implements.
 *
 * This provider is mounted exactly once, in `app/layout.tsx`, ABOVE every
 * per-page `<AppShell>` instance (see architecture doc Finding A5 — AppShell
 * is remounted on every route change; this provider must not be). That means
 * its own React state — `presentationMode`, `pageContext`, and the
 * conversation/approval/voice *snapshots* published into it — survives
 * navigation between `/ai`, `/agents/[id]/chat`, and every other route.
 *
 * Phase 1 scope, deliberately narrow:
 *  - `presentationMode` exists with a real setter, but nothing reads it to
 *    change rendering yet. It defaults to "expanded" because that is what
 *    today's full-page `/ai` and `/agents/[id]/chat` routes already are —
 *    changing this default would be a visible behavior change, which this
 *    phase forbids. Helper/Float/Fullscreen chrome is Phase 2/3.
 *  - `pageContext` is genuinely new capability (nothing captured "what page
 *    the user is on" before this). It is intentionally kept separate from
 *    conversation state (architecture doc B3) — reading it never mutates the
 *    active conversation, and nothing today reads it to alter the UI.
 *  - `conversation` / `approval` / `voice` are *snapshots* published by
 *    whichever route/component currently owns the real `useChat` / voice /
 *    approval hooks (still instantiated per-route today, in
 *    `AiWorkspace` (canonical). Agent chat and Ask Gravitre are presentations
 *    / entries on that runtime — they must not mount a second `useChat`). The extracted
 *    `GravitreAIConversation` components in `ai-conversation-core.tsx` are
 *    the single place that publishes these snapshots, so any future
 *    Helper/Float shell (Phase 2+) has one canonical place to read "what is
 *    the currently active conversation" without prop-drilling.
 *
 * No Redux/Zustand — React Context + the existing hook patterns, per the
 * architecture doc's B3 recommendation.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react"
import { usePathname, useParams } from "next/navigation"
import { isAiHelpRoute } from "@/lib/page-family"
import { GRAVITRE_AI_FLOAT_ENABLED } from "@/lib/ai-workspace-flags"
import { modeToRemember, restoreTargetMode } from "@/lib/chat-window-state"
import {
  deriveCanonicalPresentation,
  toLegacyPresentationMode,
  type CanonicalPresentationState,
  type GravitrePresentationInput,
  type LegacyPresentationMode,
} from "@/lib/gravitre-ai-presentation"
import {
  legacyToWindowManagerPreference,
  readWindowManagerPreference,
  resolvePreferredWindowMode,
  windowManagerModeToLegacy,
  writeWindowManagerPreference,
} from "@/lib/gravitre-window-manager"
import {
  isGravitreAiInstrumentationEnabled,
  publishGravitreAiWorkspaceDebug,
} from "@/lib/gravitre-ai-runtime"
import type { UIMessage } from "ai"
import type { ChatModality } from "@/components/gravitre/assistant/voice-mode-toggle"
import type { VoicePresenceState } from "@/components/gravitre/assistant/voice-session-presence"
import type {
  ChatExecutionResult,
  ChatPendingTask,
} from "@/components/gravitre/assistant/chat-execution-panel"

/**
 * Accepts canonical names (minimized/compact/expanded/fullscreen) and the
 * shipped aliases (helper/float). Internal state stores the legacy value.
 */
export type GravitrePresentationMode = GravitrePresentationInput

export interface GravitreAISelectedEntity {
  kind: string
  id: string
  label: string
}

export interface GravitreAIAgentScope {
  agentId: string
  name: string
  role?: string | null
  responseStyle?: string | null
}

export interface GravitreAIComposerIntent {
  text: string
  submit: boolean
  /** The person asked to talk, so the answer is read aloud where Voice is available. */
  voice: boolean
  nonce: number
}

export interface GravitreAISummonOptions {
  /** Default compact when working on another page. `/ai` uses fullscreen. */
  presentation?: GravitrePresentationInput
  composerText?: string
  submit?: boolean
  voice?: boolean
  selected?: GravitreAISelectedEntity | null
  agentScope?: GravitreAIAgentScope | null
}

export interface GravitreAIPageContext {
  /** Current route pathname, e.g. "/ai" or "/agents/42/chat". */
  pathname: string
  /** Current dynamic route params, e.g. { id: "42" } for /agents/[id]/chat. */
  params: Record<string, string | string[] | undefined>
  /** Selected object on the current surface, when a summon captured one. */
  selected: GravitreAISelectedEntity | null
}

export interface GravitreAIConversationSnapshot {
  /** Which route published this snapshot — "/ai" or "/agents/[id]/chat". */
  routeKey: string
  activeConversationId: string | null
  conversationTitle: string
  messages: UIMessage[]
  status: "ready" | "submitted" | "streaming" | "error"
  isStreaming: boolean
  isBusy: boolean
}

export interface GravitreAIApprovalSnapshot {
  dialogueMode: string | null
  pendingTask: ChatPendingTask | null
  executionResult: ChatExecutionResult | null
  confirmExecuting: boolean
}

export interface GravitreAIVoiceSnapshot {
  modality: ChatModality
  presence: VoicePresenceState
  presenceDetail?: string
  billing: boolean
}

export interface GravitreAIWorkspaceContextValue {
  /** Stable for the lifetime of this provider instance — see
   * __tests__/gravitre/ai-workspace-provider.test.ts for the mutation-proof
   * check that this does NOT change across simulated route navigation. */
  instanceId: string
  presentationMode: GravitrePresentationMode
  setPresentationMode: (mode: GravitrePresentationMode) => void
  /**
   * Phase 3 addition. `presentationMode`'s default value is the literal
   * string `"expanded"` (see the file header above and
   * `__tests__/gravitre/ai-workspace-provider.test.ts`'s
   * "defaults presentationMode to 'expanded'" test) — that value has meant
   * "today's normal full-page `/ai` (or `/agents/[id]/chat`), no special
   * chrome" since Phase 1, when no `presentationMode` value had any
   * rendering consequence yet.
   *
   * Phase 3 gives `"expanded"`/`"fullscreen"` a real rendering consequence
   * for the first time (`GravitreAIWorkspaceShell`). `floatWorkspaceOpen` is
   * a separate, explicit "is the floating workspace currently active" flag
   * so `GravitreAIWorkspaceShell` (and the Float bridge) can render on top
   * of the normal full-page layout without conflating that with
   * `presentationMode`'s own "expanded" default.
   *
   * Architecture doc Part B's "Open decision #4" ("do direct `/ai` visits
   * open the floating workspace in Expanded mode?") was explicitly left open
   * through Phase 3–5 (Phase 5 shipped with the answer "no, keep `/ai` as a
   * plain full-page embed"). Cesar revisited that call on 2026-09-09 after
   * seeing Phase 5 live — see this file's `useEffect` below — and chose
   * "yes": a direct `/ai` visit now auto-opens the Expanded shell, the same
   * chrome reached from any other page's Helper → Float → Expand. This is
   * still not the *only* way to reach `/ai`'s content — closing the shell
   * (or navigating there with the shell already explicitly closed this
   * session) falls back to the pre-Phase-5 full-page embed, unchanged.
   */
  floatWorkspaceOpen: boolean
  setFloatWorkspaceOpen: (open: boolean) => void
  /**
   * The mode to come back to when the launcher reopens the chat.
   *
   * Without this, closing to the launcher set the mode to "expanded" regardless
   * of what the user was in, and the launcher then always opened "float": a user
   * working in fullscreen came back to a small window, and a user in a small
   * window could not be returned to it. Never "helper", since restoring to the
   * launcher would look like the click did nothing.
   */
  previousPresentationMode: GravitrePresentationMode
  /** Records the current mode as the restore target, then closes to the launcher. */
  minimizeToHelper: () => void
  /**
   * Reopens at the mode the user minimized from; before any minimize this
   * session, at the remembered preference or the contextual default.
   */
  restoreFromHelper: () => void
  /**
   * True once after the workspace closes to the launcher, so the launcher can take
   * focus when it mounts. Without it, focus falls to <body> because the control the
   * user pressed unmounts with the workspace.
   */
  takeHelperFocusRequest: () => boolean
  /** Explicit window-mode choice (dock / undock): applies it and remembers it. */
  choosePresentationMode: (mode: GravitrePresentationMode) => void
  /** Canonical name of the visible presentation (minimized/compact/expanded/fullscreen). */
  canonicalPresentation: CanonicalPresentationState
  /**
   * Open the canonical workspace over the current page. Without an explicit
   * `presentation`, opens at the remembered preference or the contextual
   * default (G-STRUCT A3). Does not navigate to `/ai`.
   */
  summonWorkspace: (options?: GravitreAISummonOptions) => void
  agentScope: GravitreAIAgentScope | null
  setAgentScope: (scope: GravitreAIAgentScope | null) => void
  /** Page selection for Ask Gravitre — does not open the workspace. */
  setSelectedEntity: (selected: GravitreAISelectedEntity | null) => void
  /** Clears object selection without starting a new thread. */
  clearSelectedEntity: () => void
  composerIntent: GravitreAIComposerIntent | null
  consumeComposerIntent: (nonce: number) => boolean
  pageContext: GravitreAIPageContext
  conversation: GravitreAIConversationSnapshot | null
  setConversation: (snapshot: GravitreAIConversationSnapshot | null) => void
  approval: GravitreAIApprovalSnapshot | null
  setApproval: (snapshot: GravitreAIApprovalSnapshot | null) => void
  voice: GravitreAIVoiceSnapshot | null
  setVoice: (snapshot: GravitreAIVoiceSnapshot | null) => void
}

const GravitreAIWorkspaceContext = createContext<GravitreAIWorkspaceContextValue | null>(null)

function createInstanceId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID()
  }
  return `gravitre-ai-workspace-${Math.random().toString(36).slice(2)}-${Date.now()}`
}

export function GravitreAIWorkspaceProvider({ children }: { children: ReactNode }) {
  const instanceIdRef = useRef<string | null>(null)
  if (!instanceIdRef.current) instanceIdRef.current = createInstanceId()

  const [presentationMode, setPresentationModeState] = useState<LegacyPresentationMode>("expanded")
  const [floatWorkspaceOpen, setFloatWorkspaceOpenState] = useState(false)
  const [conversation, setConversation] = useState<GravitreAIConversationSnapshot | null>(null)
  const [approval, setApproval] = useState<GravitreAIApprovalSnapshot | null>(null)
  const [voice, setVoice] = useState<GravitreAIVoiceSnapshot | null>(null)
  const [selectedEntity, setSelectedEntity] = useState<GravitreAISelectedEntity | null>(null)
  const [agentScope, setAgentScope] = useState<GravitreAIAgentScope | null>(null)
  const [composerIntent, setComposerIntent] = useState<GravitreAIComposerIntent | null>(null)
  const composerNonceRef = useRef(0)
  const consumedComposerNonceRef = useRef(0)

  const setPresentationMode = useCallback((mode: GravitrePresentationMode) => {
    setPresentationModeState(toLegacyPresentationMode(mode))
  }, [])

  // Tracks whether the user has explicitly closed the floating workspace at
  // least once this session (via `setFloatWorkspaceOpen(false)` — the shell
  // bridges' "Close to helper" control is the only caller of that today).
  // The auto-open effect below checks this so closing the shell on `/ai`
  // sticks for the rest of the session instead of immediately reopening on
  // the next render/navigation. A fresh page load resets it, which is the
  // intended "default experience" behavior, not a bug.
  const explicitlyClosedRef = useRef(false)
  const helperFocusRequestedRef = useRef(false)

  const setFloatWorkspaceOpen = useCallback((open: boolean) => {
    explicitlyClosedRef.current = !open
    helperFocusRequestedRef.current = !open
    setFloatWorkspaceOpenState(open)
  }, [])

  const takeHelperFocusRequest = useCallback(() => {
    const requested = helperFocusRequestedRef.current
    helperFocusRequestedRef.current = false
    return requested
  }, [])

  const [previousPresentationMode, setPreviousPresentationMode] =
    useState<GravitrePresentationMode>("float")
  // False until the user minimizes once this session; until then the launcher
  // opens at the remembered preference or the contextual default (G-STRUCT A3).
  const hasRestoreTargetRef = useRef(false)
  const presentationModeRef = useRef(presentationMode)
  presentationModeRef.current = presentationMode

  const minimizeToHelper = useCallback(() => {
    // Capture before closing. The old closeToHelper() overwrote the mode with
    // "expanded" first, which destroyed the only record of where to return to.
    const remembered = modeToRemember(presentationModeRef.current)
    setPreviousPresentationMode(remembered)
    hasRestoreTargetRef.current = true
    const preference = legacyToWindowManagerPreference(toLegacyPresentationMode(remembered))
    if (preference) writeWindowManagerPreference(preference)
    setFloatWorkspaceOpen(false)
  }, [setFloatWorkspaceOpen])

  /** Explicit user choice of window mode (dock/undock): applied and remembered. */
  const choosePresentationMode = useCallback((mode: GravitrePresentationMode) => {
    const legacy = toLegacyPresentationMode(mode)
    setPresentationModeState(legacy)
    const preference = legacyToWindowManagerPreference(legacy)
    if (preference) writeWindowManagerPreference(preference)
  }, [])

  // usePathname/useParams are safe this high in the tree — OnboardingChecklist
  // (also mounted directly in app/layout.tsx) already relies on the same
  // Next.js App Router behavior.
  const pathname = usePathname() ?? ""

  const hasPendingApproval = Boolean(approval?.pendingTask)
  const resolveOpenMode = useCallback((): LegacyPresentationMode => {
    const resolved = resolvePreferredWindowMode({
      hints: {
        pathname,
        viewportWidth: typeof window !== "undefined" ? window.innerWidth : 0,
        hasPendingApproval,
      },
      preference: readWindowManagerPreference(),
    })
    return windowManagerModeToLegacy(resolved)
  }, [pathname, hasPendingApproval])

  const restoreFromHelper = useCallback(() => {
    setPresentationMode(
      hasRestoreTargetRef.current ? restoreTargetMode(previousPresentationMode) : resolveOpenMode(),
    )
    setFloatWorkspaceOpen(true)
  }, [previousPresentationMode, resolveOpenMode, setFloatWorkspaceOpen, setPresentationMode])
  const rawParams = useParams()
  const prevPathnameRef = useRef(pathname)

  useEffect(() => {
    if (prevPathnameRef.current === pathname) return
    prevPathnameRef.current = pathname
    setSelectedEntity(null)
    const path = pathname.split("?")[0] ?? ""
    if (!/^\/agents\/[^/]+\/chat\/?$/.test(path)) {
      setAgentScope(null)
    }
  }, [pathname])
  const pageContext = useMemo<GravitreAIPageContext>(
    () => ({
      pathname,
      params: (rawParams ?? {}) as Record<string, string | string[] | undefined>,
      selected: selectedEntity,
    }),
    [pathname, rawParams, selectedEntity],
  )

  const onAiRoute =
    pathname === "/ai" ||
    (pathname.startsWith("/ai/") && !isAiHelpRoute(pathname)) ||
    (process.env.NEXT_PUBLIC_PLAYWRIGHT_E2E === "1" && pathname === "/e2e/shots/ai")

  const canonicalPresentation = deriveCanonicalPresentation({
    floatWorkspaceOpen,
    mode: presentationMode,
  })

  const consumeComposerIntent = useCallback((nonce: number) => {
    if (nonce !== composerNonceRef.current || nonce === consumedComposerNonceRef.current) return false
    consumedComposerNonceRef.current = nonce
    setComposerIntent(current => current?.nonce === nonce ? null : current)
    return true
  }, [])

  const clearSelectedEntity = useCallback(() => {
    setSelectedEntity(null)
  }, [])

  const summonWorkspace = useCallback(
    (options?: GravitreAISummonOptions) => {
      if (options && "selected" in options) {
        setSelectedEntity(options.selected ?? null)
      }
      if (options && "agentScope" in options) {
        setAgentScope(options.agentScope ?? null)
      }
      const text = options?.composerText?.trim() ?? ""
      if (text) {
        composerNonceRef.current += 1
        setComposerIntent({
          text,
          submit: Boolean(options?.submit),
          voice: Boolean(options?.voice),
          nonce: composerNonceRef.current,
        })
      }
      const next = options?.presentation ? toLegacyPresentationMode(options.presentation) : resolveOpenMode()
      if (next === "helper") {
        setFloatWorkspaceOpen(false)
        return
      }
      setPresentationModeState(next)
      setFloatWorkspaceOpen(true)
    },
    [resolveOpenMode, setFloatWorkspaceOpen],
  )

  // Direct `/ai` is fullscreen of the canonical workspace (UX Reset 1.0),
  // not a second runtime and not compact overlay by default.
  useEffect(() => {
    // Following a help link from an open chat must reveal the document. Keep
    // the conversation and preferred mode so returning to chat can reopen it.
    if (isAiHelpRoute(pathname)) setFloatWorkspaceOpenState(false)
  }, [pathname])

  useEffect(() => {
    if (!GRAVITRE_AI_FLOAT_ENABLED) return
    if (!onAiRoute) return
    if (floatWorkspaceOpen) return
    if (explicitlyClosedRef.current) return
    setFloatWorkspaceOpenState(true)
    setPresentationModeState("fullscreen")
  }, [onAiRoute, floatWorkspaceOpen])

  useEffect(() => {
    publishGravitreAiWorkspaceDebug({
      presentation: presentationMode,
      canonicalPresentation,
      pathname,
      agentScopeId: agentScope?.agentId ?? null,
      agentScopeName: agentScope?.name ?? null,
      selected: selectedEntity,
      voiceModality: voice?.modality ?? null,
      voicePresence: voice?.presence ?? null,
    })
  }, [
    presentationMode,
    canonicalPresentation,
    pathname,
    agentScope,
    selectedEntity,
    voice,
  ])

  useEffect(() => {
    if (!isGravitreAiInstrumentationEnabled()) return
    const w = window as Window & {
      __GRAVITRE_AI_TEST?: {
        summonWorkspace: typeof summonWorkspace
        setPresentationMode: typeof setPresentationMode
        minimizeToHelper: typeof minimizeToHelper
        restoreFromHelper: typeof restoreFromHelper
        setAgentScope: typeof setAgentScope
        setSelectedEntity: typeof setSelectedEntity
        setVoice: typeof setVoice
      }
    }
    w.__GRAVITRE_AI_TEST = {
      summonWorkspace,
      setPresentationMode,
      minimizeToHelper,
      restoreFromHelper,
      setAgentScope,
      setSelectedEntity,
      setVoice,
    }
    return () => {
      delete w.__GRAVITRE_AI_TEST
    }
  }, [
    summonWorkspace,
    setPresentationMode,
    minimizeToHelper,
    restoreFromHelper,
    setAgentScope,
    setSelectedEntity,
    setVoice,
  ])

  const value = useMemo<GravitreAIWorkspaceContextValue>(
    () => ({
      instanceId: instanceIdRef.current as string,
      presentationMode,
      setPresentationMode,
      floatWorkspaceOpen,
      setFloatWorkspaceOpen,
      previousPresentationMode,
      minimizeToHelper,
      restoreFromHelper,
      takeHelperFocusRequest,
      choosePresentationMode,
      canonicalPresentation,
      summonWorkspace,
      agentScope,
      setAgentScope,
      setSelectedEntity,
      clearSelectedEntity,
      composerIntent,
      consumeComposerIntent,
      pageContext,
      conversation,
      setConversation,
      approval,
      setApproval,
      voice,
      setVoice,
    }),
    [
      presentationMode,
      setPresentationMode,
      floatWorkspaceOpen,
      setFloatWorkspaceOpen,
      previousPresentationMode,
      minimizeToHelper,
      restoreFromHelper,
      takeHelperFocusRequest,
      choosePresentationMode,
      canonicalPresentation,
      summonWorkspace,
      agentScope,
      setSelectedEntity,
      clearSelectedEntity,
      composerIntent,
      consumeComposerIntent,
      pageContext,
      conversation,
      approval,
      voice,
    ],
  )

  return (
    <GravitreAIWorkspaceContext.Provider value={value}>
      {children}
    </GravitreAIWorkspaceContext.Provider>
  )
}

/**
 * Consume the shared Gravitre AI workspace context. Throws outside a
 * `GravitreAIWorkspaceProvider` so a missing mount (e.g. a future route
 * rendered outside `app/layout.tsx`'s tree) fails loudly instead of silently
 * falling back to per-component local state.
 */
export function useGravitreAIWorkspace(): GravitreAIWorkspaceContextValue {
  const ctx = useContext(GravitreAIWorkspaceContext)
  if (!ctx) {
    throw new Error(
      "useGravitreAIWorkspace() must be used within a GravitreAIWorkspaceProvider. " +
        "It is mounted once in apps/web/app/layout.tsx — if you see this error, " +
        "something is rendering outside that tree.",
    )
  }
  return ctx
}

/**
 * Non-throwing read for presentation components that are also rendered
 * standalone (tests, dev previews). Anything that needs the workspace to exist
 * must use `useGravitreAIWorkspace()` instead.
 */
export function useOptionalGravitreAIWorkspace(): GravitreAIWorkspaceContextValue | null {
  return useContext(GravitreAIWorkspaceContext)
}

/** Publish the current page object into Ask context without opening chat. */
export function usePublishGravitreAISelection(selected: GravitreAISelectedEntity | null) {
  const { setSelectedEntity } = useGravitreAIWorkspace()
  const id = selected?.id ?? null
  const kind = selected?.kind ?? null
  const label = selected?.label ?? null
  useEffect(() => {
    if (!id || !kind || !label) {
      setSelectedEntity(null)
      return
    }
    setSelectedEntity({ id, kind, label })
  }, [id, kind, label, setSelectedEntity])
}
