-- Tabela única de variáveis do CC (user / channel / server / message).
create table if not exists public.cc_vars (
  scope      text        not null check (scope in ('user', 'channel', 'server', 'message')),
  scope_id   text        not null,          -- id do usuário / canal / servidor / mensagem
  name       text        not null,          -- nome da variável em minúsculas (ex.: 'hpmáximo')
  value      text        not null default '',
  updated_at timestamptz not null default now(),
  primary key (scope, scope_id, name)
);

alter table public.cc_vars enable row level security;   -- sem policies: só a service_role acessa

-- Projetos Supabase exigem GRANT explícito para o PostgREST (novos desde 30/05/2026; existentes a partir de 30/10/2026).
grant select, insert, update, delete on public.cc_vars to service_role;

-- Importação manual dos dados dos players (exemplo):
-- insert into public.cc_vars (scope, scope_id, name, value) values
--   ('user', '123456789012345678', 'hp', '3200'),
--   ('user', '123456789012345678', 'chakra', '1600')
-- on conflict (scope, scope_id, name) do update set value = excluded.value;

-- Arsenal permanente: comandos (.json do CC) aprovados e importados pelo dono com `!importar comando`.
create table if not exists public.cc_arsenal (
  token     text        primary key,            -- token do comando (importar de novo com o mesmo token = atualizar)
  filename  text        not null default '',
  payload   jsonb       not null,               -- o JSON do comando, no formato exportado pelo CC
  added_by  text        not null default '',    -- id Discord de quem importou
  added_at  timestamptz not null default now()
);
alter table public.cc_arsenal enable row level security;   -- sem policies: só a service_role acessa
grant select, insert, update, delete on public.cc_arsenal to service_role;


-- v2
-- v2: índice para ranking, updated_at automático e acesso restrito ao bot
create index if not exists cc_vars_scope_name_idx on public.cc_vars (scope, name);

create or replace function public.cc_touch() returns trigger
language plpgsql set search_path = '' as $$
begin new.updated_at = now(); return new; end $$;

drop trigger if exists cc_vars_touch on public.cc_vars;
create trigger cc_vars_touch before update on public.cc_vars
  for each row execute function public.cc_touch();

revoke all on public.cc_vars    from anon, authenticated;
revoke all on public.cc_arsenal from anon, authenticated;
grant select, insert, update, delete on public.cc_vars    to service_role;
grant select, insert, update, delete on public.cc_arsenal to service_role;

-- opcional: visão só de leitura para a staff conferir os players (1 linha por player)
create or replace view public.v_players with (security_invoker = true) as
select scope_id as user_id,
       max(value) filter (where name = 'nome')        as nome,
       max(value) filter (where name = 'clan')        as clan,
       max(value) filter (where name = 'raca')        as raca,
       max(value) filter (where name = 'alignment')   as alignment,
       max(value) filter (where name = 'limiteatual') as limite_atual,
       max(value) filter (where name = 'xp')          as xp,
       max(value) filter (where name = 'nivel')       as nivel,
       max(value) filter (where name = 'hp')          as hp,
       max(value) filter (where name = 'chakra')      as chakra,
       max(value) filter (where name = 'hpmaximo')    as hp_maximo,
       max(value) filter (where name = 'chmaximo')    as chakra_maximo,
       max(value) filter (where name = 'defesa')      as defesa,
       max(value) filter (where name = 'danoextra')   as dano_extra,
       max(value) filter (where name = 'sryo')        as sryo,
       max(value) filter (where name = 's-token')     as s_token,
       max(value) filter (where name = 'essencias')   as essencias,
       max(value) filter (where name = 'doces')       as doces
from public.cc_vars
where scope = 'user'
group by scope_id;
revoke all on public.v_players from anon, authenticated;
grant select on public.v_players to service_role;
