-- A run keeps the settings its agents had when it started. Changing an agent, its instructions, tools or access while the run
-- waits for approval must not change what was asked for. Access taken away since then is still checked when the step runs.
--
-- Written by the database with the run itself, so no way of starting a run can leave it out. Backend only: instructions are not
-- part of what members can read about a run. Runs already open get what their agents have now.
-- Safe to run again. Rollback: drop the trigger, both functions and the table.
create table if not exists public.workflow_run_agents (
  run_id uuid primary key references public.workflow_runs(id) on delete cascade,
  org_id uuid not null references public.organizations(id) on delete cascade,
  agents jsonb not null,
  instructions jsonb not null,
  created_at timestamptz not null default now()
);
create index if not exists idx_workflow_run_agents_org on public.workflow_run_agents (org_id);
alter table public.workflow_run_agents enable row level security;
revoke all on public.workflow_run_agents from public, anon, authenticated;
grant select, insert, update, delete on public.workflow_run_agents to service_role;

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
  insert into public.workflow_run_agents (run_id, org_id, agents, instructions)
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
            from public.custom_instructions c where c.org_id = p_org and c.is_active)
   where exists (select 1 from used)
  on conflict (run_id) do nothing;
$$;
revoke all on function public.copy_workflow_run_agents(uuid, uuid, jsonb) from public, anon, authenticated;
grant execute on function public.copy_workflow_run_agents(uuid, uuid, jsonb) to service_role;

create or replace function public.workflow_run_keeps_its_agents()
returns trigger language plpgsql security definer set search_path = public, pg_temp as $$
begin
  perform public.copy_workflow_run_agents(new.id, new.org_id, new.definition_snapshot);
  return null;
end $$;
revoke all on function public.workflow_run_keeps_its_agents() from public, anon, authenticated;
drop trigger if exists workflow_run_keeps_its_agents on public.workflow_runs;
create trigger workflow_run_keeps_its_agents after insert on public.workflow_runs
  for each row when (new.run_type = 'execute' and new.definition_snapshot is not null)
  execute function public.workflow_run_keeps_its_agents();

do $$ begin
  perform public.copy_workflow_run_agents(r.id, r.org_id, r.definition_snapshot)
     from public.workflow_runs r
    where r.run_type = 'execute' and r.status in ('pending_approval', 'awaiting_approval', 'running', 'verifying', 'paused') and r.definition_snapshot is not null;
end $$;
