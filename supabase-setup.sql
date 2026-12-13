-- Kefi Media Hub · Supabase setup. Run the WHOLE file in SQL Editor -> New query -> Run (safe to run again).
-- Everyone can VIEW. Only signed-in emails that kefinitesh@gmail.com approved can EDIT.
-- Only kefinitesh@gmail.com can give access or edit permission.

-- ===== Access list: one row per approved email, each with a unique username + unique 2-digit number =====
create table if not exists kefi_access(
  email text primary key check (email = lower(email)),
  num smallint not null unique check (num between 1 and 99),
  username text not null unique,
  can_edit boolean not null default false,
  is_admin boolean not null default false,
  added_by text,
  created_at timestamptz not null default now()
);
alter table kefi_access enable row level security;
revoke all on kefi_access from anon, authenticated;

create or replace function kefi_email() returns text language sql stable as
$$ select lower(coalesce(auth.jwt()->>'email','')) $$;

create or replace function kefi_is_admin() returns boolean language sql stable security definer set search_path=public as
$$ select kefi_email() = 'kefinitesh@gmail.com' $$;

create or replace function kefi_can_edit() returns boolean language sql stable security definer set search_path=public as
$$ select exists(select 1 from kefi_access a where a.email = kefi_email() and (a.can_edit or a.is_admin)) $$;

insert into kefi_access(email,num,username,can_edit,is_admin,added_by)
values('kefinitesh@gmail.com',1,'kefinitesh01',true,true,'setup') on conflict (email) do nothing;

create or replace function kefi_me()
returns table(email text,username text,num smallint,can_edit boolean,is_admin boolean)
language sql stable security definer set search_path=public as
$$ select a.email,a.username,a.num,(a.can_edit or a.is_admin),a.is_admin from kefi_access a where a.email = kefi_email() $$;

create or replace function kefi_list_access()
returns table(email text,username text,num smallint,can_edit boolean,is_admin boolean,created_at timestamptz)
language plpgsql stable security definer set search_path=public as $$
#variable_conflict use_column
begin
  if not kefi_is_admin() then raise exception 'Only kefinitesh@gmail.com can see the access list'; end if;
  return query select a.email,a.username,a.num,a.can_edit,a.is_admin,a.created_at from kefi_access a order by a.num;
end $$;

create or replace function kefi_add_access(p_email text, p_can_edit boolean default false)
returns table(email text,username text,num smallint,can_edit boolean,is_admin boolean,created_at timestamptz)
language plpgsql security definer set search_path=public as $$
#variable_conflict use_column
declare e text := lower(btrim(coalesce(p_email,''))); n int; base text;
begin
  if not kefi_is_admin() then raise exception 'Only kefinitesh@gmail.com can give access'; end if;
  if e !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' then raise exception 'Enter a valid email address'; end if;
  if exists(select 1 from kefi_access a where a.email = e) then raise exception 'That email already has access'; end if;
  select g into n from generate_series(1,99) g where g not in (select a.num from kefi_access a) order by g limit 1;
  if n is null then raise exception 'All 99 usernames are used. Remove someone first'; end if;
  base := left(regexp_replace(split_part(e,'@',1),'[^a-z0-9]','','g'),16);
  if base = '' then base := 'user'; end if;
  insert into kefi_access(email,num,username,can_edit,is_admin,added_by)
  values(e,n,base || lpad(n::text,2,'0'),coalesce(p_can_edit,false),false,kefi_email());
  return query select a.email,a.username,a.num,a.can_edit,a.is_admin,a.created_at from kefi_access a where a.email = e;
end $$;

create or replace function kefi_set_edit(p_email text, p_can_edit boolean) returns void
language plpgsql security definer set search_path=public as $$
begin
  if not kefi_is_admin() then raise exception 'Only kefinitesh@gmail.com can change edit permission'; end if;
  if lower(p_email) = 'kefinitesh@gmail.com' then raise exception 'The admin always has edit permission'; end if;
  update kefi_access set can_edit = coalesce(p_can_edit,false) where email = lower(p_email);
end $$;

create or replace function kefi_remove_access(p_email text) returns void
language plpgsql security definer set search_path=public as $$
begin
  if not kefi_is_admin() then raise exception 'Only kefinitesh@gmail.com can remove access'; end if;
  if lower(p_email) = 'kefinitesh@gmail.com' then raise exception 'The admin cannot be removed'; end if;
  delete from kefi_access where email = lower(p_email);
end $$;

