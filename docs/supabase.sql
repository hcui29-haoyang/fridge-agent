-- Saved pantries for Fridge Agent (task C2).
-- Run once in Supabase: SQL Editor -> New query -> paste -> Run.
-- Then put the project URL and its service_role key in the app's secrets as
-- SUPABASE_URL and SUPABASE_KEY. The key stays on the server: Streamlit runs the
-- database code server-side, never in the browser.

create table if not exists pantries (
  id         text primary key check (char_length(id) between 32 and 64),
  created_at timestamptz not null default now()
);

create table if not exists items (
  id         bigint generated always as identity primary key,
  pantry_id  text not null references pantries(id) on delete cascade,
  name       text not null check (char_length(name) <= 60),
  usda_id    integer,
  usda_match text,
  place      text check (place in ('fridge', 'pantry', 'freezer')),
  bought     date,
  use_by     date,
  opened     boolean not null default false,
  opened_on  date,
  status     text not null default 'active' check (status in ('active', 'used', 'thrown')),
  created_at timestamptz not null default now()
);

create index if not exists items_by_pantry on items (pantry_id, status, use_by);

-- Row Level Security on, with no policies: the public anon key can read nothing.
-- Only the service_role key, used by the app's server, can read and write.
alter table pantries enable row level security;
alter table items enable row level security;

-- Newer Supabase projects do not grant table access to the API roles by default.
-- Give it to service_role only (the app's server key); anon and authenticated get nothing.
grant usage on schema public to service_role;
grant select, insert, update, delete on public.pantries, public.items to service_role;
grant usage, select on all sequences in schema public to service_role;
