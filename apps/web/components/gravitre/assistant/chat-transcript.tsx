"use client"

import { useCallback, useState, type ReactNode } from "react"
import { INTERRUPTED_REPLY_NOTE, isInterruptedReply } from "@/lib/interrupted-reply"
import { AssistantMarkdown } from "@/components/gravitre/assistant/assistant-markdown"
import { motion } from "framer-motion"
import {
  AlertCircle,
  BookmarkPlus,
  Copy,
  Link2,
  Pencil,
  RefreshCw,
} from "lucide-react"
import { useAiSendFailure } from "@/lib/ai-send-failure"
import "@/components/gravitre/ai-chat.css"
import type { UIMessage } from "ai"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { polishAssistantText } from "@/lib/plain-english"
import {
  CHAT_ACTION_RAIL_CLASS,
  CHAT_ASSISTANT_BUBBLE_CLASS,
  CHAT_BUBBLE_BASE_CLASS,
  CHAT_PROSE_CLASS,
} from "@/lib/chat-typography"
import { AssistantSourceLinks } from "@/components/gravitre/assistant/assistant-source-links"
import { ExplainabilityPanel } from "@/components/gravitre/assistant/explainability-panel"
import type { ContextSourcesSummary } from "@/lib/context-sources"
import {
  ChatExecutionPanel,
  type ChatExecutionResult,
  type ChatPendingTask,
} from "@/components/gravitre/assistant/chat-execution-panel"
import { type ToolInvocation, isInternalToolGateResult } from "@/components/gravitre/assistant/tool-chip"
import { ToolExecutionGroup } from "@/components/gravitre/agent-ui/tool-execution-group"
import { ThinkingRow } from "@/components/gravitre/agent-ui/thinking-row"
import { ClarificationMessage } from "@/components/gravitre/assistant/clarification-message"
import { DialogueModeChip } from "@/components/gravitre/assistant/dialogue-mode-chip"
import { shouldShowDialogueModeChip } from "@/lib/dialogue-mode-labels"
import { SAFE_STATUS_FALLBACK, sanitizeUserActivityLabel } from "@/lib/ai-state-matrix"
import { looksLikeToolJson, uiMessageText } from "@/lib/chat-messages"
import {
  formatMessageDayDivider,
  formatMessageExactTime,
  formatMessageRelativeTime,
  messageCreatedAt,
  shouldShowClusterTimestamp,
  shouldShowDayDivider,
} from "@/lib/chat-message-time"
import { ReadAloudButton } from "@/components/gravitre/assistant/read-aloud-button"
import { GravitreChatAvatar } from "@/components/gravitre/assistant/gravitre-chat-avatar"

function extractToolInvocations(message: UIMessage, turnOpen = false): ToolInvocation[] {
  const invocations: ToolInvocation[] = []
  for (const part of message.parts ?? []) {
    const row = part as {
      type?: string
      toolCallId?: string
      toolName?: string
      state?: string
      output?: unknown
      result?: unknown
    }
    if (!row.type?.startsWith("tool-") && row.type !== "dynamic-tool") continue
    const toolName = row.toolName || row.type?.replace(/^tool-/, "") || "tool"
    const result = row.output ?? row.result
    const state = row.state === "output-available" || result !== undefined ? "result" : "call"
    invocations.push({
      toolCallId: row.toolCallId || `${message.id}-${toolName}-${invocations.length}`,
      toolName,
      state: state as ToolInvocation["state"],
      result,
      // A call with no result once its turn has ended (error, stop, reload)
      // will never return; show it as stopped rather than spinning forever.
      stopped: state === "call" && !turnOpen,
    })
  }
  return invocations
}

/**
 * The assistant avatar lives in `GravitreChatAvatar`, which implements the
 * idle / thinking / speaking states from the design handoff. It is a filled 36px
 * circle carrying the mark, so it matches the user avatar's mass on the opposite
 * side of the thread — see that component for the sizing and asset rationale.
 */

type ChatTranscriptProps = {
  messages: UIMessage[]
  showWaiting?: boolean
  explainability?: {
    summary?: string
    evidence?: Array<{ label?: string; kind?: string; relevance?: number }>
    confidence_note?: string
    missing_context?: string[]
  } | null
  contextExplanation?: string | null
  /** Sources the latest answer was built from (LIVE path); shown on the last answer only. */
  contextSources?: ContextSourcesSummary | null
  dialogueMode?: string | null
  executionResult?: ChatExecutionResult | null
  pendingTask?: ChatPendingTask | null
  confirmExecuting?: boolean
  onConfirmExecution?: () => void
  onRejectExecution?: () => void
  onModifyExecution?: () => void
  canApprove?: boolean
  /** Edit a prior user message and resend as a new turn (history not overwritten). */
  onEditResend?: (messageId: string, text: string) => void
  conversationId?: string | null
  onRegenerate?: (assistantMessageId: string) => void
  onCopyText?: (text: string) => void
  onCopyLink?: (messageId: string) => void
  /** Honest no-op reporter when Save Question has no backend — parent shows toast. */
  onSaveQuestion?: (userMessageId: string, text: string) => void
  /**
   * Display name above the bubble (persona / department agent name).
   * Does not change the avatar disc — that is always the Gravitre mark.
   */
  assistantLabel?: string
  waitingLabel?: string
  isStreaming?: boolean
  agentStatusLabel?: string
  canContinueAfterStop?: boolean
  onContinueAfterStop?: () => void
  /** Chat status; "error" shows the failed-turn card at the end of the thread. */
  status?: string
}

