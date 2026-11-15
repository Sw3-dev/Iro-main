-- schema v3 (rework): variáveis do CC em tabelas separadas.
--   player_status  uma linha por player, uma coluna `text` por variável de status (+ id e nomes)
--   player_vars    uma linha por player, jsonb com todas as outras variáveis de usuário
--   channel_vars   variáveis de canal  (channel_id, name, value)
--   server_vars    variáveis de servidor (guild_id, name, value)
--   message_vars   variáveis de mensagem (message_id, name, value)
--   (o antigo cc_vars só é lido pela migração da parte 7; depois dela pode ser apagado)
--
-- COMO RODAR: com o bot DESLIGADO, uma vez, no SQL Editor do Supabase. O editor roda tudo numa transação: se algo
-- falhar, nada é aplicado. As partes 1-6 podem ser re-executadas; a parte 7 (migração) deve ser rodada uma vez só,
-- antes de ligar o bot com STORE=split (ela copia o cc_vars; rodar de novo depois sobrescreveria dados novos).
-- A lista de colunas é a de STATUS_COLS em ccpy/splitstore.py: para mover outra variável para coluna, acrescente
-- lá e aqui (o tests/test_splitstore.py avisa se as duas listas divergirem).

-- ============ 1. função de updated_at (já existe no schema v2; recriada por segurança) ============
create or replace function public.cc_touch() returns trigger
language plpgsql set search_path = '' as $$
begin new.updated_at = now(); return new; end $$;

-- ============ 2. player_status ============
create table if not exists public.player_status (
  user_id      text        primary key,
  username     text,
  display_name text,
  updated_at   timestamptz not null default now()
);
alter table public.player_status
  add column if not exists alignment text,
  add column if not exists alignmenttitulo text,
  add column if not exists cchextra1 text,
  add column if not exists cchextra2 text,
  add column if not exists cchextrag text,
  add column if not exists cdanextra1 text,
  add column if not exists cdanextra2 text,
  add column if not exists cdanextrag text,
  add column if not exists chakra text,
  add column if not exists chakra_maximo text,
  add column if not exists chakra_maximo_base text,
  add column if not exists chakraeremitaativo text,
  add column if not exists chakraextra text,
  add column if not exists chakrasabio text,
  add column if not exists chpextra1 text,
  add column if not exists chpextra2 text,
  add column if not exists chpextrag text,
  add column if not exists clan text,
  add column if not exists corbarrastatus text,
  add column if not exists danoextra text,
  add column if not exists defesa text,
  add column if not exists defesamax text,
  add column if not exists defextra1 text,
  add column if not exists defextra2 text,
  add column if not exists defextrag text,
  add column if not exists doces text,
  add column if not exists essencias text,
  add column if not exists fotodorgshinobi text,
  add column if not exists hp text,
  add column if not exists hp_maximo text,
  add column if not exists hp_maximo_base text,
  add column if not exists hpextra text,
  add column if not exists metadechakramax text,
  add column if not exists modo1 text,
  add column if not exists modo2 text,
  add column if not exists modo3 text,
  add column if not exists mododois text,
  add column if not exists modog text,
  add column if not exists modogigante text,
  add column if not exists modotres text,
  add column if not exists modoum text,
  add column if not exists nivel text,
  add column if not exists nome text,
  add column if not exists olho text,
  add column if not exists raca text,
  add column if not exists racadesc text,
  add column if not exists rolldef text,
  add column if not exists rolldefadd text,
  add column if not exists rollofe text,
  add column if not exists rollofeadd text,
  add column if not exists s_token text,
  add column if not exists sryo text,
  add column if not exists subs text,
  add column if not exists umquartochakramax text,
  add column if not exists xp text,
  add column if not exists xpboost text;

-- ============ 3. player_vars, channel_vars, server_vars ============
create table if not exists public.player_vars (
  user_id    text        primary key references public.player_status (user_id) on delete cascade,
  vars       jsonb       not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);
create table if not exists public.channel_vars (
  channel_id text        not null,
  name       text        not null,
  value      text        not null default '',
  updated_at timestamptz not null default now(),
  primary key (channel_id, name)
);
create table if not exists public.server_vars (
  guild_id   text        not null,
  name       text        not null,
  value      text        not null default '',
  updated_at timestamptz not null default now(),
  primary key (guild_id, name)
);

create table if not exists public.message_vars (
  message_id text        not null,
  name       text        not null,
  value      text        not null default '',
  updated_at timestamptz not null default now(),
  primary key (message_id, name)
);

-- ============ 4. updated_at automático ============
drop trigger if exists player_status_touch on public.player_status;
create trigger player_status_touch before update on public.player_status for each row execute function public.cc_touch();
drop trigger if exists player_vars_touch on public.player_vars;
create trigger player_vars_touch before update on public.player_vars for each row execute function public.cc_touch();
drop trigger if exists channel_vars_touch on public.channel_vars;
create trigger channel_vars_touch before update on public.channel_vars for each row execute function public.cc_touch();
drop trigger if exists server_vars_touch on public.server_vars;
create trigger server_vars_touch before update on public.server_vars for each row execute function public.cc_touch();
drop trigger if exists message_vars_touch on public.message_vars;
create trigger message_vars_touch before update on public.message_vars for each row execute function public.cc_touch();

