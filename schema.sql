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
