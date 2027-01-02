"use client"

/**
 * Agent Elements–inspired QuestionTool chrome (ADAPT).
 * Wraps existing clarify copy — no new dialogue capability; suggestions only when provided.
 */

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"

export function ClarificationMessage({
  text,
  children,
  suggestions,
  onSelectSuggestion,
  className,
}: {
  text?: string
  children?: React.ReactNode
  suggestions?: string[]
  onSelectSuggestion?: (value: string) => void
  className?: string
}) {
  return (
    <div className={cn("space-y-3", className)}>
      {/* A question from Gravitre reads like any answer. Only a screen reader needs to be told. */}
      <div>
        <span className="sr-only">Gravitre needs one more detail</span>
        {children ? children : text ? <p>{text}</p> : null}
      </div>
      {suggestions && suggestions.length > 0 && onSelectSuggestion ? (
        <div className="flex flex-wrap gap-2">
          {suggestions.slice(0, 3).map((suggestion) => (
            <Button
              key={suggestion}
              type="button"
              variant="outline"
              size="sm"
              className={cn(
                "h-8 rounded-[var(--np-radius-md)] text-xs",
                "border-divide hover:border-[color:var(--g-brand-border)] hover:bg-[color:var(--g-brand-soft)]",
              )}
              onClick={() => onSelectSuggestion(suggestion)}
            >
              {suggestion}
            </Button>
          ))}
        </div>
      ) : null}
    </div>
  )
}