function ActionIconButton({
  label,
  onClick,
  children,
}: {
  label: string
  onClick: () => void
  children: ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={label}
          onClick={onClick}
          className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        >
          {children}
        </button>
      </TooltipTrigger>
      <TooltipContent side="bottom" className="text-xs">
        {label}
      </TooltipContent>
    </Tooltip>
  )
}

export function ChatTranscript({
  messages,
  showWaiting = false,
  explainability,
  contextExplanation,
  contextSources,
  dialogueMode,
  executionResult,
  pendingTask,
  confirmExecuting = false,
  onConfirmExecution,
  onRejectExecution,
  onModifyExecution,
  canApprove = false,
  onEditResend,
  conversationId,
  onRegenerate,
  onCopyText,
  onCopyLink,
  onSaveQuestion,
  // Prefer an explicit surface label; fall back to the default persona name so
  // uppercase chrome never paints a bare GRAVITRE when a caller forgets the prop.
  assistantLabel = "Friendly Assistant",
  waitingLabel,
  isStreaming = false,
  agentStatusLabel,
  canContinueAfterStop = false,
  onContinueAfterStop,
  status,
}: ChatTranscriptProps) {
  const sendFailure = useAiSendFailure()
  // Which assistant message is currently being read aloud, so that message's
  // avatar can switch to the speaking waveform. Only one can speak at a time.
  const [speakingMessageId, setSpeakingMessageId] = useState<string | null>(null)
  const handleSpeakingChange = useCallback((messageId: string, isSpeaking: boolean) => {
    setSpeakingMessageId((current) => (isSpeaking ? messageId : current === messageId ? null : current))
  }, [])

  const resolvedWaiting = (() => {
    const cleaned = sanitizeUserActivityLabel(
      agentStatusLabel || waitingLabel || SAFE_STATUS_FALLBACK,
    )
    if (/\bis thinking\b/i.test(cleaned) || /^(thinking|searching|executing)[.…]*$/i.test(cleaned.trim())) {
      return SAFE_STATUS_FALLBACK
    }
    return cleaned
  })()
  const lastAssistantId = [...messages].reverse().find((row) => row.role === "assistant")?.id
  const lastMessage = messages[messages.length - 1]
  const lastAssistantEmpty =
    lastMessage?.role === "assistant" && !uiMessageText(lastMessage).trim()
  const showAgentWorking =
    showWaiting || (isStreaming && (lastMessage?.role === "user" || lastAssistantEmpty))
  const visible = messages
    .map((message, index) => ({ message, index }))
    .filter(({ message }) => {
      const isUser = message.role === "user"
      const text = uiMessageText(message)
      const toolInvocations = !isUser
        ? extractToolInvocations(message, isStreaming && message.id === lastAssistantId).filter((inv) => {
            if (inv.state === "result" && isInternalToolGateResult(inv.result)) return false
            // In-flight tool calls stay in the agent bubble status — not as chips.
            if (
              isStreaming &&
              message.id === lastAssistantId &&
              inv.state === "call"
            ) {
              return false
            }
            return true
          })
        : []
      if (isUser && !text.trim()) return false
      if (!isUser && !text.trim() && toolInvocations.length === 0) return false
      return true
    })
  const visibleMessages = visible.map((row) => row.message)
  const failedTurn = status === "error" && !isStreaming && !showAgentWorking && executionResult?.success !== false
  const failedTurnInline = failedTurn && lastMessage?.role === "assistant" && lastMessage.id === lastAssistantId
  const failedTurnCard = failedTurn ? (
    <div className="gvc-alert" role="alert" data-gvc-failed-turn-card="">
      <span className="gvc-alert-icon" aria-hidden>
        <AlertCircle className="h-3.5 w-3.5" />
      </span>
      <div className="min-w-0">
        <p className="gvc-alert-title">This reply didn’t finish</p>
        <p className="gvc-alert-body">
          {sendFailure?.reason?.trim() || "The connection ended before Gravitre finished answering."}{" "}
          Nothing was changed in your connected systems.
        </p>
        {lastAssistantId && onRegenerate ? (
          <div className="gvc-alert-actions">
            <button
              type="button"
              className="gvc-btn"
              data-variant="primary"
              onClick={() => onRegenerate(lastAssistantId)}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden />
              Try again
            </button>
          </div>
        ) : null}
      </div>
    </div>
  ) : null

  return (
    <TooltipProvider delayDuration={200}>
      <div className="mx-auto flex w-full max-w-[760px] flex-col gap-7 px-2 py-4" data-gvc-thread="">
        {visible.map(({ message, index: sourceIndex }, visibleIndex) => {
          const isUser = message.role === "user"
          const text = uiMessageText(message)
          const isLastAssistant = message.id === lastAssistantId
          const isStreamingAssistant =
            isStreaming && isLastAssistant && message.role === "assistant"
          const toolInvocations = !isUser
            ? extractToolInvocations(message, isStreamingAssistant).filter((inv) => {
                if (inv.state === "result" && isInternalToolGateResult(inv.result)) return false
                if (isStreamingAssistant && inv.state === "call") return false
                return true
              })
            : []
          const displayText = isUser
            ? text
            : looksLikeToolJson(text) && toolInvocations.length > 0
              ? ""
              : polishAssistantText(text)
          const showInlineStatus =
            isStreamingAssistant && !displayText.trim() && toolInvocations.length === 0
          const showModeChip = shouldShowDialogueModeChip({
            isLastAssistant,
            dialogueMode,
            turnInFlight: isStreamingAssistant || (showAgentWorking && isLastAssistant),
            showInlineStatus,
          })
          const createdAt = messageCreatedAt(message)
          const showRelative = shouldShowClusterTimestamp(visibleMessages, visibleIndex)
          const showDay = shouldShowDayDivider(visibleMessages, visibleIndex)
          const dayLabel = createdAt ? formatMessageDayDivider(createdAt) : null
          const exactTitle = createdAt ? formatMessageExactTime(createdAt) : undefined
          const relativeLabel = createdAt ? formatMessageRelativeTime(createdAt) : null

          return (
            <div key={message.id || `msg-${sourceIndex}`} className="contents">
            {showDay && dayLabel ? (
              <div className="gvc-day" role="separator" aria-label={dayLabel}>
                <span>{dayLabel}</span>
              </div>
            ) : null}
            <motion.div
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.18 }}
              id={`msg-${message.id}`}
              data-message-id={message.id}
              className={cn(
                "group/msg flex gap-3",
                isUser ? "flex-row-reverse" : "flex-row",
              )}
            >
              {/* User turns carry no avatar: "You" already names the author, and a
                  second colored disc competed with the assistant mark. */}
              {isUser ? null : (
                <GravitreChatAvatar
                  state={
                    speakingMessageId === message.id
                      ? "speaking"
                      : isStreamingAssistant ||
                          toolInvocations.some((invocation) => invocation.state === "call" && !invocation.stopped)
                        ? "searching"
                        : showAgentWorking && isLastAssistant
                          ? "thinking"
                          : "idle"
                  }
                  title={resolvedWaiting}
                  className="gvc-avatar-slot h-8 w-8"
                />
              )}

              <div
                className={cn(
                  "flex min-w-0 max-w-[min(720px,90%)] flex-col",
                  isUser ? "items-end" : "items-start",
                )}
              >
                <div
                  className={cn(
                    "mb-1.5 flex items-baseline gap-2 px-0.5",
                    isUser ? "flex-row-reverse" : "flex-row",
                  )}
                >
                  <p className="gvc-author">{isUser ? "You" : assistantLabel}</p>
                  {createdAt ? (
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <time
                          dateTime={createdAt}
                          title={exactTitle}
                          className={cn(
                            "gvc-time cursor-default",
                            !showRelative && "sr-only",
                          )}
                        >
                          {showRelative ? relativeLabel : exactTitle}
                        </time>
                      </TooltipTrigger>
                      <TooltipContent side="top" className="text-xs font-normal tabular-nums">
                        {exactTitle}
                      </TooltipContent>
                    </Tooltip>
                  ) : null}
                </div>
                <div
                  className={cn(
                    CHAT_BUBBLE_BASE_CLASS,
                    isUser ? "gvc-user-bubble" : CHAT_ASSISTANT_BUBBLE_CLASS,
                  )}
                  title={exactTitle}
                >
                  {isUser ? (
                    <p className="whitespace-pre-wrap">{text}</p>
                  ) : (
                    <div className={CHAT_PROSE_CLASS}>
                      {toolInvocations.length > 0 ? (
                        <ToolExecutionGroup invocations={toolInvocations} />
                      ) : null}
                      {showInlineStatus ? (
                        <ThinkingRow label={resolvedWaiting} active className="mb-2" />
                      ) : null}
                      {showModeChip ? (
                        <DialogueModeChip mode={dialogueMode} className="mb-2" />
                      ) : null}
                      {displayText.trim() ? (
                        dialogueMode === "clarify" && isLastAssistant ? (
                          <ClarificationMessage>
                            <AssistantMarkdown>{displayText}</AssistantMarkdown>
                          </ClarificationMessage>
                        ) : (
                          <AssistantMarkdown>{displayText}</AssistantMarkdown>
                        )
                      ) : null}
                      {isInterruptedReply(message) && displayText.trim() ? (
                        <p className="mt-1 text-xs text-muted-foreground" data-interrupted-reply>
                          {INTERRUPTED_REPLY_NOTE}
                        </p>
                      ) : null}
                      {/* A turn that produced nothing has no sources to show. */}
                      {displayText.trim() || toolInvocations.some((inv) => inv.state === "result") ? (
                        <AssistantSourceLinks
                          invocations={toolInvocations}
                          contextSources={isLastAssistant ? contextSources : null}
                        />
                      ) : null}
                      {isLastAssistant ? (
                        <>
                          <ChatExecutionPanel
                            dialogueMode={dialogueMode}
                            executionResult={executionResult}
                            pendingTask={pendingTask}
                            confirming={confirmExecuting}
                            onConfirm={onConfirmExecution}
                            onReject={onRejectExecution}
                            onModify={onModifyExecution}
                            canApprove={canApprove}
                            answerText={displayText}
                          />
                          <ExplainabilityPanel
                            explanation={explainability}
                            contextExplanation={contextExplanation}
                            contextSources={contextSources}
                            toolInvocations={toolInvocations}
                          />
                        </>
                      ) : null}
                    </div>
                  )}
                </div>

                {!isUser && isLastAssistant && failedTurnInline ? (
                  <div className="mt-3 w-full">{failedTurnCard}</div>
                ) : null}

                <div className={cn(CHAT_ACTION_RAIL_CLASS, isUser && "flex-row-reverse")}>
                  {!isUser && displayText.trim() ? (
                    <ReadAloudButton
                      messageId={message.id}
                      text={displayText}
                      compact
                      onSpeakingChange={handleSpeakingChange}
                    />
                  ) : null}
                  {text.trim() && onCopyText ? (
                    <ActionIconButton label="Copy text" onClick={() => onCopyText(text)}>
                      <Copy className="h-3.5 w-3.5" />
                    </ActionIconButton>
                  ) : null}
                  {!isUser && isLastAssistant && onRegenerate ? (
                    <ActionIconButton
                      label="Regenerate"
                      onClick={() => onRegenerate(message.id)}
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                    </ActionIconButton>
                  ) : null}
                  {conversationId && onCopyLink ? (
                    <ActionIconButton
                      label="Copy link"
                      onClick={() => onCopyLink(message.id)}
                    >
                      <Link2 className="h-3.5 w-3.5" />
                    </ActionIconButton>
                  ) : null}
                  {isUser && text.trim() && onSaveQuestion ? (
                    <ActionIconButton
                      label="Save question"
                      onClick={() => onSaveQuestion(message.id, text)}
                    >
                      <BookmarkPlus className="h-3.5 w-3.5" />
                    </ActionIconButton>
                  ) : null}
                  {isUser && onEditResend && text.trim() ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="h-7 px-2 text-[11px] text-muted-foreground"
                      onClick={() => onEditResend(message.id, text)}
                    >
                      <Pencil className="mr-1 h-3 w-3" />
                      Edit & resend
                    </Button>
                  ) : null}
                </div>
              </div>
            </motion.div>
            </div>
          )
        })}

        {failedTurn && !failedTurnInline ? (
          <div className="flex gap-3 pl-11" data-gvc-failed-turn="">
            {failedTurnCard}
          </div>
        ) : null}

        {canContinueAfterStop && onContinueAfterStop && !isStreaming ? (
          <div className="flex justify-start pl-11">
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-7 px-2 text-[11px]"
              onClick={onContinueAfterStop}
            >
              Continue
            </Button>
          </div>
        ) : null}

        {showAgentWorking && !visible.some(({ message }) => message.id === lastMessage?.id && message.role === "assistant" && isStreaming) ? (
          <div className="flex gap-3">
            <GravitreChatAvatar state="thinking" title={resolvedWaiting} className="gvc-avatar-slot h-8 w-8" />
            <div className="flex min-w-0 max-w-[min(720px,90%)] flex-col items-start">
              <p className="gvc-author mb-1.5 px-0.5">{assistantLabel}</p>
              <div className="gvc-waiting">
                <i aria-hidden />
                {resolvedWaiting}
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </TooltipProvider>
  )
}
