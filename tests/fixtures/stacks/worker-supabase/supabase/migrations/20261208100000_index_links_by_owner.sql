-- For the policies, which ask for the links of an owner. Beside the running service: it
-- takes no lock that keeps anybody from writing, and so has to be a migration of its own
set lock_timeout = '2s';
set statement_timeout = '10min';

create index concurrently if not exists links_owner_id_idx on public.links (owner_id);
