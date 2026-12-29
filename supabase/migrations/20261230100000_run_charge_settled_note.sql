-- What a platform admin decided about a run charge only a person can settle (M3-07). It is kept with the decision: the
-- workspace's audit log is best-effort, and the customer can read it. Nobody but the backend can read this table.
--
-- Apply after 20261229150000 and before the backend that writes it. Expand-only. To undo: drop the column.
ALTER TABLE public.run_charge_reversals ADD COLUMN IF NOT EXISTS settled_note text;
GRANT UPDATE (settled_note) ON public.run_charge_reversals TO service_role;
