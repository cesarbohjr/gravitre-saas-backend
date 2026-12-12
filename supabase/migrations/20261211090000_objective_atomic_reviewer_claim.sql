-- Core GVT-CORE-01 / CR-3: claim a governed Objective run only while its
-- reviewers are still eligible and its approved revision is still current,
-- in the same transaction as the pending_approval -> running claim.
--
-- The approve route already checks eligibility in application code just
-- before claiming. That check and the claim were separate statements, so a
-- membership withdrawal, a demotion, a role-permission edit or a new
-- Objective revision committed in between could still be followed by a claim.
-- This function closes that window:
--
--   * the run row is locked FOR UPDATE and must still be pending approval;
--   * the workspace's role-permission settings are locked FOR SHARE and must
--     equal the settings the caller derived p_capable_roles from;
--   * each counted approval and its reviewer's membership row are locked
--     FOR SHARE, so a withdrawal or demotion waits for this claim (or, if it
--     committed first, is seen and the approval no longer counts);
--   * a prepared run's Objective is locked FOR UPDATE (which also blocks a new
--     goal_plans revision, via its foreign key) and the sealed revision must be
--     the Objective's current one.
--
-- On any refusal nothing changes and the run stays pending. Only Objective
-- runs (parameters._core_objective_environment) are accepted. Callable by
-- service_role only. Reversible: DROP FUNCTION public.claim_objective_run(uuid, uuid, text[], jsonb);

