"use client"

/**
 * What every Chat window shows inside its frame: the start screen or the conversation, and one message
 * box. The windows differ only in size and in the controls their header has room for.
 *
 * It owns no conversation state. Every value comes from AiWorkspace, the one place `useChat()` runs.
 */

import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from "react"
import type { UIMessage } from "ai"
import { FileText, Plus, X } from "lucide-react"
import {
  GravitreAIConversationComposer,
  GravitreAIConversationTranscript,
  type GravitreAIConversationTranscriptProps,
} from "@/components/gravitre/ai-conversation-core"
import { GravitreAIRuntimeDetails, INSPECTABLE } from "@/components/gravitre/ai-runtime-details"
import { ChatBackgroundItems } from "@/components/gravitre/assistant/chat-background-items"
import type { ChatExecutionResult, ChatPendingTask } from "@/components/gravitre/assistant/chat-execution-panel"
import { ChatSessionControls, type ChatSessionControlsProps } from "@/components/gravitre/assistant/chat-session-controls"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"
import type { ChatBackgroundId } from "@/lib/chat-background-themes"
import { uiMessageText } from "@/lib/chat-messages"
import { deriveAiRuntimeState, type AiRuntimeState } from "@/lib/gravitre-ai-runtime-state"
import { cn } from "@/lib/utils"
import type { ChatSurfaceVoiceProps } from "@/lib/voice-duplex-controls"
import { AiStart, AiStartIdeas } from "./ai-starting-state"

/** The conversation, as AiWorkspace holds it. The same on every window. */
export type ChatSurfaceProps = {
  messages: UIMessage[]
  showWaiting?: boolean
  isStreaming?: boolean
  status: "ready" | "submitted" | "streaming" | "error"
  isBusy?: boolean
  agentStatusLabel?: string
  /** What the last answer was built from. Shown under it. */
  explainability?: GravitreAIConversationTranscriptProps["explainability"]
  contextExplanation?: GravitreAIConversationTranscriptProps["contextExplanation"]
  contextSources?: GravitreAIConversationTranscriptProps["contextSources"]
  dialogueMode?: string | null
  executionResult?: ChatExecutionResult | null
  pendingTask?: ChatPendingTask | null
  confirmExecuting?: boolean
  onConfirmExecution?: () => void
  onRejectExecution?: () => void
  onModifyExecution?: () => void
  canApprove?: boolean
  conversationId?: string | null
  conversationTitle?: string
  onRegenerate?: (assistantMessageId: string) => void
  assistantLabel?: string
  waitingLabel?: string
  canContinueAfterStop?: boolean
  onContinueAfterStop?: () => void

  input: string
  onInputChange: (value: string) => void
  onSubmit: () => void
  canSubmit: boolean
  disabled?: boolean
  composerIsStreaming?: boolean
  onStop?: () => void
  voiceEntitled: boolean
  placeholder?: string
  inputRef?: RefObject<HTMLTextAreaElement | null>
  onKeyDown?: (event: KeyboardEvent<HTMLTextAreaElement>) => void
  voice?: ChatSurfaceVoiceProps
  tools?: ChatSurfaceTools
}

/** Everything else a Chat window lets someone do, so no size of it has less than another. */
export type ChatSurfaceTools = {
  onNewChat?: () => void
  onOpenHistory?: () => void
  onEditResend?: (messageId: string, text: string) => void
  onCopyText?: (text: string) => void
  onCopyLink?: (messageId: string) => void
  onSaveQuestion?: (userMessageId: string, text: string) => void
  followUps?: string[] | null
  onFollowUp?: (text: string) => void
  onGoodAnswer?: () => void
  goodAnswer?: "idle" | "sent"
  attach?: {
    files: Array<{ key: string; name: string; hint?: string }>
    onBrowse: () => void
    onRemove: (key: string) => void
  }
  session?: ChatSessionControlsProps
  background?: { value: ChatBackgroundId; onChange: (id: ChatBackgroundId) => void }
  /** Microphone settings. */
  extras?: ReactNode
  /** Above the conversation: a question about where to look, and how far the work has got. */
  beforeThread?: ReactNode
  /** Below it: results that aren't messages, and why a chat couldn't be opened. */
  afterThread?: ReactNode
}

export function chatRuntimeState(props: ChatSurfaceProps): AiRuntimeState {
  return deriveAiRuntimeState({
    status: props.status,
    isStreaming: props.isStreaming,
    isBusy: props.isBusy,
    dialogueMode: props.dialogueMode,
    pendingTask: props.pendingTask,
    executionResult: props.executionResult,
    confirmExecuting: props.confirmExecuting,
    canApprove: props.canApprove,
    canContinueAfterStop: props.canContinueAfterStop,
  })
}

