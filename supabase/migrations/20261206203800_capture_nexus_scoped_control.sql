-- Exact synthetic-only control snapshot. No writes, historical backdating,
-- or production ingress. The existing reader still owns scope and row eligibility.
CREATE OR REPLACE FUNCTION public.capture_nexus_scoped_llm_control(
  p_org_id uuid,p_environment_id uuid,p_policy_version text,p_segment_key text
) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
 SELECT jsonb_build_object(
    'org_id',e.org_id,'environment_id',e.id,'policy_version',p_policy_version,'segment_key',p_segment_key,
    'captured_at',statement_timestamp(),'rows',public.read_nexus_scoped_llm_state(
         e.org_id,e.id,e.name,'model-selector',p_policy_version,p_segment_key))
   FROM public.environments e
  WHERE auth.role()='service_role' AND e.org_id=p_org_id AND e.id=p_environment_id
    AND e.name COLLATE "C"='synthetic' AND e.is_active IS TRUE
    AND length(p_policy_version) BETWEEN 1 AND 128 AND length(p_segment_key) BETWEEN 1 AND 128;
$$;
REVOKE ALL ON FUNCTION public.capture_nexus_scoped_llm_control(uuid,uuid,text,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.capture_nexus_scoped_llm_control(uuid,uuid,text,text) TO service_role;
