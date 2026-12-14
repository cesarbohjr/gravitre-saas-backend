-- Nexus N4 gaps 1-3: the run dispatch commit re-checks current authority under the run lock.
--
-- commit_run_write_dispatch (20261128150000) is the single point where a prepared run write is
-- allowed to reach a provider. It checked only approval_status. In the same transaction, under
-- the same run row lock, it now also refuses when:
--   1. the run is no longer dispatchable (status is not 'running': cancelled, paused, failed...);
--   2. the run's trigger is no longer a member of the org, or fewer of the recorded approvals than
--      the run requires are from current members whose role holds approve_writes;
--   3. the stored required_approvals is below the org's current policy for this run.
-- Roles that hold approve_writes and the current required count are resolved by the application
-- from the same settings object it sends (p_role_settings); the function refuses if the
-- workspace's role settings (the role matrix and approvalRules in organizations.settings)
-- changed meanwhile, as claim_objective_run does. Rows in approval_policies are not part of that
-- comparison: a tightened approval_policies row is caught by check 3 (the stored count is below
-- what the app resolved), not by the settings comparison. Membership and approval rows are read
-- FOR SHARE, so a concurrent removal or demotion either lands before this check (refused) or
-- after the commit (the write was already authorized).
--
-- The function trusts the app-supplied p_capable_roles and p_required_approvals (only
-- service_role can call it, so this adds no privilege); it does not re-derive them. The policy's
-- approver_roles and an Objective run's distinct-reviewer rule are checked at claim, not here.
--
-- Every refusal is 'denied' with a reason: no permission was granted and nothing was sent, so the
-- claim is not fenced as uncertain.
--
-- Rollout: the old six-argument signature stays only as a stub that always refuses with
-- 'approval_revoked_or_missing', which the previous app already treats as a clean refusal. An app
-- that has not yet been deployed therefore refuses run writes cleanly instead of fencing them as
-- uncertain. Order: apply this migration, deploy the app, then reload the PostgREST schema cache
-- (NOTIFY pgrst, 'reload schema'). A later migration drops the stub.
--
-- REVIEW-ONLY until the owner approves applying it to production.