CREATE OR REPLACE FUNCTION public.claim_objective_run(
  p_org_id uuid,
  p_run_id uuid,
  p_capable_roles text[],
  p_role_settings jsonb
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  v_run public.workflow_runs%ROWTYPE;
  v_settings jsonb;
  v_roles text[];
  v_capable text[];
  v_required integer;
  v_eligible integer;
  v_binding jsonb;
  v_scope jsonb;
  v_goal public.goals%ROWTYPE;
  v_root text;
  v_environment text;
  v_current text;
BEGIN
  SELECT * INTO v_run FROM public.workflow_runs
   WHERE id = p_run_id AND org_id = p_org_id
   FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('claimed', false, 'reason', 'run_not_found');
  END IF;
  IF coalesce(v_run.parameters ->> '_core_objective_environment', '') = '' THEN
    RETURN jsonb_build_object('claimed', false, 'reason', 'not_objective_run');
  END IF;
  IF v_run.status IS DISTINCT FROM 'pending_approval'
     OR v_run.approval_status IS DISTINCT FROM 'pending_approval' THEN
    RETURN jsonb_build_object('claimed', false, 'reason', 'not_pending');
  END IF;

  -- The capability matrix the caller used must still be the workspace's.
  SELECT coalesce(o.settings, '{}'::jsonb) INTO v_settings
    FROM public.organizations o WHERE o.id = p_org_id
    FOR SHARE;
  IF NOT FOUND OR v_settings IS DISTINCT FROM coalesce(p_role_settings, '{}'::jsonb) THEN
    RETURN jsonb_build_object('claimed', false, 'reason', 'role_permissions_changed');
  END IF;

  -- Roles selected to review this run (snapshot), default admin/owner.
  SELECT coalesce(array_agg(DISTINCT lower(btrim(r))), '{}') INTO v_roles
    FROM jsonb_array_elements_text(
      CASE WHEN jsonb_typeof(to_jsonb(v_run.approver_roles)) = 'array'
           THEN to_jsonb(v_run.approver_roles) ELSE '[]'::jsonb END) AS r
   WHERE btrim(r) <> '';
  IF cardinality(v_roles) = 0 THEN
    v_roles := ARRAY['admin', 'owner'];
  END IF;
  SELECT coalesce(array_agg(DISTINCT lower(btrim(r))), '{}') INTO v_capable
    FROM unnest(coalesce(p_capable_roles, '{}'::text[])) AS r;

  -- Lock every approval that would count, with its reviewer's membership.
  PERFORM 1
     FROM public.run_approvals a
     JOIN public.organization_members m
       ON m.org_id = p_org_id AND m.user_id = a.approver_id
    WHERE a.run_id = p_run_id
      AND a.status = 'approved'
      AND a.approver_id IS DISTINCT FROM v_run.triggered_by
      AND lower(btrim(coalesce(m.role, ''))) = ANY (v_roles)
      AND lower(btrim(coalesce(m.role, ''))) = ANY (v_capable)
    FOR SHARE OF a, m;

  SELECT count(DISTINCT a.approver_id) INTO v_eligible
     FROM public.run_approvals a
     JOIN public.organization_members m
       ON m.org_id = p_org_id AND m.user_id = a.approver_id
    WHERE a.run_id = p_run_id
      AND a.status = 'approved'
      AND a.approver_id IS DISTINCT FROM v_run.triggered_by
      AND lower(btrim(coalesce(m.role, ''))) = ANY (v_roles)
      AND lower(btrim(coalesce(m.role, ''))) = ANY (v_capable);
  v_required := greatest(coalesce(v_run.required_approvals, 1), 1);
  IF v_eligible < v_required THEN
    RETURN jsonb_build_object('claimed', false, 'reason', 'approvals_not_eligible',
                              'eligible', v_eligible, 'required', v_required);
  END IF;

  -- A prepared run must still match the Objective's current revision.
  v_binding := v_run.definition_snapshot -> '_core_objective_binding';
  IF v_binding IS NOT NULL AND jsonb_typeof(v_binding) <> 'null' THEN
    v_scope := v_binding -> 'scope';
    IF jsonb_typeof(v_scope) IS DISTINCT FROM 'object'
       OR v_scope ->> 'org_id' IS DISTINCT FROM p_org_id::text THEN
      RETURN jsonb_build_object('claimed', false, 'reason', 'objective_revision_changed');
    END IF;
    SELECT * INTO v_goal FROM public.goals g
     WHERE g.org_id = p_org_id AND g.id::text = v_scope ->> 'objective_id' AND g.category = 'objective'
     FOR UPDATE;
    IF NOT FOUND THEN
      RETURN jsonb_build_object('claimed', false, 'reason', 'objective_revision_changed');
    END IF;
    IF jsonb_typeof(v_goal.success_metrics -> 'promotion') = 'object' THEN
      v_root := v_goal.success_metrics -> 'promotion' ->> 'revisionId';
      v_environment := v_goal.success_metrics -> 'contract' ->> 'environmentId';
      IF coalesce(v_root, '') = '' OR coalesce(v_environment, '') = '' THEN
        RETURN jsonb_build_object('claimed', false, 'reason', 'objective_revision_changed');
      END IF;
    END IF;
    -- Same selection as the application's load_objective: the 20 newest
    -- plans of the lineage, highest revision first.
    SELECT p.id::text INTO v_current
      FROM (SELECT gp.id, gp.estimated_impact, gp.created_at
              FROM public.goal_plans gp
             WHERE gp.org_id = p_org_id AND gp.goal_id = v_goal.id
               AND (v_root IS NULL
                    OR (gp.estimated_impact ->> 'promotionRootId' = v_root
                        AND gp.estimated_impact ->> 'environmentId' = v_environment))
             ORDER BY gp.created_at DESC
             LIMIT 20) p
     ORDER BY CASE WHEN (p.estimated_impact ->> 'revision') ~ '^-?[0-9]+$'
                   THEN (p.estimated_impact ->> 'revision')::integer ELSE 0 END DESC,
              p.created_at DESC
     LIMIT 1;
    IF v_current IS NULL OR v_current IS DISTINCT FROM v_scope ->> 'revision_id' THEN
      RETURN jsonb_build_object('claimed', false, 'reason', 'objective_revision_changed');
    END IF;
  END IF;

  UPDATE public.workflow_runs
     SET status = 'running', approval_status = 'approved'
   WHERE id = p_run_id;
  RETURN jsonb_build_object('claimed', true, 'reason', NULL, 'eligible', v_eligible, 'required', v_required);
END;
$$;

REVOKE ALL ON FUNCTION public.claim_objective_run(uuid, uuid, text[], jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.claim_objective_run(uuid, uuid, text[], jsonb) FROM anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_objective_run(uuid, uuid, text[], jsonb) TO service_role;
