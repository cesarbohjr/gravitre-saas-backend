-- Core GVT-CORE-01: one ACTIONED outcome row per durable write receipt.
--
-- The ACTIONED bridge records a Play-bound run's consequential write once
-- for later independent measurement. For an Objective write bound to a
-- durable receipt (metadata.governed_receipt), a replayed bridge (worker
-- restart, repeated finalization) must reuse that row. The application
-- checks first; this partial unique index makes the rule hold under
-- concurrent bridges too. The application treats the conflict as "already
-- recorded".
--
-- Preflight (must return no rows before applying):
--   SELECT org_id, metadata->'governed_receipt'->>'receiptId', metadata->'governed_receipt'->>'action', count(*)
--     FROM public.intelligence_outcome_events
--    WHERE metadata->>'verification_state' = 'ACTIONED'
--      AND metadata->'governed_receipt'->>'receiptId' IS NOT NULL
--    GROUP BY 1, 2, 3 HAVING count(*) > 1;
--
-- Rollback: DROP INDEX IF EXISTS public.uq_intelligence_outcome_events_actioned_receipt;

CREATE UNIQUE INDEX IF NOT EXISTS uq_intelligence_outcome_events_actioned_receipt
  ON public.intelligence_outcome_events (
    org_id,
    (metadata -> 'governed_receipt' ->> 'receiptId'),
    (metadata -> 'governed_receipt' ->> 'action')
  )
  WHERE metadata ->> 'verification_state' = 'ACTIONED'
    AND metadata -> 'governed_receipt' ->> 'receiptId' IS NOT NULL;