revoke all on function kefi_me(), kefi_list_access(), kefi_add_access(text,boolean), kefi_set_edit(text,boolean), kefi_remove_access(text) from public, anon, authenticated;
grant execute on function kefi_me(), kefi_list_access(), kefi_add_access(text,boolean), kefi_set_edit(text,boolean), kefi_remove_access(text) to authenticated;
grant execute on function kefi_email(), kefi_is_admin(), kefi_can_edit() to anon, authenticated;

-- ===== Last-edit stamp: the server writes who edited last (last 2 digits of the username) and when =====
create or replace function kefi_stamp() returns trigger language plpgsql security definer set search_path=public as $$
declare w text;
begin
  select right(a.username,2) into w from kefi_access a where a.email = kefi_email();
  if w is not null then
    new.data := jsonb_set(coalesce(new.data,'{}'::jsonb),'{ed}',
      jsonb_build_object('w',w,'at',(extract(epoch from clock_timestamp())*1000)::bigint),true);
  end if;
  return new;
end $$;

-- ===== Clients =====
create table if not exists kefi_clients(
  id text primary key,
  data jsonb not null,
  updated_at timestamptz not null default now()
);
alter table kefi_clients enable row level security;
drop policy if exists "kefi open access"   on kefi_clients;
drop policy if exists "kefi clients read"  on kefi_clients;
drop policy if exists "kefi clients add"   on kefi_clients;
drop policy if exists "kefi clients change" on kefi_clients;
drop policy if exists "kefi clients remove" on kefi_clients;
create policy "kefi clients read"   on kefi_clients for select to anon, authenticated using (true);
create policy "kefi clients add"    on kefi_clients for insert to authenticated with check (kefi_can_edit());
create policy "kefi clients change" on kefi_clients for update to authenticated using (kefi_can_edit()) with check (kefi_can_edit());
create policy "kefi clients remove" on kefi_clients for delete to authenticated using (kefi_can_edit());
drop trigger if exists kefi_stamp on kefi_clients;
create trigger kefi_stamp before insert or update on kefi_clients for each row execute function kefi_stamp();

-- ===== Files bucket: public to view, edit permission to change =====
insert into storage.buckets(id,name,public,file_size_limit)
values('kefi-hub','kefi-hub',true,52428800) on conflict (id) do update set public=true;
drop policy if exists "kefi files read"   on storage.objects;
drop policy if exists "kefi files add"    on storage.objects;
drop policy if exists "kefi files change" on storage.objects;
drop policy if exists "kefi files remove" on storage.objects;
create policy "kefi files read"   on storage.objects for select to anon, authenticated using (bucket_id='kefi-hub');
create policy "kefi files add"    on storage.objects for insert to authenticated with check (bucket_id='kefi-hub' and kefi_can_edit());
create policy "kefi files change" on storage.objects for update to authenticated using (bucket_id='kefi-hub' and kefi_can_edit());
create policy "kefi files remove" on storage.objects for delete to authenticated using (bucket_id='kefi-hub' and kefi_can_edit());

-- ===== World chat (anyone can talk, as before) =====
create table if not exists kefi_chat(
  id bigint generated always as identity primary key,
  uid text not null,
  name text not null check (char_length(name) between 1 and 40),
  text text not null check (char_length(text) between 1 and 500),
  created_at timestamptz not null default now()
);
create index if not exists kefi_chat_created_idx on kefi_chat(created_at);
alter table kefi_chat enable row level security;
drop policy if exists "kefi chat read"  on kefi_chat;
drop policy if exists "kefi chat write" on kefi_chat;
drop policy if exists "kefi chat prune" on kefi_chat;
create policy "kefi chat read"  on kefi_chat for select to anon, authenticated using (true);
create policy "kefi chat write" on kefi_chat for insert to anon, authenticated with check (true);
create policy "kefi chat prune" on kefi_chat for delete to anon, authenticated using (created_at < now() - interval '30 days');

-- ===== Gemini sparkle remover presets: public to view, edit permission to change =====
create table if not exists kefi_presets(
  id text primary key,
  data jsonb not null,
  updated_at timestamptz not null default now()
);
alter table kefi_presets enable row level security;
drop policy if exists "kefi presets open access" on kefi_presets;
drop policy if exists "kefi presets read"   on kefi_presets;
drop policy if exists "kefi presets add"    on kefi_presets;
drop policy if exists "kefi presets change" on kefi_presets;
drop policy if exists "kefi presets remove" on kefi_presets;
create policy "kefi presets read"   on kefi_presets for select to anon, authenticated using (true);
create policy "kefi presets add"    on kefi_presets for insert to authenticated with check (kefi_can_edit());
create policy "kefi presets change" on kefi_presets for update to authenticated using (kefi_can_edit()) with check (kefi_can_edit());
create policy "kefi presets remove" on kefi_presets for delete to authenticated using (kefi_can_edit());
drop trigger if exists kefi_stamp on kefi_presets;
create trigger kefi_stamp before insert or update on kefi_presets for each row execute function kefi_stamp();

