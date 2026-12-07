-- One atomic state transition on the existing Goal. Not an execution grant.
CREATE FUNCTION public.promote_legacy_goal_in_place(
    p_org uuid, p_actor uuid, p_environment uuid, p_environment_name text,
    p_goal uuid, p_expected timestamptz, p_fingerprint text,
    p_contract jsonb, p_plan jsonb
) RETURNS text
LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE
    existing public.goals%ROWTYPE;
    revision_id uuid := gen_random_uuid();
BEGIN
    PERFORM 1 FROM public.organization_members
      WHERE org_id=p_org AND user_id=p_actor AND role IN ('owner','admin') FOR SHARE;
    IF NOT FOUND THEN RETURN 'forbidden'; END IF;
    PERFORM 1 FROM public.environments
      WHERE id=p_environment AND org_id=p_org AND name=p_environment_name AND is_active IS TRUE FOR SHARE;
    IF NOT FOUND THEN RETURN 'missing'; END IF;
    SELECT * INTO existing FROM public.goals WHERE org_id=p_org AND id=p_goal FOR UPDATE;
    IF NOT FOUND THEN RETURN 'missing'; END IF;
    IF p_expected IS NULL OR p_fingerprint IS NULL OR p_fingerprint !~ '^[0-9a-f]{64}$'
    THEN RETURN 'conflict'; END IF;

    IF existing.category='objective' THEN
        IF existing.success_metrics#>>'{contract,environmentId}' IS DISTINCT FROM p_environment::text
        THEN RETURN 'missing'; END IF;
        IF existing.success_metrics#>>'{promotion,fingerprint}'=p_fingerprint
           AND EXISTS (SELECT 1 FROM public.goal_plans
               WHERE org_id=p_org AND goal_id=p_goal
                 AND id::text=existing.success_metrics#>>'{promotion,revisionId}'
                 AND estimated_impact->>'environmentId'=p_environment::text)
        THEN RETURN 'resolved'; END IF;
        RETURN 'conflict';
    END IF;

    IF existing.status IS DISTINCT FROM 'draft' OR existing.updated_at IS DISTINCT FROM p_expected
       OR coalesce(jsonb_typeof(existing.success_metrics), '') <> 'object'
       OR existing.success_metrics ?| ARRAY['contract','promotion']
       OR jsonb_typeof(p_contract) IS DISTINCT FROM 'object'
       OR p_contract->>'environmentId' IS DISTINCT FROM p_environment::text
       OR p_contract->>'statement' IS DISTINCT FROM btrim(existing.objective)
       OR p_contract->'definitionConfirmed' IS DISTINCT FROM 'true'::jsonb
       OR coalesce(p_contract->>'metricKey','') = ''
       OR jsonb_typeof(p_plan->'proposed_steps') IS DISTINCT FROM 'array'
       OR jsonb_typeof(p_plan->'approval_gates') IS DISTINCT FROM 'array'
       OR jsonb_typeof(p_plan->'required_connectors') IS DISTINCT FROM 'array'
       OR jsonb_typeof(p_plan->'estimated_impact') IS DISTINCT FROM 'object'
    THEN RETURN 'conflict'; END IF;

    INSERT INTO public.goal_plans(id,org_id,goal_id,proposed_steps,required_connectors,approval_gates,estimated_impact)
    VALUES (revision_id,p_org,p_goal,p_plan->'proposed_steps',
            ARRAY(SELECT jsonb_array_elements_text(p_plan->'required_connectors')),
            p_plan->'approval_gates',p_plan->'estimated_impact' || jsonb_build_object(
                'revision',1,'environmentId',p_environment,'reason','legacy_promotion','promotionRootId',revision_id));
    UPDATE public.goals SET category='objective', updated_at=clock_timestamp(),
      success_metrics=success_metrics || jsonb_build_object('contract',p_contract,
        'promotion',jsonb_build_object('fingerprint',p_fingerprint,'revisionId',revision_id))
      WHERE id=p_goal AND org_id=p_org;
    INSERT INTO public.audit_events(org_id,actor_id,action,resource_type,resource_id,metadata)
    VALUES (p_org,p_actor,'goal.promoted','goal',p_goal,
            jsonb_build_object('revisionId',revision_id,'environmentId',p_environment));
    RETURN 'promoted';
END;
$$;
REVOKE ALL ON FUNCTION public.promote_legacy_goal_in_place(uuid,uuid,uuid,text,uuid,timestamptz,text,jsonb,jsonb)
 FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.promote_legacy_goal_in_place(uuid,uuid,uuid,text,uuid,timestamptz,text,jsonb,jsonb)
 TO service_role;

-- Older web clients write through authenticated PostgREST directly. Keep
-- that legacy path, but never allow it to forge or change canonical rows.
CREATE FUNCTION public.reject_direct_canonical_goal_mutation()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
BEGIN
    IF current_user IN ('anon','authenticated') AND
       ((TG_OP <> 'INSERT' AND lower(btrim(OLD.category)) = 'objective') OR
        (TG_OP <> 'DELETE' AND lower(btrim(NEW.category)) = 'objective'))
    THEN
        RAISE EXCEPTION 'Canonical goals must use Core' USING ERRCODE='insufficient_privilege';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER reject_direct_canonical_goal_mutation BEFORE INSERT OR UPDATE OR DELETE ON public.goals
 FOR EACH ROW EXECUTE FUNCTION public.reject_direct_canonical_goal_mutation();

CREATE FUNCTION public.reject_direct_canonical_plan_mutation()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path = ''
AS $$
DECLARE
    old_goal uuid;
    new_goal uuid;
BEGIN
    IF current_user IN ('anon','authenticated') THEN
        IF TG_OP <> 'INSERT' THEN old_goal := OLD.goal_id; END IF;
        IF TG_OP <> 'DELETE' THEN new_goal := NEW.goal_id; END IF;
        -- Lock matched Goal identity before writing to avoid promotion races.
        PERFORM 1 FROM public.goals WHERE id IN (old_goal,new_goal) ORDER BY id FOR SHARE;
        IF EXISTS (SELECT 1 FROM public.goals WHERE id IN (old_goal,new_goal) AND category='objective') THEN
            RAISE EXCEPTION 'Canonical plans must use Core' USING ERRCODE='insufficient_privilege';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER reject_direct_canonical_plan_mutation BEFORE INSERT OR UPDATE OR DELETE ON public.goal_plans
 FOR EACH ROW EXECUTE FUNCTION public.reject_direct_canonical_plan_mutation();
