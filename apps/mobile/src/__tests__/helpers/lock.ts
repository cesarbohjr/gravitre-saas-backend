import type { ConfirmApprove } from "../../lib/approval-lock"

/** For tests about something other than the lock: the person unlocks every time. */
export const allowApprove: ConfirmApprove = async () => ({ ok: true })
