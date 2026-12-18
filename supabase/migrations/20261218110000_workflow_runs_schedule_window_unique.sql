-- Nexus N4 gap 5: at most one scheduled run per (schedule, fire window).
--
-- REVIEW-ONLY. Do not apply to a managed database without explicit human approval through the
-- migration governance runbook.
--
-- dispatch_single_schedule checks for an existing run for the window, then inserts one. Two
-- dispatchers (two workers, or a retry overlapping a slow first attempt) can both pass the check
-- and both insert. This partial unique index makes the second insert fail; the app treats that
-- failure as the same idempotent skip it already returns when the check finds the run.
--
-- Rollout:
--   1. Before applying, check for existing duplicates (the index cannot be built over them):
--        SELECT org_id, schedule_id, parameters->>'schedule_window' AS window_key, count(*)
--          FROM public.workflow_runs
--         WHERE trigger_type = 'schedule' AND schedule_id IS NOT NULL
--           AND parameters ? 'schedule_window'
--         GROUP BY 1, 2, 3 HAVING count(*) > 1;
--      If any row comes back, stop and resolve the duplicates by hand; the DO block below
--      refuses to continue rather than delete run history.
--   2. Apply. CREATE UNIQUE INDEX takes a SHARE lock on workflow_runs while it builds: inserts
--      wait for the build. Apply in a quiet window.
--   3. The app change can deploy before or after: before the index exists, the extra duplicate
--      handling never fires.
-- Rollback: DROP INDEX IF EXISTS public.workflow_runs_schedule_window_uidx;

DO $$
DECLARE
    duplicate_windows integer;
BEGIN
    SELECT count(*) INTO duplicate_windows FROM (
        SELECT 1
          FROM public.workflow_runs
         WHERE trigger_type = 'schedule' AND schedule_id IS NOT NULL
           AND parameters ? 'schedule_window'
         GROUP BY org_id, schedule_id, parameters->>'schedule_window'
        HAVING count(*) > 1
    ) d;
    IF duplicate_windows > 0 THEN
        RAISE EXCEPTION 'workflow_runs has % duplicated schedule windows; resolve them before adding workflow_runs_schedule_window_uidx', duplicate_windows;
    END IF;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS workflow_runs_schedule_window_uidx
    ON public.workflow_runs (org_id, schedule_id, (parameters->>'schedule_window'))
    WHERE trigger_type = 'schedule' AND schedule_id IS NOT NULL AND parameters ? 'schedule_window';
