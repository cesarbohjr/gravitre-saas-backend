-- A Stripe event counts as done only once it was processed (M3-07). Before, the row written when work began already meant
-- "done", so an event the server was stopped in the middle of was skipped when Stripe sent it again.
--
-- claim_id is set while a server works on the event and cleared when it is done. Rows written before this, or by a backend
-- that doesn't know the column, have none and count as done, as they did.
--
-- Apply before the backend that uses it. Expand-only. To undo: drop the column (events under way then count as done).
ALTER TABLE public.stripe_webhook_events ADD COLUMN IF NOT EXISTS claim_id uuid;
COMMENT ON COLUMN public.stripe_webhook_events.claim_id IS 'Set while a server is processing the event; NULL once it is done.';
