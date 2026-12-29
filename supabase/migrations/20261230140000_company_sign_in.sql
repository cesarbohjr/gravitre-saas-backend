-- Signing in with your company's identity provider, from the first time (M3-05). Backend only: a browser never reads or
-- writes any of it. Apply before the backend that uses it, and after 20261230090000; older code ignores it.

-- A workspace may sign people in only for email domains it has proved are its own (a DNS record). One workspace per domain.
create table if not exists public.sso_domains (
  id uuid primary key default gen_random_uuid(),
  org_id uuid not null references public.organizations(id) on delete cascade,
  domain text not null check (domain = lower(domain) and domain ~ '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$'),
  token text not null,
  verified_at timestamptz,
  created_at timestamptz not null default now(),
  unique (org_id, domain)
);
create unique index if not exists idx_sso_domains_one_owner on public.sso_domains (domain) where verified_at is not null;
alter table public.sso_domains enable row level security;
revoke all on public.sso_domains from public, anon, authenticated;
grant select, insert, update, delete on public.sso_domains to service_role;

-- An attempt belongs to the browser that started it, and an answer to the question that was asked.
alter table public.sso_sessions
  add column if not exists browser_hash text,
  add column if not exists saml_request_id text;

-- These hold provider secrets and sign-in attempts. The backend is the only reader.
revoke all on public.sso_configurations, public.sso_sessions from anon, authenticated;

-- Someone who left or was removed doesn't come back by signing in with the company: a person has to invite them.
create table if not exists public.org_former_members (
  org_id uuid not null references public.organizations(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  left_at timestamptz not null default now(),
  primary key (org_id, user_id)
);
alter table public.org_former_members enable row level security;
revoke all on public.org_former_members from public, anon, authenticated;
grant select, insert, update, delete on public.org_former_members to service_role;

create or replace function public.remember_former_member()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  if tg_op = 'INSERT' then
    delete from public.org_former_members where org_id = new.org_id and user_id = new.user_id;
  elsif exists (select 1 from public.organizations where id = old.org_id) and exists (select 1 from auth.users where id = old.user_id) then
    insert into public.org_former_members (org_id, user_id) values (old.org_id, old.user_id)
    on conflict (org_id, user_id) do update set left_at = now();
  end if;
  return null;
end $$;
revoke all on function public.remember_former_member() from public, anon, authenticated;
drop trigger if exists organization_members_former on public.organization_members;
create trigger organization_members_former after insert or delete on public.organization_members
  for each row execute function public.remember_former_member();

-- People removed before this existed are remembered from the audit trail.
insert into public.org_former_members (org_id, user_id, left_at)
select a.org_id, u.id, max(a.created_at) from (
    select org_id, action, created_at, metadata ->> 'removed_user_id' as removed from public.audit_events
    union all select org_id, action, created_at, details ->> 'removed_user_id' from public.audit_logs  -- The directory's removals are only here.
  ) a
  join auth.users u on u.id::text = a.removed
  join public.organizations o on o.id = a.org_id
where a.action = 'org.member.removed'
  and not exists (select 1 from public.organization_members m where m.org_id = a.org_id and m.user_id = u.id)
group by a.org_id, u.id
on conflict (org_id, user_id) do nothing;

-- The sign-in with this email, whether or not it has a profile. "Proved" means the company's own provider has already
-- vouched for this very address. "Confirmed" also takes an account whose confirmation looks real: one that has a password,
-- was sent no message and was confirmed the moment it was made proves nothing.
create or replace function public.sign_in_for_email(p_email text)
returns table (id uuid, confirmed boolean, proved boolean) language sql stable security definer set search_path = '' as $$
  select u.id, u.raw_app_meta_data ->> 'address_proved' is not distinct from lower(u.email) or u.email_confirmed_at is not null and not (
      coalesce(u.encrypted_password, '') <> '' and u.confirmation_sent_at is null
      and u.email_confirmed_at < u.created_at + interval '2 seconds'),
    u.raw_app_meta_data ->> 'address_proved' is not distinct from lower(u.email)
  from auth.users u
  where lower(u.email) = lower(p_email) and u.deleted_at is null and not coalesce(u.is_sso_user, false) limit 1;
$$;
revoke all on function public.sign_in_for_email(text) from public, anon, authenticated;
grant execute on function public.sign_in_for_email(text) to service_role;

-- Whoever is signed in to this account now isn't known to be the person the address belongs to.
create or replace function public.end_sign_in_sessions(p_user uuid)
returns void language sql security definer set search_path = '' as $$ delete from auth.sessions where user_id = p_user; $$;
revoke all on function public.end_sign_in_sessions(uuid) from public, anon, authenticated;
grant execute on function public.end_sign_in_sessions(uuid) to service_role;

-- Joining, all or nothing, and safe to repeat. Somebody who has never signed in opens this workspace first: their profile
-- becomes the company directory's entry for them if there is one, else it moves here from the workspace made for them.
-- Everyone else keeps the workspace they had, and the directory's entry is tied to them. Without a role it is for someone who
-- is a member already: if they were removed a moment ago, they stay removed.
create or replace function public.join_by_company_sign_in(p_org uuid, p_user uuid, p_email text, p_role text)
returns void language plpgsql security definer set search_path = '' as $$
declare
  entry uuid;
  new_here boolean;
begin
  perform pg_advisory_xact_lock(hashtextextended('company_sign_in:' || p_user::text, 0));
  if p_role is null then
    select lower(role) into p_role from public.organization_members where org_id = p_org and user_id = p_user for key share;
    if not found then
      raise exception 'not a member any more' using errcode = 'P0002';
    end if;
  else
    insert into public.organization_members (org_id, user_id, role) values (p_org, p_user, p_role) on conflict (org_id, user_id) do nothing;
  end if;
  select last_sign_in_at is null into new_here from auth.users where id = p_user;
  select id into entry from public.users where org_id = p_org and lower(email) = lower(p_email) and auth_user_id is null limit 1 for update;
  if new_here and entry is not null then
    delete from public.users where auth_user_id = p_user;
    update public.users set auth_user_id = p_user, updated_at = now() where id = entry;
  elsif new_here then
    update public.users set org_id = p_org, updated_at = now(), role = case when p_role in ('owner', 'admin', 'member', 'viewer') then p_role else 'member' end
    where auth_user_id = p_user and org_id <> p_org
      and not exists (select 1 from public.users o where o.org_id = p_org and lower(o.email) = lower(p_email));
  elsif entry is not null then
    update public.users set directory_auth_user_id = p_user, updated_at = now() where id = entry and directory_auth_user_id is null;
  end if;
end $$;
revoke all on function public.join_by_company_sign_in(uuid, uuid, text, text) from public, anon, authenticated;
grant execute on function public.join_by_company_sign_in(uuid, uuid, text, text) to service_role;