CREATE OR REPLACE FUNCTION public.commit_run_write_dispatch(
  p_org_id uuid,p_run_id uuid,p_key text,p_claim_token uuid,
  p_claim_generation bigint,p_invoke_action text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' THEN
    RETURN jsonb_build_object('outcome','rejected','reason','service_role_required');
  END IF;
  -- Rollout stub: this signature cannot check current authority, so it never dispatches.
  RETURN jsonb_build_object('outcome','denied','reason','approval_revoked_or_missing');
END;
$$;

REVOKE ALL ON FUNCTION public.commit_run_write_dispatch(uuid,uuid,text,uuid,bigint,text)
  FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.commit_run_write_dispatch(uuid,uuid,text,uuid,bigint,text)
  TO service_role;

CREATE OR REPLACE FUNCTION public.commit_run_write_dispatch(
  p_org_id uuid,p_run_id uuid,p_key text,p_claim_token uuid,
  p_claim_generation bigint,p_invoke_action text,
  p_required_approvals integer,p_capable_roles text[],p_role_settings jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=public AS $$
DECLARE
  v_run record;
  v_row public.write_invoke_idempotency%ROWTYPE;
  v_settings jsonb;
  v_capable text[];
  v_required integer;
  v_eligible integer;
BEGIN
  IF auth.role() IS DISTINCT FROM 'service_role' THEN
    RETURN jsonb_build_object('outcome','rejected','reason','service_role_required');
  END IF;
  IF p_org_id IS NULL OR p_run_id IS NULL OR p_claim_token IS NULL
     OR p_claim_generation IS NULL OR p_claim_generation < 1
     OR NULLIF(trim(p_key),'') IS NULL THEN
    RETURN jsonb_build_object('outcome','rejected','reason','invalid_scope');
  END IF;
  SELECT id,status,approval_status,required_approvals,triggered_by INTO v_run
    FROM public.workflow_runs WHERE id=p_run_id AND org_id=p_org_id FOR UPDATE;
  IF NOT FOUND THEN
    RETURN jsonb_build_object('outcome','rejected','reason','run_missing');
  END IF;
  SELECT * INTO v_row FROM public.write_invoke_idempotency
    WHERE org_id=p_org_id AND idempotency_key=p_key FOR UPDATE;
  IF NOT FOUND OR v_row.status <> 'in_progress'
      OR v_row.authority_run_id IS DISTINCT FROM p_run_id
      OR v_row.claim_token IS DISTINCT FROM p_claim_token
      OR v_row.claim_generation IS DISTINCT FROM p_claim_generation
      OR v_row.invoke_action IS DISTINCT FROM p_invoke_action
      OR v_row.lease_expires_at IS NULL
      OR v_row.lease_expires_at <= clock_timestamp()
      OR v_row.recovery_context_bound_at IS NULL
      OR v_row.connector_id IS NULL OR v_row.original_args IS NULL THEN
    RETURN jsonb_build_object('outcome','rejected','reason','stale_or_unprepared_claim');
  END IF;
  IF v_row.dispatch_claim_generation IS NOT DISTINCT FROM p_claim_generation THEN
    -- Never grant permission twice, including a lost RPC acknowledgement.
    RETURN jsonb_build_object('outcome','rejected','reason','dispatch_already_committed');
  END IF;
  IF lower(coalesce(v_run.approval_status,'')) <> 'approved'
     OR coalesce(v_run.required_approvals,0)<1 THEN
    RETURN jsonb_build_object('outcome','denied','reason','approval_revoked_or_missing');
  END IF;

  -- Gap 1: a cancelled, paused or finished run sends nothing.
  IF lower(coalesce(v_run.status,'')) <> 'running' THEN
    RETURN jsonb_build_object('outcome','denied','reason','run_not_dispatchable');
  END IF;

  -- The application must say what the current policy and capable roles are.
  IF p_required_approvals IS NULL OR p_required_approvals < 1
     OR p_capable_roles IS NULL OR p_role_settings IS NULL THEN
    RETURN jsonb_build_object('outcome','denied','reason','authority_unresolved');
  END IF;

  -- The capable roles were derived from these settings; they must still be the workspace's.
  SELECT coalesce(o.settings,'{}'::jsonb) INTO v_settings
    FROM public.organizations o WHERE o.id=p_org_id FOR SHARE;
  IF NOT FOUND OR v_settings IS DISTINCT FROM coalesce(p_role_settings,'{}'::jsonb) THEN
    RETURN jsonb_build_object('outcome','denied','reason','role_permissions_changed');
  END IF;
  SELECT coalesce(array_agg(DISTINCT lower(btrim(r))),'{}') INTO v_capable
    FROM unnest(p_capable_roles) AS r WHERE btrim(coalesce(r,'')) <> '';

  -- Gap 3: a policy tightened after approval needs the run approved again.
  IF coalesce(v_run.required_approvals,0) < p_required_approvals THEN
    RETURN jsonb_build_object('outcome','denied','reason','approval_policy_tightened',
                              'required',p_required_approvals,'stored',v_run.required_approvals);
  END IF;

  -- Gap 2: the trigger must still be a member.
  PERFORM 1 FROM public.organization_members m
    WHERE m.org_id=p_org_id AND m.user_id=v_run.triggered_by
    FOR SHARE OF m;
  IF v_run.triggered_by IS NULL OR NOT FOUND THEN
    RETURN jsonb_build_object('outcome','denied','reason','trigger_not_member');
  END IF;

  -- Gap 2: enough approvals from current members whose role holds approve_writes.
  PERFORM 1
     FROM public.run_approvals a
     JOIN public.organization_members m ON m.org_id=p_org_id AND m.user_id=a.approver_id
    WHERE a.run_id=p_run_id AND a.org_id=p_org_id AND a.status='approved'
      AND lower(btrim(coalesce(m.role,''))) = ANY (v_capable)
    FOR SHARE OF a,m;
  SELECT count(DISTINCT a.approver_id) INTO v_eligible
     FROM public.run_approvals a
     JOIN public.organization_members m ON m.org_id=p_org_id AND m.user_id=a.approver_id
    WHERE a.run_id=p_run_id AND a.org_id=p_org_id AND a.status='approved'
      AND lower(btrim(coalesce(m.role,''))) = ANY (v_capable);
  v_required := greatest(coalesce(v_run.required_approvals,1),p_required_approvals,1);
  IF v_eligible < v_required THEN
    RETURN jsonb_build_object('outcome','denied','reason','approvals_not_eligible',
                              'eligible',v_eligible,'required',v_required);
  END IF;

  UPDATE public.write_invoke_idempotency SET
    dispatch_claim_generation=p_claim_generation,
    dispatch_committed_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE id=v_row.id;
  RETURN jsonb_build_object('outcome','committed','claim_generation',p_claim_generation);
END;
$$;

REVOKE ALL ON FUNCTION public.commit_run_write_dispatch(uuid,uuid,text,uuid,bigint,text,integer,text[],jsonb)
  FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.commit_run_write_dispatch(uuid,uuid,text,uuid,bigint,text,integer,text[],jsonb)
  TO service_role;
