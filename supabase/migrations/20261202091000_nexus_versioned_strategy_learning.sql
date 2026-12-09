-- Atomic, service-only verified strategy learning. No existing state is rewritten.
CREATE TABLE public.nexus_strategy_learning_state (
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  segment_key text NOT NULL,
  strategy_key text NOT NULL,
  version bigint NOT NULL DEFAULT 0,
  weight numeric NOT NULL DEFAULT 1 CHECK (weight BETWEEN 0.5 AND 2),
  PRIMARY KEY (org_id, segment_key, strategy_key)
);
CREATE TABLE public.nexus_strategy_learning_history (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  segment_key text NOT NULL,
  strategy_key text NOT NULL,
  version bigint NOT NULL,
  source_key text NOT NULL,
  operation text NOT NULL CHECK (operation IN ('apply','rollback')),
  previous_weight numeric NOT NULL,
  next_weight numeric NOT NULL,
  reverses uuid REFERENCES public.nexus_strategy_learning_history(id),
  reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (org_id, source_key),
  UNIQUE (org_id, segment_key, strategy_key, version),
  UNIQUE (reverses)
);
ALTER TABLE public.nexus_strategy_learning_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.nexus_strategy_learning_history ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.nexus_strategy_learning_state, public.nexus_strategy_learning_history FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.nexus_strategy_learning_state, public.nexus_strategy_learning_history TO service_role;

CREATE FUNCTION public.nexus_apply_verified_strategy(
  p_org uuid, p_segment text, p_strategy text, p_source text, p_polarity text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  st public.nexus_strategy_learning_state%ROWTYPE;
  prior public.nexus_strategy_learning_history%ROWTYPE;
  next_weight numeric;
  hid uuid;
BEGIN
  IF p_org IS NULL OR coalesce(length(p_segment),0) = 0 OR coalesce(length(p_strategy),0) = 0
     OR coalesce(length(p_source),0) = 0 OR p_polarity IS NULL OR p_polarity NOT IN ('positive','negative') THEN
    RAISE EXCEPTION 'invalid learning input';
  END IF;
  -- Serialize source identity across strategy/segment changes as well as retries.
  PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(p_org::text || ':' || p_source, 0));
  SELECT * INTO prior FROM public.nexus_strategy_learning_history WHERE org_id=p_org AND source_key=p_source;
  IF FOUND THEN
    RETURN jsonb_build_object('status','duplicate','version',prior.version);
  END IF;
  INSERT INTO public.nexus_strategy_learning_state(org_id,segment_key,strategy_key)
    VALUES(p_org,p_segment,p_strategy) ON CONFLICT DO NOTHING;
  SELECT * INTO STRICT st FROM public.nexus_strategy_learning_state
    WHERE org_id=p_org AND segment_key=p_segment AND strategy_key=p_strategy FOR UPDATE;
  next_weight := greatest(0.5,least(2,st.weight + CASE WHEN p_polarity='positive' THEN 0.05 ELSE -0.05 END));
  INSERT INTO public.nexus_strategy_learning_history(org_id,segment_key,strategy_key,version,source_key,operation,previous_weight,next_weight)
    VALUES(p_org,p_segment,p_strategy,st.version+1,p_source,'apply',st.weight,next_weight) RETURNING id INTO hid;
  INSERT INTO public.strategy_performance_records(id,org_id,strategy_key,strategy_family,segment_key,outcome_polarity,metadata)
    VALUES(hid,p_org,p_strategy,'route',p_segment,CASE WHEN p_polarity='positive' THEN 'win' ELSE 'loss' END,
      jsonb_build_object('nexus_version',st.version+1,'source_key',p_source));
  UPDATE public.nexus_strategy_learning_state SET weight=next_weight,version=st.version+1
    WHERE org_id=p_org AND segment_key=p_segment AND strategy_key=p_strategy;
  RETURN jsonb_build_object('status','applied','version',st.version+1,'weight',next_weight,'history_id',hid);
END $$;

CREATE FUNCTION public.nexus_rollback_verified_strategy(
  p_org uuid, p_history uuid, p_expected_version bigint, p_reason text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  original public.nexus_strategy_learning_history%ROWTYPE;
  st public.nexus_strategy_learning_state%ROWTYPE;
BEGIN
  IF coalesce(length(trim(p_reason)),0)=0 THEN RAISE EXCEPTION 'rollback reason required'; END IF;
  SELECT * INTO original FROM public.nexus_strategy_learning_history
    WHERE org_id=p_org AND id=p_history AND operation='apply';
  IF NOT FOUND THEN RETURN jsonb_build_object('status','not_found'); END IF;
  SELECT * INTO STRICT st FROM public.nexus_strategy_learning_state
    WHERE org_id=p_org AND segment_key=original.segment_key AND strategy_key=original.strategy_key FOR UPDATE;
  IF EXISTS(SELECT 1 FROM public.nexus_strategy_learning_history WHERE org_id=p_org AND reverses=p_history) THEN
    RETURN jsonb_build_object('status','duplicate');
  END IF;
  IF st.version IS DISTINCT FROM p_expected_version OR original.version <> st.version THEN
    RETURN jsonb_build_object('status','version_conflict','version',st.version);
  END IF;
  INSERT INTO public.nexus_strategy_learning_history(org_id,segment_key,strategy_key,version,source_key,operation,previous_weight,next_weight,reverses,reason)
    VALUES(p_org,st.segment_key,st.strategy_key,st.version+1,'rollback:'||p_history::text,'rollback',st.weight,original.previous_weight,p_history,p_reason);
  UPDATE public.strategy_performance_records SET outcome_polarity='neutral',
    metadata=metadata||jsonb_build_object('nexus_rolled_back',true)
    WHERE id=p_history AND org_id=p_org;
  UPDATE public.nexus_strategy_learning_state SET weight=original.previous_weight,version=st.version+1
    WHERE org_id=p_org AND segment_key=st.segment_key AND strategy_key=st.strategy_key;
  RETURN jsonb_build_object('status','rolled_back','version',st.version+1,'weight',original.previous_weight);
END $$;
REVOKE ALL ON FUNCTION public.nexus_apply_verified_strategy(uuid,text,text,text,text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.nexus_rollback_verified_strategy(uuid,uuid,bigint,text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.nexus_apply_verified_strategy(uuid,text,text,text,text) TO service_role;
GRANT EXECUTE ON FUNCTION public.nexus_rollback_verified_strategy(uuid,uuid,bigint,text) TO service_role;
