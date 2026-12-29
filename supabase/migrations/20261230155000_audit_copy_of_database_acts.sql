-- DEC-008: seven acts on a Goal are recorded by the database function that does them, and a waived Nexus review by the code that
-- waives it, in audit_events only. The Audit page and its export read audit_logs, so a person never saw them there. The application
-- writes other acts to both, and those must not be copied a second time: hence the list. Not copied on purpose: voice.acoustic.*,
-- unvalidated signals from a person's voice. backend/tests/db/test_audit_copy_of_database_acts_pg.py keeps the list complete.
-- Rollback: DROP TRIGGER copy_database_act_to_audit_logs ON public.audit_events, then its function. Older backends work with it as it is.
CREATE OR REPLACE FUNCTION public.copy_database_act_to_audit_logs()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
BEGIN
  INSERT INTO public.audit_logs (id, org_id, action, actor_id, resource_type, resource_id, details, created_at)
  VALUES (NEW.id, NEW.org_id, NEW.action, NEW.actor_id, NEW.resource_type, NEW.resource_id, coalesce(NEW.metadata, '{}'::jsonb), NEW.created_at);
  RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.copy_database_act_to_audit_logs() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS copy_database_act_to_audit_logs ON public.audit_events;
CREATE TRIGGER copy_database_act_to_audit_logs AFTER INSERT ON public.audit_events FOR EACH ROW
WHEN (NEW.action IN ('goal.promoted', 'goal.inputs_confirmed', 'goal.research_target_confirmed', 'goal.research_refresh',
                     'goal.in_run_target_settled', 'objective.unstarted_alternative_superseded', 'objective.nexus_review.not_applicable')
      -- The application records this one too, on its own path. Only the database's carries the evidence it was given for.
      OR (NEW.action = 'objective.continuation_consented' AND NEW.metadata ? 'targetEvidenceFingerprint'))
EXECUTE FUNCTION public.copy_database_act_to_audit_logs();
