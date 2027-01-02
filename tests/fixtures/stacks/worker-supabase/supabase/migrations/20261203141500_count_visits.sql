begin;
set local lock_timeout = '2s';
set local statement_timeout = '30s';

create table if not exists public.visits (
  link_id bigint not null references public.links (id) on delete cascade,
  id bigint generated always as identity,
  visited_at timestamptz not null default now(),
  country text,
  primary key (link_id, id)
);

alter table public.visits enable row level security;

revoke all on public.visits from anon, authenticated;
grant select on public.visits to authenticated;

create policy "owners see the visits of their links"
  on public.visits for select to authenticated
  using (link_id in (select id from public.links where owner_id = (select auth.uid())));

-- the one way in for visitors: it answers where a slug leads and writes the visit down.
-- With the rights of its owner, so nothing is looked up by a name a caller could shadow
create or replace function public.follow_link(p_slug text, p_country text default null)
returns text
language sql
volatile
security definer
set search_path = ''
as $$
  with link as (
    select id, target_url from public.links where slug = p_slug
  ), visit as (
    insert into public.visits (link_id, country) select id, p_country from link
  )
  select target_url from link;
$$;

revoke execute on function public.follow_link(text, text) from public;
grant execute on function public.follow_link(text, text) to anon, authenticated;

commit;
