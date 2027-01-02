import { ApiError, StreamError } from "./api"
import { approvalOutcomeUnknown, errorText } from "./receipt"

/** No answer came back: the message may have reached Gravitre, and may have started work. */
export const ASK_UNCONFIRMED =
  "The answer didn't come through, and Gravitre may still have received your message. Check this conversation and Approvals before asking again."

/**
 * What to say when a question failed, and whether asking again is safe to offer. It is offered only when Gravitre
 * turned the question down, or stopped before doing any step. After anything else, asking twice could do work twice.
 */
export function askFailure(err: unknown, stepsRan: boolean, fallback: string): { title: string; message: string; again: boolean } {
  if (err instanceof StreamError) {
    const again = !stepsRan
    return { title: "This didn’t finish.", message: again ? err.message : `${err.message.replace(/[.\s]*$/, ".")} Check this conversation and Approvals before asking again.`, again }
  }
  // A 503 carries Core's own reason, such as being busy, which is worth reading.
  if (err instanceof ApiError && err.status === 503) return { title: "Not confirmed.", message: `${err.message.replace(/[.\s]*$/, ".")} Check this conversation and Approvals before asking again.`, again: false }
  if (approvalOutcomeUnknown(err)) return { title: "Not confirmed.", message: ASK_UNCONFIRMED, again: false }
  return { title: "This wasn’t sent.", message: errorText(err, fallback), again: !(err instanceof ApiError && err.status === 403) }
}
