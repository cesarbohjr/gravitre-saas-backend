"use client"

import { type ReactNode } from "react"
import { INTERRUPTED_REPLY_NOTE, isInterruptedReply } from "@/lib/interrupted-reply"
import { AssistantMarkdown } from "@/components/gravitre/assistant/assistant-markdown"
import { motion } from "framer-motion"
import { ArrowRight, BookmarkPlus, Copy, Link2, Pencil, RefreshCw, ThumbsUp } from "lucide-react"
import type { UIMessage } from "ai"
import { cn } from "@/lib/utils"
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { polishAssistantText } from "@/lib/plain-english"
import { AssistantSourceLinks } from "@/components/gravitre/assistant/assistant-source-links"
import { isApprovalPanelVisible } from "@/lib/gravitre-ai-runtime-state"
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
import { looksLikeToolJson, moreIsComing, uiMessageText } from "@/lib/chat-messages"
import {
  formatMessageDayDivider,
  formatMessageExactTime,
  formatMessageRelativeTime,
  messageCreatedAt,
  shouldShowClusterTimestamp,
  shouldShowDayDivider,
} from "@/lib/chat-message-time"
import { ReadAloudButton } from "@/components/gravitre/assistant/read-aloud-button"
import { LiveVoiceTurnRow } from "@/components/gravitre/assistant/live-voice-turn"

function extractToolInvocations(message: UIMessage): ToolInvocation[] {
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
    })
  }
  return invocations
}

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
  /** Who is answering. Read by a screen reader; the design shows no name rows. */
  assistantLabel?: string
  waitingLabel?: string
  isStreaming?: boolean
  agentStatusLabel?: string
  canContinueAfterStop?: boolean
  onContinueAfterStop?: () => void
  /** Questions the answer stream suggested next. Under the last answer only. */
  followUps?: string[] | null
  onFollowUp?: (text: string) => void
  /** Given only when the last answer can be told apart on the server, so the mark goes to the right one. */
  onGoodAnswer?: () => void
  goodAnswer?: "idle" | "sent"
}

