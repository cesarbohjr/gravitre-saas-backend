-- A waiting run also keeps the workspace's approval rules from when it started. Removing a rule while it waits then doesn't let an
-- agent's step act without the approval that was required; a rule added since is read live and applies as well.
--
-- Backend only, like the rest of the copy. Runs already open get the rules as they are now.
-- Safe to run again. Rollback: restore copy_workflow_run_agents from 20261230220000, then drop approval_rules_of and the column.
alter table public.workflow_run_agents add column if not exists approval jsonb;

create or replace function public.approval_rules_of(p_org uuid)
returns jsonb language sql stable security definer set search_path = public, pg_temp as $$
  select jsonb_build_object(
    'rules', (select o.settings -> 'approvalRules' from public.organizations o where o.id = p_org),
    'policies', (select coalesce(jsonb_agg(to_jsonb(h) order by h.created_at), '[]'::jsonb)
                   from public.hitl_policies h where h.org_id = p_org and h.enabled));
$$;
revoke all on function public.approval_rules_of(uuid) from public, anon, authenticated;
grant execute on function public.approval_rules_of(uuid) to service_role;

create or replace function public.copy_workflow_run_agents(p_run uuid, p_org uuid, p_definition jsonb)
returns void language sql security definer set search_path = public, pg_temp as $$
  with named as (
    select distinct lower(value #>> '{}') as id
      from (select jsonb_path_query(p_definition, '$.**.agent_id') as value
            union all select jsonb_path_query(p_definition, '$.**.next_agent_id')
            union all select jsonb_path_query(p_definition, '$.**.agentId')
            union all select jsonb_path_query(p_definition, '$.**.nextAgentId')
            union all select jsonb_path_query(p_definition, '$.**.operator_id')
            union all select jsonb_path_query(p_definition, '$.**.agent_ids[*]')
            union all select jsonb_path_query(p_definition, '$.**.agentIds[*]')) found
     where jsonb_typeof(value) = 'string'
  ), used as (
    select a.* from public.agents a join named n on n.id = a.id::text where a.org_id = p_org
  )
  insert into public.workflow_run_agents (run_id, org_id, agents, instructions, approval)
  select p_run, p_org,
         (select jsonb_object_agg(u.id::text, jsonb_build_object(
            'name', u.name, 'purpose', u.purpose, 'role', u.role, 'model', u.model, 'systems', to_jsonb(u.systems),
            'config', to_jsonb(u.config), 'trained_model_id', u.trained_model_id, 'department', u.department,
            'capabilities', to_jsonb(u.capabilities), 'guardrails', to_jsonb(u.guardrails), 'voice_profile', to_jsonb(u.voice_profile),
            'tool_permissions', (select coalesce(jsonb_agg(jsonb_build_object('connector_id', p.connector_id,
                 'connector_type', p.connector_type, 'scopes', to_jsonb(p.scopes), 'expires_at', p.expires_at)), '[]'::jsonb)
               from public.agent_tool_permissions p where p.org_id = p_org and p.agent_id = u.id),
            'identity', (select to_jsonb(i) from public.agent_identity_records i where i.org_id = p_org and i.agent_id = u.id limit 1),
            'delegations', (select coalesce(jsonb_agg(to_jsonb(d) order by d.expires_at desc), '[]'::jsonb)
               from public.agent_delegation_grants d
              where d.org_id = p_org and d.grantee_agent_id = u.id and d.revoked_at is null and d.expires_at > now()),
            'knowledge', (select coalesce(jsonb_agg(to_jsonb(k) order by k.created_at desc), '[]'::jsonb)
               from public.agent_knowledge_assignments k where k.org_id = p_org and k.agent_id = u.id))) from used u),
         (select coalesce(jsonb_agg(jsonb_build_object('id', c.id, 'agent_id', c.agent_id, 'name', c.name, 'content', c.content,
                 'kind', c.kind, 'department', c.department, 'updated_at', c.updated_at) order by c.updated_at desc), '[]'::jsonb)
            from public.custom_instructions c where c.org_id = p_org and c.is_active),
         public.approval_rules_of(p_org)
   where exists (select 1 from used)
  on conflict (run_id) do nothing;
$$;
revoke all on function public.copy_workflow_run_agents(uuid, uuid, jsonb) from public, anon, authenticated;
grant execute on function public.copy_workflow_run_agents(uuid, uuid, jsonb) to service_role;

update public.workflow_run_agents a set approval = public.approval_rules_of(a.org_id)
  from public.workflow_runs r
 where r.id = a.run_id and a.approval is null
   and r.status in ('pending_approval', 'awaiting_approval', 'running', 'verifying', 'paused');