/** The card or the steps in the conversation already say this, so a second line would only repeat it. */
function shownInConversation(state: AiRuntimeState, props: ChatSurfaceProps): boolean {
  if (["streaming", "generating", "completed", "needs_approval", "verifying"].includes(state)) return true
  if (state === "blocked") return Boolean(props.pendingTask?.type)
  return state === "failed" && props.executionResult?.success === false
}

/** Menu entries every window has. Each window adds its own around them. */
export function ChatToolItems({
  tools,
  state,
  onDetails,
}: {
  tools?: ChatSurfaceTools
  state: AiRuntimeState
  onDetails: () => void
}) {
  return (
    <>
      {INSPECTABLE.has(state) ? <DropdownMenuItem onSelect={onDetails}>Details of the last message</DropdownMenuItem> : null}
      {tools?.background ? <ChatBackgroundItems {...tools.background} /> : null}
      <DropdownMenuItem asChild>
        <a href="/audit">View audit trail</a>
      </DropdownMenuItem>
      <DropdownMenuItem asChild>
        <a href="/ai/help/control">How Gravitre keeps you in control</a>
      </DropdownMenuItem>
    </>
  )
}

export function ChatBody({
  narrow = false,
  detailsOpen,
  onDetailsOpenChange,
  inspectorSide,
  composition = "conversation",
  canvas,
  overlay,
  orbHost,
  ...props
}: ChatSurfaceProps & {
  narrow?: boolean
  detailsOpen: boolean
  onDetailsOpenChange: (open: boolean) => void
  inspectorSide?: "right" | "bottom"
  /** Conversation, the work beside it, or the work alone. */
  composition?: "conversation" | "split" | "work"
  canvas?: ReactNode
  /** Covers the conversation but not the window's header. */
  overlay?: ReactNode
  orbHost: HTMLElement | null
}) {
  const { messages, showWaiting, isStreaming, tools, inputRef, onInputChange } = props
  const state = chatRuntimeState(props)
  const showCanvas = composition !== "conversation" && Boolean(canvas)
  const isEmpty = messages.length === 0 && !showWaiting && !isStreaming && !tools?.beforeThread && !tools?.afterThread
  const lastUser = [...messages].reverse().find((message) => message.role === "user")
  const pattern = tools?.background && tools.background.value !== "plain" ? tools.background.value : null

  // Follow the newest words while the reader is at the end; leave them alone once they scroll up.
  const scroller = useRef<HTMLDivElement | null>(null)
  const following = useRef(true)
  const lastUserId = lastUser?.id
  useEffect(() => {
    following.current = true
  }, [lastUserId])
  useLayoutEffect(() => {
    const el = scroller.current
    // A linked message is being scrolled to.
    if (el && following.current && !el.querySelector(".ai-message-deep-link-target")) el.scrollTop = el.scrollHeight
  })

  const composer = (
    <>
      <GravitreAIConversationComposer
        input={props.input}
        onInputChange={onInputChange}
        onSubmit={props.onSubmit}
        canSubmit={props.canSubmit}
        showSubmit
        disabled={props.disabled}
        isStreaming={props.composerIsStreaming}
        onStop={props.onStop}
        voiceEntitled={props.voiceEntitled}
        placeholder={props.placeholder}
        agentLabel={props.assistantLabel}
        activityLabel={props.agentStatusLabel}
        inputRef={inputRef}
        onKeyDown={props.onKeyDown}
        voiceOrbVariant="contained"
        voiceOrbContainer={orbHost}
        {...props.voice}
        attachments={
          tools?.attach?.files.length ? (
            <ul className="gc-files" aria-label="Files with this message">
              {tools.attach.files.map((file) => (
                <li key={file.key} className="gc-file" title={file.hint ?? file.name}>
                  <FileText className="h-3.5 w-3.5 shrink-0" aria-hidden />
                  <span className="truncate">{file.name}</span>
                  <button
                    type="button"
                    className="grid size-6 place-items-center rounded-full hover:bg-[color:var(--gc-line)]"
                    aria-label={`Remove ${file.name}`}
                    onClick={() => tools.attach!.onRemove(file.key)}
                  >
                    <X className="h-3.5 w-3.5" aria-hidden />
                  </button>
                </li>
              ))}
            </ul>
          ) : undefined
        }
        toolsStart={
          <>
            {tools?.attach ? (
              <button
                type="button"
                className="gc-tb"
                aria-label="Browse files"
                title="Add a file from your connected apps. Gravitre only reads it."
                disabled={props.disabled}
                onClick={tools.attach.onBrowse}
              >
                <Plus aria-hidden />
              </button>
            ) : null}
            {tools?.session ? <ChatSessionControls {...tools.session} /> : null}
          </>
        }
        trailingExtras={tools?.extras}
      />
      {isEmpty ? null : <p className="gc-fine">Gravitre asks before it changes anything.</p>}
    </>
  )

  return (
    <div className={cn("relative flex min-h-0 min-w-0 flex-1 flex-col", isEmpty && "overflow-y-auto")}>
      <div
        data-gravitre-ai-composition-body={composition}
        className={cn(
          isEmpty ? "mt-auto shrink-0" : "min-h-0 flex-1",
          composition === "split" && showCanvas
            ? "grid overflow-hidden md:grid-cols-[minmax(280px,1fr)_1.15fr]"
            : "flex flex-col overflow-hidden",
        )}
      >
        {/* Hidden, not unmounted, in Work view: scroll position and the answer being written survive. */}
        <div
          ref={scroller}
          hidden={composition === "work"}
          data-chat-scroll=""
          data-chat-bg={pattern ?? undefined}
          onScroll={(event) => {
            const el = event.currentTarget
            following.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
          }}
          className={cn("gc-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain", pattern && "ai-chat-canvas")}
        >
          {isEmpty ? (
            <AiStart narrow={narrow} onInputChange={onInputChange} inputRef={inputRef} />
          ) : null}
          {tools?.beforeThread ? <div className="gc-col mb-4">{tools.beforeThread}</div> : null}
          <GravitreAIConversationTranscript
            routeKey="/ai"
            messages={messages}
            showWaiting={showWaiting}
            isStreaming={isStreaming}
            status={props.status}
            isBusy={props.isBusy}
            agentStatusLabel={props.agentStatusLabel}
            explainability={props.explainability}
            contextExplanation={props.contextExplanation}
            contextSources={props.contextSources}
            dialogueMode={props.dialogueMode}
            executionResult={props.executionResult}
            pendingTask={props.pendingTask}
            confirmExecuting={props.confirmExecuting}
            onConfirmExecution={props.onConfirmExecution}
            onRejectExecution={props.onRejectExecution}
            onModifyExecution={props.onModifyExecution}
            canApprove={props.canApprove}
            conversationId={props.conversationId}
            conversationTitle={props.conversationTitle}
            onRegenerate={props.onRegenerate}
            onEditResend={tools?.onEditResend}
            onCopyText={tools?.onCopyText}
            onCopyLink={tools?.onCopyLink}
            onSaveQuestion={tools?.onSaveQuestion}
            assistantLabel={props.assistantLabel}
            waitingLabel={props.waitingLabel}
            canContinueAfterStop={props.canContinueAfterStop}
            onContinueAfterStop={props.onContinueAfterStop}
            followUps={tools?.followUps}
            onFollowUp={tools?.onFollowUp}
            onGoodAnswer={tools?.onGoodAnswer}
            goodAnswer={tools?.goodAnswer}
          />
          {tools?.afterThread ? <div className="gc-col space-y-4 pb-4">{tools.afterThread}</div> : null}
          <div className="gc-col">
            <GravitreAIRuntimeDetails
              state={state}
              quiet={shownInConversation(state, props)}
              onRetry={
                lastUser && tools?.onEditResend
                  ? () => tools.onEditResend!(lastUser.id, uiMessageText(lastUser))
                  : undefined
              }
              open={detailsOpen}
              onOpenChange={onDetailsOpenChange}
              inspectorSide={inspectorSide}
              conversationId={props.conversationId}
              messages={messages}
              executionResult={props.executionResult}
              pendingTask={props.pendingTask}
            />
          </div>
        </div>
        {showCanvas ? canvas : null}
      </div>
      {/* One place in the tree for the message box, so nothing typed or spoken is lost when the first message is sent. */}
      <div className="gc-dock" data-start={isEmpty ? "" : undefined}>
        <div className="gc-col">{composer}</div>
      </div>
      {isEmpty ? (
        <div className="mb-auto shrink-0 px-4 pb-10">
          <AiStartIdeas narrow={narrow} onInputChange={onInputChange} inputRef={inputRef} />
        </div>
      ) : null}
      {overlay}
    </div>
  )
}

/** The element the contained voice screen fills. State, not a ref: the message box needs a render once it exists. */
export function useOrbHost() {
  const [host, setHost] = useState<HTMLDivElement | null>(null)
  return [host, setHost] as const
}