function ActionIconButton({
  label,
  onClick,
  pressed,
  children,
}: {
  label: string
  onClick: () => void
  pressed?: boolean
  children: ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={label}
          onClick={onClick}
          aria-pressed={pressed}
          disabled={pressed}
          className="gc-ico"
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
  followUps,
  onFollowUp,
  onGoodAnswer,
  goodAnswer = "idle",
}: ChatTranscriptProps) {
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
        ? extractToolInvocations(message).filter((inv) => {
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

  return (
    <TooltipProvider delayDuration={200}>
      <div className="gc-col gc-thread">
        {visible.map(({ message, index: sourceIndex }, visibleIndex) => {
          const isUser = message.role === "user"
          const text = uiMessageText(message)
          const isLastAssistant = message.id === lastAssistantId
          const isStreamingAssistant =
            isStreaming && isLastAssistant && message.role === "assistant"
          const toolInvocations = !isUser
            ? extractToolInvocations(message).filter((inv) => {
                if (inv.state === "result" && isInternalToolGateResult(inv.result)) return false
                if (isStreamingAssistant && inv.state === "call") return false
                return true
              })
            : []
          const displayText = isUser
            ? text
            : looksLikeToolJson(text) && toolInvocations.length > 0
              ? ""
              : polishAssistantText(text, { markdown: true })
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
          const timeLabel = createdAt ? (
            <time dateTime={createdAt} title={exactTitle} className={cn("gc-note mt-0 px-1 tabular-nums", !showRelative && "sr-only")}>
              {showRelative ? formatMessageRelativeTime(createdAt) : exactTitle}
            </time>
          ) : null

          return (
            // By place, not by id: a message gets another id when its saved copy is loaded, seconds after the answer, and what
            // somebody had opened under it would close.
            <div key={`${conversationId ?? ""}:${sourceIndex}`} className="contents">
            {showDay && dayLabel ? <p className="gc-day">{dayLabel}</p> : null}
            <motion.div
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.18 }}
              id={`msg-${message.id}`}
              data-message-id={message.id}
              data-role={message.role}
              className="gc-turn"
            >
              <span className="sr-only">{isUser ? "You said" : `${assistantLabel} answered`}</span>
              {isUser ? (
                <>
                  <div className="gc-u" title={exactTitle}>
                    <p className="whitespace-pre-wrap">{text}</p>
                  </div>
                  <div className="gc-rail">
                    {timeLabel}
                    {onEditResend ? (
                      <ActionIconButton label="Edit & resend" onClick={() => onEditResend(message.id, text)}>
                        <Pencil aria-hidden />
                      </ActionIconButton>
                    ) : null}
                    {onCopyText ? (
                      <ActionIconButton label="Copy text" onClick={() => onCopyText(text)}>
                        <Copy aria-hidden />
                      </ActionIconButton>
                    ) : null}
                    {conversationId && onCopyLink ? (
                      <ActionIconButton label="Copy link" onClick={() => onCopyLink(message.id)}>
                        <Link2 aria-hidden />
                      </ActionIconButton>
                    ) : null}
                    {onSaveQuestion ? (
                      <ActionIconButton label="Save question" onClick={() => onSaveQuestion(message.id, text)}>
                        <BookmarkPlus aria-hidden />
                      </ActionIconButton>
                    ) : null}
                  </div>
                </>
              ) : (
                <div className="gc-a">
                  <div>
                    <ToolExecutionGroup
                      invocations={toolInvocations}
                      current={isStreamingAssistant && !displayText.trim() ? resolvedWaiting : undefined}
                      waitingForApproval={
                        isLastAssistant && !isStreamingAssistant && dialogueMode === "confirm" && Boolean(pendingTask?.type)
                      }
                    />
                    {showInlineStatus ? <ThinkingRow label={resolvedWaiting} active /> : null}
                    {showModeChip && !isApprovalPanelVisible({ dialogueMode, pendingTask }) ? <DialogueModeChip mode={dialogueMode} className="mb-2" /> : null}
                    {displayText.trim() ? (
                      dialogueMode === "clarify" && isLastAssistant ? (
                        <ClarificationMessage>
                          <AssistantMarkdown>{displayText}</AssistantMarkdown>
                        </ClarificationMessage>
                      ) : (
                        <AssistantMarkdown>{displayText}</AssistantMarkdown>
                      )
                    ) : null}
                    {isStreamingAssistant && displayText.trim() && moreIsComing(message) ? (
                      <ThinkingRow label={resolvedWaiting} active className="mt-2" />
                    ) : null}
                    {isInterruptedReply(message) && displayText.trim() ? (
                      <p className="gc-note" data-interrupted-reply>
                        {INTERRUPTED_REPLY_NOTE}
                      </p>
                    ) : null}
                    {isLastAssistant ? (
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
                    ) : null}
                  </div>
                  {isStreamingAssistant ? null : (
                    <div className="gc-meta">
                      <AssistantSourceLinks
                        invocations={toolInvocations}
                        contextSources={isLastAssistant ? contextSources : null}
                      />
                      {text.trim() && onCopyText ? (
                        <ActionIconButton label="Copy text" onClick={() => onCopyText(text)}>
                          <Copy aria-hidden />
                        </ActionIconButton>
                      ) : null}
                      {isLastAssistant && onRegenerate ? (
                        <ActionIconButton label="Regenerate" onClick={() => onRegenerate(message.id)}>
                          <RefreshCw aria-hidden />
                        </ActionIconButton>
                      ) : null}
                      {displayText.trim() ? (
                        <ReadAloudButton messageId={message.id} text={displayText} compact className="gc-ico" />
                      ) : null}
                      {isLastAssistant && onGoodAnswer ? (
                        <ActionIconButton
                          label={goodAnswer === "sent" ? "Marked as a good answer" : "Good answer"}
                          onClick={onGoodAnswer}
                          pressed={goodAnswer === "sent"}
                        >
                          <ThumbsUp aria-hidden />
                        </ActionIconButton>
                      ) : null}
                      {conversationId && onCopyLink ? (
                        <ActionIconButton label="Copy link" onClick={() => onCopyLink(message.id)}>
                          <Link2 aria-hidden />
                        </ActionIconButton>
                      ) : null}
                      {isLastAssistant ? (
                        <ExplainabilityPanel
                          explanation={explainability}
                          contextExplanation={contextExplanation}
                          contextSources={contextSources}
                          toolInvocations={toolInvocations}
                        />
                      ) : null}
                      {timeLabel}
                    </div>
                  )}
                  {isLastAssistant && !isStreamingAssistant ? (
                    <>
                      {followUps?.length && onFollowUp && !pendingTask?.type ? (
                        <div className="gc-follow" role="group" aria-label="Ask next">
                          {followUps.slice(0, 3).map((question) => (
                            <button key={question} type="button" onClick={() => onFollowUp(question)}>
                              <ArrowRight aria-hidden />
                              <span>{question}</span>
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </>
                  ) : null}
                </div>
              )}
            </motion.div>
            </div>
          )
        })}

        {canContinueAfterStop && onContinueAfterStop && !isStreaming ? (
          <div>
            <button type="button" className="gc-btn" onClick={onContinueAfterStop}>
              Continue
            </button>
          </div>
        ) : null}

        {showAgentWorking && !visible.some(({ message }) => message.id === lastMessage?.id && message.role === "assistant" && isStreaming) ? (
          <ThinkingRow label={resolvedWaiting} active />
        ) : null}
        <LiveVoiceTurnRow conversationId={conversationId} assistantLabel={assistantLabel} />
      </div>
    </TooltipProvider>
  )
}
