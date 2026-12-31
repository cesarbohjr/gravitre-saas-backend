-- Events that arrive while their workflow has a run open wait here and start in the order they came. A workflow may have one
-- run open at a time (idx_workflow_runs_active_unique), and an event that met one was refused.
--
-- Backend only: an event's content is a customer's own data, and is removed once its run starts or it is closed.
-- The backend works without this table: it asks the sender to try again, as before. Safe to run again.
--
-- Rollback: once nothing waits, drop the function and the table.
create table if not exists public.workflow_held_events (
  id uuid primary key, -- The id its run will have, so it can only ever have one.
  position bigint generated always as identity,
  org_id uuid not null references public.organizations(id) on delete cascade,
  workflow_id uuid not null references public.workflow_defs(id) on delete cascade,
  environment text not null,
  trigger_type text not null,
  source text not null,
  event_id text,
  actor_id uuid not null,
  parameters jsonb,
  status text not null default 'waiting' check (status in ('waiting', 'starting', 'started', 'not_started')),
  reason text,
  attempts integer not null default 0,
  next_try_at timestamptz not null default now(),
  claimed_at timestamptz,
  received_at timestamptz not null default now(),
  finished_at timestamptz
);
create index if not exists idx_workflow_held_events_open
  on public.workflow_held_events (org_id, workflow_id, position) where status in ('waiting', 'starting');
create index if not exists idx_workflow_held_events_starting
  on public.workflow_held_events (org_id) where status = 'starting';
create index if not exists idx_workflow_held_events_org_claimed
  on public.workflow_held_events (org_id, claimed_at desc) where claimed_at is not null;
create index if not exists idx_workflow_held_events_closed
  on public.workflow_held_events (finished_at) where finished_at is not null;
alter table public.workflow_held_events enable row level security;
revoke all on public.workflow_held_events from public, anon, authenticated;
grant select, insert, update, delete on public.workflow_held_events to service_role;

-- The first event of each workflow that has nothing open. The workspace whose turn was longest ago goes first, and none has
-- more than p_per_workspace starting at a time. Two callers never get the same event, or two events of one workflow.
create or replace function public.claim_held_workflow_events(p_limit integer, p_per_workspace integer)
returns setof public.workflow_held_events language sql security invoker set search_path = public, pg_temp as $$
  with first_open as (
    select distinct on (e.org_id, e.workflow_id) e.id, e.org_id, e.workflow_id, e.position, e.status, e.next_try_at
      from public.workflow_held_events e
     where e.status in ('waiting', 'starting')
     order by e.org_id, e.workflow_id, e.position
  ), ready as (
    select f.id, f.org_id, f.position, row_number() over (partition by f.org_id order by f.position) as nth
      from first_open f
     where f.status = 'waiting' and f.next_try_at <= now()
       and not exists (select 1 from public.workflow_runs r
                        where r.org_id = f.org_id and r.workflow_id = f.workflow_id
                          and r.run_type = 'execute' and r.status in ('pending_approval', 'running'))
  ), workspaces as (
    select o.org_id,
           (select count(*) from public.workflow_held_events s where s.org_id = o.org_id and s.status = 'starting') as starting,
           (select max(c.claimed_at) from public.workflow_held_events c where c.org_id = o.org_id and c.claimed_at is not null) as last_turn
      from (select distinct r.org_id from ready r) o
  ), turn as (
    select r.id from ready r join workspaces w on w.org_id = r.org_id
     where r.nth + w.starting <= p_per_workspace
     order by r.nth + w.starting, w.last_turn asc nulls first, r.position
     limit greatest(p_limit, 0)
  )
  update public.workflow_held_events held set status = 'starting', claimed_at = now(), attempts = held.attempts + 1
   where held.id in (select locked.id from public.workflow_held_events locked
                      where locked.status = 'waiting' and locked.id in (select turn.id from turn)
                      for update skip locked)
     and held.status = 'waiting'
  returning held.*;
$$;
revoke all on function public.claim_held_workflow_events(integer, integer) from public, anon, authenticated;
grant execute on function public.claim_held_workflow_events(integer, integer) to service_role;
