-- schema_levelup.sql: tabelas do embed de level-up (levelup_embed.py).
-- Rodar UMA vez no SQL Editor do Supabase (pode rodar de novo sem perder dados).
-- Sem estas tabelas o bot cai no modo provisório (cc_vars) e agora avisa a staff no chat.
-- Se já existem e o erro for PGRST205 ("not found in the schema cache"), o NOTIFY do fim resolve.

-- =====================================================================
-- PARTE EXTRA: embed de level-up (levelup_embed.py). Colunas = as de CAMPOS_CFG + canal, slot ativo e quem alterou.
-- Sem estas tabelas o bot não quebra: cai no cc_vars (modo antigo) e avisa no terminal.
-- =====================================================================
create table if not exists public.levelup_config (
  guild_id       text primary key,
  canal_id       text,
  slot_ativo     text,
  titulo         text,
  descricao      text,
  cor            integer,
  imagem         text,
  thumb          text,
  rodape         text,
  autor          text,
  mencao         boolean,
  faixa          boolean,
  atualizado_por text,
  atualizado_em  timestamptz not null default now()
);

create table if not exists public.levelup_slots (
  guild_id       text not null,
  nome           text not null,
  titulo         text,
  descricao      text,
  cor            integer,
  imagem         text,
  thumb          text,
  rodape         text,
  autor          text,
  mencao         boolean,
  faixa          boolean,
  atualizado_por text,
  atualizado_em  timestamptz not null default now(),
  primary key (guild_id, nome)
);

alter table public.levelup_config enable row level security;
alter table public.levelup_slots  enable row level security;
grant select, insert, update, delete on public.levelup_config to service_role;
grant select, insert, update, delete on public.levelup_slots  to service_role;

-- atualiza o cache da API do Supabase (evita PGRST205 logo depois de criar as tabelas)
notify pgrst, 'reload schema';
