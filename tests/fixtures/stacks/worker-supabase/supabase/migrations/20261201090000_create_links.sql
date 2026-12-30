begin;
set local lock_timeout = '2s';
set local statement_timeout = '30s';

create table if not exists public.links (
  id bigint generated always as identity primary key,
  slug text not null unique,
  target_url text not null,
  owner_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  constraint links_slug_shape check (slug ~ '^[a-z0-9][a-z0-9-]{1,30}[a-z0-9]$'),
  constraint links_target_url_is_http check (target_url ~ '^https?://')
);

alter table public.links enable row level security;

-- nobody reads or writes the links of others; a visitor has no table at all, only
-- follow_link(). The select keeps auth.uid() from being asked again for each row
revoke all on public.links from anon, authenticated;
grant select, insert (slug, target_url), delete on public.links to authenticated;

create policy "owners see their links"
  on public.links for select to authenticated
  using ((select auth.uid()) = owner_id);

create policy "owners add their links"
  on public.links for insert to authenticated
  with check ((select auth.uid()) = owner_id);

create policy "owners delete their links"
  on public.links for delete to authenticated
  using ((select auth.uid()) = owner_id);

commit;
