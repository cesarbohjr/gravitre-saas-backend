-- REVIEW-ONLY. Not applied anywhere. Owner ruling on who may approve a run (#638 7681355679):
-- the Objective claim counts approvals under the same rule as the application check
-- (app/services/run_approver_rules.py):
--
--   * a configured approver list is enforced as written, and an owner satisfies 'admin';
--   * with no list configured (the snapshot is only the safe default and the run is recorded
--     as parameters._approver_roles_source = 'safe_default'), any current member whose role is
--     approve-capable counts.
--
-- The requester rule (a distinct reviewer), the capability, membership, role-settings and
-- revision checks, and every lock are unchanged. Until this is applied, an approval that the
-- application now accepts but the previous function does not count leaves the run pending
-- (approvals_not_eligible): it fails closed. Reversible: re-run the function body from
-- 20261211090000_objective_atomic_reviewer_claim.sql.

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
  v_open boolean;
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
  -- No list configured: the snapshot is only the safe default and the run was opened with
  -- parameters._approver_roles_source = 'safe_default' (set by create_execute_run only).
  -- Then any current member whose role is approve-capable counts. Otherwise the list is
  -- enforced as written, with an owner satisfying 'admin'.
  v_open := coalesce(v_run.parameters ->> '_approver_roles_source', '') = 'safe_default'
            AND v_roles @> ARRAY['admin', 'owner'] AND v_roles <@ ARRAY['admin', 'owner'];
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
      AND (v_open
           OR lower(btrim(coalesce(m.role, ''))) = ANY (v_roles)
           OR (lower(btrim(coalesce(m.role, ''))) = 'owner' AND 'admin' = ANY (v_roles)))
      AND lower(btrim(coalesce(m.role, ''))) = ANY (v_capable)
    FOR SHARE OF a, m;

  SELECT count(DISTINCT a.approver_id) INTO v_eligible
     FROM public.run_approvals a
     JOIN public.organization_members m
       ON m.org_id = p_org_id AND m.user_id = a.approver_id
    WHERE a.run_id = p_run_id
      AND a.status = 'approved'
      AND a.approver_id IS DISTINCT FROM v_run.triggered_by
      AND (v_open
           OR lower(btrim(coalesce(m.role, ''))) = ANY (v_roles)
           OR (lower(btrim(coalesce(m.role, ''))) = 'owner' AND 'admin' = ANY (v_roles)))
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