-- ============ 5. acesso: só o bot (service_role) ============
alter table public.player_status enable row level security;
alter table public.player_vars   enable row level security;
alter table public.channel_vars  enable row level security;
alter table public.server_vars   enable row level security;
alter table public.message_vars  enable row level security;
revoke all on public.player_status, public.player_vars, public.channel_vars, public.server_vars, public.message_vars from anon, authenticated;
grant select, insert, update, delete on public.player_status, public.player_vars, public.channel_vars, public.server_vars, public.message_vars to service_role;

-- ============ 6. merge atômico do jsonb (chamado pelo bot via rpc) ============
-- p_patches = {"<user_id>": {"variavel": "valor", ...}, ...}. Cria a linha de player_status se faltar e junta (||) o
-- patch ao jsonb existente, sem apagar as outras variáveis (dois comandos ao mesmo tempo não se atropelam).
create or replace function public.cc_merge_player_vars(p_patches jsonb) returns void
language plpgsql set search_path = '' as $$
begin
  insert into public.player_status (user_id)
  select k from jsonb_object_keys(p_patches) as k
  on conflict (user_id) do nothing;

  insert into public.player_vars (user_id, vars)
  select t.key, t.value from jsonb_each(p_patches) as t
  on conflict (user_id) do update set vars = public.player_vars.vars || excluded.vars;
end $$;
revoke all on function public.cc_merge_player_vars(jsonb) from public, anon, authenticated;
grant execute on function public.cc_merge_player_vars(jsonb) to service_role;

-- ============ 7. migração a partir do cc_vars e do cc_players (NÃO apaga nada) ============
-- (Depois de apagar o cc_vars e o cc_players, rode só as partes 1 a 6: pare antes deste bloco.)
-- 7a. nomes dos jogadores
insert into public.player_status (user_id, username, display_name)
select user_id, username, display_name from public.cc_players
on conflict (user_id) do update set username = excluded.username, display_name = excluded.display_name;

-- 7b. garante uma linha para todo player que tem variável
insert into public.player_status (user_id)
select distinct scope_id from public.cc_vars where scope = 'user'
on conflict (user_id) do nothing;

-- 7c. variáveis de status -> colunas
update public.player_status p set
  nome = v.nome,
  clan = v.clan,
  raca = v.raca,
  racadesc = v.racadesc,
  alignment = v.alignment,
  alignmenttitulo = v.alignmenttitulo,
  olho = v.olho,
  sryo = v.sryo,
  essencias = v.essencias,
  doces = v.doces,
  fotodorgshinobi = v.fotodorgshinobi,
  corbarrastatus = v.corbarrastatus,
  chakrasabio = v.chakrasabio,
  chakraeremitaativo = v.chakraeremitaativo,
  hp = v.hp,
  hpextra = v.hpextra,
  chakra = v.chakra,
  chakraextra = v.chakraextra,
  danoextra = v.danoextra,
  defesa = v.defesa,
  subs = v.subs,
  defesamax = v.defesamax,
  metadechakramax = v.metadechakramax,
  umquartochakramax = v.umquartochakramax,
  rolldef = v.rolldef,
  rolldefadd = v.rolldefadd,
  rollofe = v.rollofe,
  rollofeadd = v.rollofeadd,
  modoum = v.modoum,
  mododois = v.mododois,
  modotres = v.modotres,
  modogigante = v.modogigante,
  modo1 = v.modo1,
  modo2 = v.modo2,
  modo3 = v.modo3,
  modog = v.modog,
  chpextra1 = v.chpextra1,
  cchextra1 = v.cchextra1,
  cdanextra1 = v.cdanextra1,
  defextra1 = v.defextra1,
  chpextra2 = v.chpextra2,
  cchextra2 = v.cchextra2,
  cdanextra2 = v.cdanextra2,
  defextra2 = v.defextra2,
  chpextrag = v.chpextrag,
  cchextrag = v.cchextrag,
  cdanextrag = v.cdanextrag,
  defextrag = v.defextrag,
  xp = v.xp,
  nivel = v.nivel,
  xpboost = v.xpboost,
  s_token = v.s_token,
  hp_maximo = v.hp_maximo,
  hp_maximo_base = v.hp_maximo_base,
  chakra_maximo = v.chakra_maximo,
  chakra_maximo_base = v.chakra_maximo_base
