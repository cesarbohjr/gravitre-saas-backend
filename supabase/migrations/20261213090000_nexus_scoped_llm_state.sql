-- Nexus scoped learner state: the read contract for nexus_scoped_llm_reader.
--
-- Read-only storage. This migration adds no writer: credit into this table
-- belongs with the durable Nexus credit record, which is a separate design.
-- With no rows the reader returns its policy baseline, ModelSelector issues no
-- PlannerDecision, and the goal reviewer skips with no_scoped_decision.
--
-- Exposure: no client role has table privileges. Only service_role may
-- EXECUTE the definer reader, and the reader returns rows only for the exact
-- (org, environment id, environment name) triple that exists in
-- public.environments, for one consumer, policy version and segment.

CREATE TABLE IF NOT EXISTS public.nexus_scoped_llm_state (
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  environment_id uuid NOT NULL REFERENCES public.environments(id) ON DELETE CASCADE,
  environment text NOT NULL,
  consumer text NOT NULL,
  policy_version text NOT NULL,
  segment_key text NOT NULL,
  strategy_key text NOT NULL,
  wins integer NOT NULL DEFAULT 0,
  losses integer NOT NULL DEFAULT 0,
  weight double precision NOT NULL DEFAULT 1.0,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (org_id, environment_id, environment, consumer, policy_version, segment_key, strategy_key),
  CONSTRAINT nexus_scoped_llm_state_consumer CHECK (consumer = 'model-selector'),
  CONSTRAINT nexus_scoped_llm_state_tier CHECK (strategy_key IN ('llm:fast', 'llm:standard', 'llm:reasoning')),
  CONSTRAINT nexus_scoped_llm_state_text CHECK (
    environment <> '' AND environment = btrim(environment)
    AND policy_version <> '' AND policy_version = btrim(policy_version)
    AND segment_key <> '' AND segment_key = btrim(segment_key)
  ),
  CONSTRAINT nexus_scoped_llm_state_counts CHECK (
    wins BETWEEN 0 AND 5000 AND losses BETWEEN 0 AND 5000 AND wins + losses <= 5000
  ),
  CONSTRAINT nexus_scoped_llm_state_weight CHECK (weight >= 0.5 AND weight <= 2)
);

CREATE INDEX IF NOT EXISTS idx_nexus_scoped_llm_state_environment
  ON public.nexus_scoped_llm_state (environment_id);

ALTER TABLE public.nexus_scoped_llm_state ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_scoped_llm_state FROM PUBLIC, anon, authenticated, service_role;

CREATE OR REPLACE FUNCTION public.read_nexus_scoped_llm_state(
  p_org_id uuid,
  p_environment_id uuid,
  p_environment text,
  p_consumer text,
  p_policy_version text,
  p_segment_key text
)
RETURNS TABLE (strategy_key text, wins integer, losses integer, weight double precision)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
  SELECT s.strategy_key, s.wins, s.losses, s.weight
  FROM public.nexus_scoped_llm_state s
  JOIN public.environments e
    ON e.id = s.environment_id AND e.org_id = s.org_id AND e.name = s.environment
  WHERE auth.role() = 'service_role'
    AND s.org_id = p_org_id
    AND s.environment_id = p_environment_id
    AND s.environment = p_environment
    AND s.consumer = p_consumer
    AND s.policy_version = p_policy_version
    AND s.segment_key = p_segment_key
  ORDER BY s.strategy_key
  LIMIT 3
$$;

REVOKE ALL ON FUNCTION public.read_nexus_scoped_llm_state(uuid, uuid, text, text, text, text)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.read_nexus_scoped_llm_state(uuid, uuid, text, text, text, text)
  TO service_role;

COMMENT ON TABLE public.nexus_scoped_llm_state IS
  'Nexus scoped learner state. Read only through read_nexus_scoped_llm_state; no writer is defined yet.';
