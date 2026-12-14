-- Consent does not authorize a write. This index only serializes admission
-- of consenting Objectives independently of the advisory route preflight.
-- Never resolve existing duplicates or promote one silently.
CREATE UNIQUE INDEX goals_one_active_continuation_uidx
ON public.goals (
    org_id,
    (success_metrics->'contract'->>'environmentId'),
    (success_metrics->'contract'->>'metricKey'),
    (success_metrics->'contract'->'target'->>'period')
)
WHERE category = 'objective'
  AND status = 'active'
  AND success_metrics->'continuation'->>'mode' = 'unattended_with_approval';

ALTER TABLE public.goals
    ADD CONSTRAINT goals_active_continuation_has_scope CHECK (
        category <> 'objective' OR status <> 'active'
        OR (success_metrics->'continuation'->>'mode') IS DISTINCT FROM 'unattended_with_approval'
        OR (
            nullif(btrim(success_metrics->'contract'->>'environmentId'), '') IS NOT NULL
            AND nullif(btrim(success_metrics->'contract'->>'metricKey'), '') IS NOT NULL
            AND nullif(btrim(success_metrics->'contract'->'target'->>'period'), '') IS NOT NULL
            AND (success_metrics->'continuation'->>'environmentId') IS NOT DISTINCT FROM
                (success_metrics->'contract'->>'environmentId')
        )
    );

-- Existing member writes for ordinary Goals remain unchanged. Stored consent
-- and its bound contract may only be supplied or modified by the server.
CREATE FUNCTION public.guard_objective_continuation_consent() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
BEGIN
    IF current_user = 'service_role' THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.success_metrics ? 'continuation' THEN
            RAISE EXCEPTION 'Objective continuation is managed by the server' USING ERRCODE = '42501';
        END IF;
    ELSIF (NEW.success_metrics->'continuation') IS DISTINCT FROM (OLD.success_metrics->'continuation')
        OR (OLD.success_metrics ? 'continuation' AND (
            NEW.status IS DISTINCT FROM OLD.status
            OR NEW.org_id IS DISTINCT FROM OLD.org_id
            OR NEW.category IS DISTINCT FROM OLD.category
            OR (NEW.success_metrics->'contract') IS DISTINCT FROM (OLD.success_metrics->'contract')
        )) THEN
        RAISE EXCEPTION 'Objective continuation is managed by the server' USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_objective_continuation_consent() FROM PUBLIC;
CREATE TRIGGER guard_objective_continuation_consent
BEFORE INSERT OR UPDATE ON public.goals
FOR EACH ROW EXECUTE FUNCTION public.guard_objective_continuation_consent();

-- Only the backend can save prepared consent. Its first plan and consent either
-- both commit or neither does. Neither this function nor consent dispatches work.
CREATE FUNCTION public.save_continuing_objective(
    p_org uuid, p_environment uuid, p_actor uuid, p_contract jsonb, p_confirmer text,
    p_department text, p_connected text[], p_steps jsonb, p_connectors text[],
    p_approval_gates jsonb, p_impact jsonb
) RETURNS TABLE (objective_id uuid, revision_id uuid, consented_at timestamptz)
LANGUAGE plpgsql SECURITY INVOKER SET search_path = '' AS $$
DECLARE
    v_now timestamptz := transaction_timestamp();
    v_goal uuid;
    v_plan uuid;
BEGIN
    IF p_confirmer IS NULL OR p_confirmer NOT IN ('auto', 'member')
        OR (p_contract->>'environmentId') IS DISTINCT FROM p_environment::text
        OR (p_impact->>'environmentId') IS DISTINCT FROM p_environment::text
        OR (p_contract->>'definitionConfirmed') IS DISTINCT FROM 'true'
        OR (p_contract->>'confirmedBy') IS DISTINCT FROM p_confirmer
        OR jsonb_typeof(p_steps) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Invalid Objective continuation scope' USING ERRCODE = '22023';
    END IF;
    PERFORM 1 FROM public.environments e
    WHERE e.id = p_environment AND e.org_id = p_org AND e.is_active FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Objective workspace is unavailable' USING ERRCODE = '42501';
    END IF;
    PERFORM 1 FROM public.organization_members m
    WHERE m.org_id = p_org AND m.user_id = p_actor AND m.role IN ('owner', 'admin', 'member') FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Objective member is ineligible' USING ERRCODE = '42501';
    END IF;
    INSERT INTO public.goals(org_id, objective, category, department, success_metrics, connected_systems, status)
    VALUES (p_org, left(p_contract->>'statement', 800), 'objective', p_department,
        jsonb_build_object('contract', p_contract, 'planned_at', v_now, 'continuation',
            jsonb_build_object('mode', 'unattended_with_approval', 'actorId', p_actor,
                'environmentId', p_environment, 'definitionConfirmedBy', p_confirmer, 'consentedAt', v_now)),
        p_connected, 'active') RETURNING id INTO v_goal;
    INSERT INTO public.goal_plans(org_id, goal_id, proposed_steps, required_connectors, approval_gates, estimated_impact)
    VALUES (p_org, v_goal, p_steps, p_connectors, p_approval_gates, p_impact) RETURNING id INTO v_plan;
    RETURN QUERY SELECT v_goal, v_plan, v_now;
END;
$$;

REVOKE ALL ON FUNCTION public.save_continuing_objective(
    uuid, uuid, uuid, jsonb, text, text, text[], jsonb, text[], jsonb, jsonb
) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_continuing_objective(
    uuid, uuid, uuid, jsonb, text, text, text[], jsonb, text[], jsonb, jsonb
) TO service_role;