-- =====================================================================================
-- ===== SIGN-UP WITH PASSWORD + MEMBER APPROVAL (no confirmation email, no code) =====
-- Needs ONE dashboard setting: Authentication -> Sign In / Providers -> Email -> turn OFF "Confirm email".
-- Username = letters/digits you choose + a unique 2-LETTER code (a-z), e.g. nitesh + ab = niteshab.
-- A new sign-up becomes a pending request. Only existing members see and answer requests.
-- =====================================================================================
alter table kefi_access add column if not exists code text;
alter table kefi_access alter column num drop not null;
do $$ begin
  if not exists(select 1 from pg_constraint where conname='kefi_access_code_fmt') then
    alter table kefi_access add constraint kefi_access_code_fmt check (code is null or code ~ '^[a-z]{2}$');
  end if;
end $$;
create unique index if not exists kefi_access_code_uq on kefi_access(code) where code is not null;

create table if not exists kefi_requests(
  email text primary key check (email = lower(email)),
  base text not null check (base ~ '^[a-z0-9]{3,16}$'),
  code text not null check (code ~ '^[a-z]{2}$'),
  status text not null default 'pending' check (status in ('pending','rejected')),
  created_at timestamptz not null default now()
);
create unique index if not exists kefi_requests_code_uq on kefi_requests(code) where status='pending';
create unique index if not exists kefi_requests_name_uq on kefi_requests((base||code)) where status='pending';
alter table kefi_requests enable row level security;
revoke all on kefi_requests from anon, authenticated;

create or replace function kefi_is_member() returns boolean language sql stable security definer set search_path=public as
$$ select exists(select 1 from kefi_access a where a.email = kefi_email()) $$;

-- Is this username + 2-letter code free? (callable before sign-up so nobody is created for nothing)
drop function if exists kefi_name_free(text,text);
create or replace function kefi_name_free(p_base text, p_code text) returns text
language plpgsql stable security definer set search_path=public as $$
declare b text := lower(btrim(coalesce(p_base,''))); c text := lower(btrim(coalesce(p_code,'')));
begin
  if b !~ '^[a-z0-9]{3,16}$' then return 'Username must be 3-16 letters or numbers.'; end if;
  if c !~ '^[a-z]{2}$' then return 'The last two characters must be 2 letters (a-z).'; end if;
  if exists(select 1 from kefi_access a where a.code = c or a.username = b||c) then return 'That 2-letter code or username is already taken.'; end if;
  if exists(select 1 from kefi_requests r where r.status='pending' and (r.code = c or r.base||r.code = b||c)) then return 'That 2-letter code or username is already taken.'; end if;
  return 'ok';
end $$;

-- A signed-in new person asks to join. Already a member? nothing to do.
drop function if exists kefi_request_access(text,text);
create or replace function kefi_request_access(p_base text, p_code text) returns text
language plpgsql security definer set search_path=public as $$
declare e text := kefi_email(); b text := lower(btrim(coalesce(p_base,''))); c text := lower(btrim(coalesce(p_code,''))); r text;
begin
  if e = '' then raise exception 'Sign in first'; end if;
  if exists(select 1 from kefi_access a where a.email = e) then return 'member'; end if;
  delete from kefi_requests where email = e;
  r := kefi_name_free(b,c);
  if r <> 'ok' then raise exception '%', r; end if;
  insert into kefi_requests(email,base,code) values(e,b,c);
  return 'pending';
end $$;

-- What is my own request status? (pending / rejected / none)
drop function if exists kefi_my_request();
create or replace function kefi_my_request()
returns table(status text, username text) language sql stable security definer set search_path=public as
$$ select r.status, r.base||r.code from kefi_requests r where r.email = kefi_email() $$;

-- Members only: see pending requests
drop function if exists kefi_list_requests();
create or replace function kefi_list_requests()
returns table(email text, username text, created_at timestamptz) language plpgsql stable security definer set search_path=public as $$
#variable_conflict use_column
begin
  if not kefi_is_member() then raise exception 'Members only'; end if;
  return query select r.email, r.base||r.code, r.created_at from kefi_requests r where r.status='pending' order by r.created_at;