from (
  select scope_id as user_id,
       max(value) filter (where name = 'nome') as nome,
       max(value) filter (where name = 'clan') as clan,
       max(value) filter (where name = 'raca') as raca,
       max(value) filter (where name = 'racadesc') as racadesc,
       max(value) filter (where name = 'alignment') as alignment,
       max(value) filter (where name = 'alignmenttitulo') as alignmenttitulo,
       max(value) filter (where name = 'olho') as olho,
       max(value) filter (where name = 'sryo') as sryo,
       max(value) filter (where name = 'essencias') as essencias,
       max(value) filter (where name = 'doces') as doces,
       max(value) filter (where name = 'fotodorgshinobi') as fotodorgshinobi,
       max(value) filter (where name = 'corbarrastatus') as corbarrastatus,
       max(value) filter (where name = 'chakrasabio') as chakrasabio,
       max(value) filter (where name = 'chakraeremitaativo') as chakraeremitaativo,
       max(value) filter (where name = 'hp') as hp,
       max(value) filter (where name = 'hpextra') as hpextra,
       max(value) filter (where name = 'chakra') as chakra,
       max(value) filter (where name = 'chakraextra') as chakraextra,
       max(value) filter (where name = 'danoextra') as danoextra,
       max(value) filter (where name = 'defesa') as defesa,
       max(value) filter (where name = 'subs') as subs,
       max(value) filter (where name = 'defesamax') as defesamax,
       max(value) filter (where name = 'metadechakramax') as metadechakramax,
       max(value) filter (where name = 'umquartochakramax') as umquartochakramax,
       max(value) filter (where name = 'rolldef') as rolldef,
       max(value) filter (where name = 'rolldefadd') as rolldefadd,
       max(value) filter (where name = 'rollofe') as rollofe,
       max(value) filter (where name = 'rollofeadd') as rollofeadd,
       max(value) filter (where name = 'modoum') as modoum,
       max(value) filter (where name = 'mododois') as mododois,
       max(value) filter (where name = 'modotres') as modotres,
       max(value) filter (where name = 'modogigante') as modogigante,
       max(value) filter (where name = 'modo1') as modo1,
       max(value) filter (where name = 'modo2') as modo2,
       max(value) filter (where name = 'modo3') as modo3,
       max(value) filter (where name = 'modog') as modog,
       max(value) filter (where name = 'chpextra1') as chpextra1,
       max(value) filter (where name = 'cchextra1') as cchextra1,
       max(value) filter (where name = 'cdanextra1') as cdanextra1,
       max(value) filter (where name = 'defextra1') as defextra1,
       max(value) filter (where name = 'chpextra2') as chpextra2,
       max(value) filter (where name = 'cchextra2') as cchextra2,
       max(value) filter (where name = 'cdanextra2') as cdanextra2,
       max(value) filter (where name = 'defextra2') as defextra2,
       max(value) filter (where name = 'chpextrag') as chpextrag,
       max(value) filter (where name = 'cchextrag') as cchextrag,
       max(value) filter (where name = 'cdanextrag') as cdanextrag,
       max(value) filter (where name = 'defextrag') as defextrag,
       max(value) filter (where name = 'xp') as xp,
       max(value) filter (where name = 'nivel') as nivel,
       max(value) filter (where name = 'xpboost') as xpboost,
       max(value) filter (where name = 's-token') as s_token,
       max(value) filter (where name = 'hpmaximo') as hp_maximo,
       max(value) filter (where name = 'hpmáximo') as hp_maximo_base,
       max(value) filter (where name = 'chmaximo') as chakra_maximo,
       max(value) filter (where name = 'chakramáximo') as chakra_maximo_base
  from public.cc_vars
  where scope = 'user'
  group by scope_id
) v
where p.user_id = v.user_id;

-- 7d. todas as outras variáveis de usuário -> jsonb
insert into public.player_vars (user_id, vars)
select scope_id, jsonb_object_agg(name, value)
from public.cc_vars
where scope = 'user' and name <> all (array['nome', 'clan', 'raca', 'racadesc', 'alignment', 'alignmenttitulo', 'olho', 'sryo', 'essencias', 'doces', 'fotodorgshinobi', 'corbarrastatus', 'chakrasabio', 'chakraeremitaativo', 'hp', 'hpextra', 'chakra', 'chakraextra', 'danoextra', 'defesa', 'subs', 'defesamax', 'metadechakramax', 'umquartochakramax', 'rolldef', 'rolldefadd', 'rollofe', 'rollofeadd', 'modoum', 'mododois', 'modotres', 'modogigante', 'modo1', 'modo2', 'modo3', 'modog', 'chpextra1', 'cchextra1', 'cdanextra1', 'defextra1', 'chpextra2', 'cchextra2', 'cdanextra2', 'defextra2', 'chpextrag', 'cchextrag', 'cdanextrag', 'defextrag', 'xp', 'nivel', 'xpboost', 's-token', 'hpmaximo', 'hpmáximo', 'chmaximo', 'chakramáximo'])
group by scope_id
on conflict (user_id) do update set vars = excluded.vars;

-- 7e. canal e servidor
insert into public.channel_vars (channel_id, name, value)
select scope_id, name, value from public.cc_vars where scope = 'channel'
on conflict (channel_id, name) do update set value = excluded.value;

insert into public.server_vars (guild_id, name, value)
select scope_id, name, value from public.cc_vars where scope = 'server'
on conflict (guild_id, name) do update set value = excluded.value;
