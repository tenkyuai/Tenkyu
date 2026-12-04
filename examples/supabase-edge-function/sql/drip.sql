-- Ginga plan only: slow credit release (drip). Run AFTER credits.sql. Other plans do not need this file.
-- Fractions are shares of your FULL grant. Everything here is server-side: the browser reads only user_id, granted and
-- notice_pending (see credits.sql), and cannot call these functions.

alter table public.credits
  add column if not exists drip_now numeric check (drip_now between 0 and 1),  -- share given at sign-up; null = nothing is held for this user
  add column if not exists earn_back_requires text,                           -- 'email' | 'phone_or_card' on a review, else null
  add column if not exists earn_back_extra numeric not null default 0,        -- share released by /v1/earn-back (once)
  add column if not exists earn_back_done boolean not null default false,
  add column if not exists released_total numeric not null default 0,         -- share released by /v1/activity so far (reconcile on this)
  add column if not exists activity_off boolean not null default false,       -- not Ginga, or nothing held: stop reporting
  add column if not exists requests integer not null default 0,
  add column if not exists sessions integer not null default 0,
  add column if not exists active_seconds double precision not null default 0,
  add column if not exists credits_used numeric not null default 0,           -- in YOUR credit unit
  add column if not exists first_use_at timestamptz,
  add column if not exists last_use_at timestamptz,
  add column if not exists last_report_at timestamptz;

-- Keyed hashes of prompts (HMAC-SHA256 with YOUR secret, hex). Never the prompt text. Server only: RLS on, no policy.
create table if not exists public.credit_prompts (
  user_id uuid not null references auth.users (id) on delete cascade,
  fp      text not null check (fp ~ '^[0-9a-f]{32,128}$'),
  sent    boolean not null default false,
  primary key (user_id, fp)
);
alter table public.credit_prompts enable row level security;
revoke all on public.credit_prompts from anon, authenticated;

-- Call from YOUR server whenever a user spends credits: select public.tenkyu_record_use(user, credits, prompt_hmac_hex).
create or replace function public.tenkyu_record_use(p_user uuid, p_credits numeric, p_prompt_fp text default null)
returns void language plpgsql as $$
begin
  if p_prompt_fp is not null then
    insert into public.credit_prompts (user_id, fp) values (p_user, lower(p_prompt_fp)) on conflict do nothing;
  end if;
  update public.credits set
    requests       = requests + 1,
    sessions       = sessions + case when last_use_at is null or now() - last_use_at > interval '30 minutes' then 1 else 0 end,
    active_seconds = active_seconds + case when last_use_at is null then 0 else least(extract(epoch from now() - last_use_at), 300) end,
    credits_used   = credits_used + greatest(p_credits, 0),
    first_use_at   = coalesce(first_use_at, now()),
    last_use_at    = now()
  where user_id = p_user and drip_now is not null;
end $$;

-- What tenkyu-drip reports: running totals for every user with held credit, at most once a day each.
create or replace function public.tenkyu_activity_due(p_grant numeric, p_min_gap interval default interval '1 day')
returns table (user_id uuid, decision_id text, requests integer, distinct_prompts integer, sessions integer,
               active_minutes numeric, credits_used numeric, first_use_seconds integer, fingerprints text[])
language sql as $$
  select c.user_id, c.decision_id, c.requests,
         least(c.requests, (select count(*) from public.credit_prompts p where p.user_id = c.user_id))::integer,
         least(c.requests, c.sessions),
         round((c.active_seconds / 6)::numeric) / 10,
         least(1000, c.credits_used / p_grant),
         greatest(0, extract(epoch from c.first_use_at - c.created_at))::integer,
         (select coalesce(array_agg(f.fp), '{}') from (select p.fp from public.credit_prompts p
            where p.user_id = c.user_id and not p.sent limit 20) f)
  from public.credits c
  where c.drip_now is not null and c.decision_id is not null and not c.activity_off and c.requests >= 1
    and (c.last_report_at is null or c.last_report_at < now() - p_min_gap)
  order by c.last_report_at nulls first
  limit 200
$$;

-- Add what /v1/activity released. Reconciles on released_total (never goes down), so a lost response is made up next time.
create or replace function public.tenkyu_activity_apply(p_user uuid, p_released_total numeric, p_grant numeric, p_sent text[])
returns void language sql as $$
  update public.credits set
    released_total = greatest(released_total, p_released_total),
    granted        = greatest(granted, round(p_grant * least(1, drip_now + greatest(released_total, p_released_total) + earn_back_extra))),
    last_report_at = now()
  where user_id = p_user and drip_now is not null;
  update public.credit_prompts set sent = true where user_id = p_user and fp = any (p_sent);
$$;

create or replace function public.tenkyu_activity_off(p_user uuid)
returns void language sql as $$ update public.credits set activity_off = true where user_id = p_user; $$;

-- Review sign-ups whose email your app has confirmed (Supabase: auth.users.email_confirmed_at) and that Tenkyu said an email releases.
create or replace function public.tenkyu_earn_back_due()
returns table (user_id uuid)
language sql as $$
  select c.user_id from public.credits c join auth.users u on u.id = c.user_id
  where c.drip_now is not null and c.decision_id is not null and c.earn_back_requires = 'email'
    and not c.earn_back_done and u.email_confirmed_at is not null
  limit 200
$$;

-- The share /v1/earn-back released: grant it now, once. (On Ginga the rest still follows through /v1/activity.)
create or replace function public.tenkyu_earn_back_apply(p_user uuid, p_extra numeric, p_grant numeric)
returns void language sql as $$
  update public.credits set
    earn_back_extra = p_extra, earn_back_done = true,
    granted = greatest(granted, round(p_grant * least(1, drip_now + released_total + p_extra)))
  where user_id = p_user and drip_now is not null and not earn_back_done;
$$;

-- These are for your server (service role) only. Functions are executable by everyone unless you take that away.
revoke all on function public.tenkyu_record_use(uuid, numeric, text) from public, anon, authenticated;
revoke all on function public.tenkyu_activity_due(numeric, interval) from public, anon, authenticated;
revoke all on function public.tenkyu_activity_apply(uuid, numeric, numeric, text[]) from public, anon, authenticated;
revoke all on function public.tenkyu_activity_off(uuid) from public, anon, authenticated;
revoke all on function public.tenkyu_earn_back_due() from public, anon, authenticated;
revoke all on function public.tenkyu_earn_back_apply(uuid, numeric, numeric) from public, anon, authenticated;
grant execute on function public.tenkyu_record_use(uuid, numeric, text) to service_role;
grant execute on function public.tenkyu_activity_due(numeric, interval) to service_role;
grant execute on function public.tenkyu_activity_apply(uuid, numeric, numeric, text[]) to service_role;
grant execute on function public.tenkyu_activity_off(uuid) to service_role;
grant execute on function public.tenkyu_earn_back_due() to service_role;
grant execute on function public.tenkyu_earn_back_apply(uuid, numeric, numeric) to service_role;
