-- Forward intake of the scoped reader from 26d0c76 (original SQL blob 396098b).
-- No historical migration is edited and no evidence is seeded or backfilled.
-- Dark, read-only projection contract. No producer, public ingress, backfill,
-- unscoped fallback, or activation. Scoping by immutable environment ID also
-- prevents old evidence returning when an environment name is reused.
CREATE TABLE public.nexus_scoped_llm_state (
  environment_id uuid NOT NULL REFERENCES public.environments(id) ON DELETE CASCADE,
  consumer text COLLATE "C" NOT NULL CHECK (consumer='model-selector'),
  policy_version text COLLATE "C" NOT NULL CHECK (policy_version<>'' AND policy_version=btrim(policy_version)),
  segment_key text COLLATE "C" NOT NULL CHECK (segment_key<>'' AND segment_key=btrim(segment_key)),
  strategy_key text COLLATE "C" NOT NULL CHECK (strategy_key IN ('llm:fast','llm:standard','llm:reasoning')),
  wins integer NOT NULL CHECK (wins BETWEEN 0 AND 5000),
  losses integer NOT NULL CHECK (losses BETWEEN 0 AND 5000),
  weight numeric NOT NULL CHECK (weight BETWEEN 0.5 AND 2),
  valid_until timestamptz NOT NULL,
  PRIMARY KEY (environment_id,consumer,policy_version,segment_key,strategy_key),
  CHECK (wins + losses <= 5000)
);
ALTER TABLE public.nexus_scoped_llm_state ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_scoped_llm_state FROM PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.read_nexus_scoped_llm_state(
  p_org_id uuid, p_environment_id uuid, p_environment text, p_consumer text,
  p_policy_version text, p_segment_key text
) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
  SELECT COALESCE(jsonb_agg(jsonb_build_object(
    'strategy_key',s.strategy_key,'wins',s.wins,'losses',s.losses,'weight',s.weight
  ) ORDER BY s.strategy_key),'[]'::jsonb)
  FROM public.environments e
  JOIN public.nexus_scoped_llm_state s ON s.environment_id=e.id
  WHERE auth.role()='service_role' AND e.org_id=p_org_id AND e.id=p_environment_id
    AND e.name COLLATE "C" = p_environment AND e.is_active IS TRUE
    AND s.consumer=p_consumer AND s.policy_version=p_policy_version AND s.segment_key=p_segment_key
    AND s.valid_until > statement_timestamp()
$$;
REVOKE ALL ON FUNCTION public.read_nexus_scoped_llm_state(uuid,uuid,text,text,text,text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.read_nexus_scoped_llm_state(uuid,uuid,text,text,text,text) TO service_role;

NOTIFY pgrst, 'reload schema';
