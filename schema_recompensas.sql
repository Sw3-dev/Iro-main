-- schema_recompensas.sql: recompensas programadas de evento (recompensas.py, comando !recompensar).
-- Rodar UMA vez no SQL Editor do Supabase (pode rodar de novo sem perder dados).
-- O ID (001-999) é calculado pelo bot: o menor número livre. Mostrado com zeros à esquerda (007).

create table if not exists public.recompensas (
  id          smallint primary key check (id between 1 and 999),
  guild_id    text not null,
  nome        text not null,                       -- nome do evento
  stoken      bigint not null default 0 check (stoken >= 0),
  sryo        bigint not null default 0 check (sryo >= 0),
  xp          bigint not null default 0 check (xp >= 0),
  ryo         bigint not null default 0 check (ryo >= 0),
  criado_por  text,
  criado_em   timestamptz not null default now()
);

-- Quem já recebeu cada recompensa (o bot recusa repetir). Apagar a recompensa apaga o histórico.
create table if not exists public.recompensas_recebidas (
  recompensa_id smallint not null references public.recompensas(id) on delete cascade,
  user_id       text not null,
  recebido_em   timestamptz not null default now(),
  primary key (recompensa_id, user_id)
);

alter table public.recompensas enable row level security;
alter table public.recompensas_recebidas enable row level security;
revoke all on public.recompensas from anon, authenticated;
revoke all on public.recompensas_recebidas from anon, authenticated;
grant select, insert, update, delete on public.recompensas to service_role;
grant select, insert, update, delete on public.recompensas_recebidas to service_role;

notify pgrst, 'reload schema';
