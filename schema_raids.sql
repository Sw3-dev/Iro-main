-- schema_raids.sql: bosses das raids (raids.py). Rodar UMA vez no SQL Editor do Supabase (pode rodar de novo sem perder dados).
-- Vários bosses ativos no mesmo canal são permitidos; cada boss tem o seu painel (painel_channel_id / painel_message_id).
-- Depois de RESTAURAR um backup (tools/restaurar_backup.py) rode também o setval do fim deste arquivo.

create table if not exists public.raid_bosses (
  id                 bigserial primary key,
  guild_id           text not null,
  channel_id         text not null,            -- canal onde a raid acontece
  nome               text not null,
  hp                 bigint not null default 0,
  hp_max             bigint not null default 0,
  escudos            integer not null default 0,
  escudos_max        integer not null default 0,
  imagem             text,
  painel_channel_id  text,
  painel_message_id  text,
  ativo              boolean not null default true,
  criado_por         text,
  criado_em          timestamptz not null default now(),
  atualizado_em      timestamptz not null default now()
);

create index if not exists raid_bosses_canal_idx on public.raid_bosses (guild_id, channel_id, ativo);

alter table public.raid_bosses enable row level security;
revoke all on public.raid_bosses from anon, authenticated;
grant select, insert, update, delete on public.raid_bosses to service_role;
grant usage, select on sequence public.raid_bosses_id_seq to service_role;

notify pgrst, 'reload schema';

-- Só depois de restaurar um backup (a restauração grava os ids antigos e não avança a sequência):
-- select setval(pg_get_serial_sequence('public.raid_bosses', 'id'), greatest((select coalesce(max(id), 1) from public.raid_bosses), 1));