end $$;

-- Members only: approve (becomes a member, view only). Only the admin can also switch on edit permission.
drop function if exists kefi_approve(text,boolean);
create or replace function kefi_approve(p_email text, p_can_edit boolean default false) returns void
language plpgsql security definer set search_path=public as $$
declare e text := lower(btrim(coalesce(p_email,''))); r kefi_requests%rowtype;
begin
  if not kefi_is_member() then raise exception 'Members only'; end if;
  select * into r from kefi_requests q where q.email = e and q.status='pending';
  if not found then raise exception 'That request is no longer pending'; end if;
  insert into kefi_access(email,code,username,can_edit,is_admin,added_by)
  values(e, r.code, r.base||r.code, (kefi_is_admin() and coalesce(p_can_edit,false)), false, kefi_email());
  delete from kefi_requests where email = e;
end $$;

-- Members only: decline
drop function if exists kefi_reject(text);
create or replace function kefi_reject(p_email text) returns void
language plpgsql security definer set search_path=public as $$
begin
  if not kefi_is_member() then raise exception 'Members only'; end if;
  update kefi_requests set status='rejected' where email = lower(btrim(coalesce(p_email,''))) and status='pending';
end $$;

-- Updated member lookups: they now also return the 2-letter code (or the old 2 digits for older members)
drop function if exists kefi_me();
create or replace function kefi_me()
returns table(email text,username text,num smallint,can_edit boolean,is_admin boolean,code text)
language sql stable security definer set search_path=public as
$$ select a.email,a.username,a.num,(a.can_edit or a.is_admin),a.is_admin,coalesce(a.code,lpad(a.num::text,2,'0')) from kefi_access a where a.email = kefi_email() $$;

drop function if exists kefi_list_access();
create or replace function kefi_list_access()
returns table(email text,username text,num smallint,can_edit boolean,is_admin boolean,created_at timestamptz,code text)
language plpgsql stable security definer set search_path=public as $$
#variable_conflict use_column
begin
  if not kefi_is_admin() then raise exception 'Only kefinitesh@gmail.com can see the access list'; end if;
  return query select a.email,a.username,a.num,a.can_edit,a.is_admin,a.created_at,coalesce(a.code,lpad(a.num::text,2,'0')) from kefi_access a order by a.created_at;
end $$;

revoke all on function kefi_me(), kefi_list_access(), kefi_request_access(text,text), kefi_my_request(), kefi_list_requests(), kefi_approve(text,boolean), kefi_reject(text) from public, anon, authenticated;
grant execute on function kefi_me(), kefi_list_access(), kefi_request_access(text,text), kefi_my_request(), kefi_list_requests(), kefi_approve(text,boolean), kefi_reject(text) to authenticated;
grant execute on function kefi_name_free(text,text), kefi_is_member() to anon, authenticated;


-- =====================================================================================
-- ===== SaveTube website list (the chips under the downloader): everyone can see, ONLY kefinitesh@gmail.com can add or delete =====
-- =====================================================================================
create table if not exists kefi_sites(
  id text primary key,
  name text not null check (char_length(name) between 1 and 40),
  url text not null check (url ~* '^https?://[^ ]+$'),
  sort int not null default 0,
  created_at timestamptz not null default now()
);
alter table kefi_sites enable row level security;
drop policy if exists "kefi sites read"   on kefi_sites;
drop policy if exists "kefi sites add"    on kefi_sites;
drop policy if exists "kefi sites change" on kefi_sites;
drop policy if exists "kefi sites remove" on kefi_sites;
create policy "kefi sites read"   on kefi_sites for select to anon, authenticated using (true);
create policy "kefi sites add"    on kefi_sites for insert to authenticated with check (kefi_is_admin());
create policy "kefi sites change" on kefi_sites for update to authenticated using (kefi_is_admin()) with check (kefi_is_admin());
create policy "kefi sites remove" on kefi_sites for delete to authenticated using (kefi_is_admin());
insert into kefi_sites(id,name,url,sort) values
 ('d0','YouTube','https://www.youtube.com',1),('d1','Instagram','https://www.instagram.com',2),('d2','Facebook','https://www.facebook.com',3),
 ('d3','TikTok','https://www.tiktok.com',4),('d4','Reddit','https://www.reddit.com',5),('d5','Pinterest','https://www.pinterest.com',6),
 ('d6','Threads','https://www.threads.net',7),('d7','Dailymotion','https://www.dailymotion.com',8)
on conflict (id) do nothing;
