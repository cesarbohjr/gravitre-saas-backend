-- What the platform operator has already been told, so that each problem is emailed once and then again while it stays
-- open. Backend only. A claim that was never confirmed (the server stopped) can be taken over after ten minutes.
create table if not exists public.operator_notices (
  key text primary key,
  claimed_at timestamptz not null default now(),
  told_at timestamptz
);
alter table public.operator_notices enable row level security;
revoke all on public.operator_notices from public, anon, authenticated;
grant select, insert, update, delete on public.operator_notices to service_role;

-- Who closed a billing alert, and what they found. It opens again if the same thing is seen again, so every closing is kept
-- on the row, and the operator is told again: that it came back is news.
alter table public.billing_safety_alerts
  add column if not exists resolved_by uuid,
  add column if not exists resolved_note text,
  add column if not exists closings jsonb not null default '[]'::jsonb;

create or replace function public.keep_billing_alert_closing()
returns trigger language plpgsql set search_path = public, pg_temp as $$
begin
  if old.resolved_at is null and new.resolved_at is not null then
    new.closings := old.closings || jsonb_build_array(jsonb_build_object(
      'at', new.resolved_at, 'by', new.resolved_by, 'note', new.resolved_note, 'details', old.details));
    delete from public.operator_notices where key = 'billing:' || old.id;
  end if;
  return new;
end $$;
revoke all on function public.keep_billing_alert_closing() from public, anon, authenticated;
drop trigger if exists billing_alert_closing on public.billing_safety_alerts;
create trigger billing_alert_closing before update on public.billing_safety_alerts
  for each row execute function public.keep_billing_alert_closing();

create or replace function public.claim_operator_notices(p_keys text[], p_again_after_hours integer[])
returns setof text language sql security invoker set search_path = public, pg_temp as $$
  insert into public.operator_notices as known (key)
  select key from unnest(p_keys, p_again_after_hours) as asked(key, hours) order by key
  on conflict (key) do update set claimed_at = now()
    where known.claimed_at < now() - interval '10 minutes'
      and (known.told_at is null or known.told_at < now() - make_interval(hours => p_again_after_hours[array_position(p_keys, excluded.key)]))
  returning known.key;
$$;
revoke all on function public.claim_operator_notices(text[], integer[]) from public, anon, authenticated;
grant execute on function public.claim_operator_notices(text[], integer[]) to service_role;
