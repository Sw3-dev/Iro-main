-- Execute depois da migração 20261209000057_equipes.sql da loja.
-- Substitui o rascunho docs/sql/squad_convites.sql que usava ninja_fichas.equipe.
begin;

-- Tabela exclusiva dos convites do Discord. As equipes são as mesmas do site.
create table if not exists public.iro_squad_convites (
  id bigint generated always as identity primary key,
  equipe_id bigint not null references public.equipes(id) on delete cascade,
  convidou uuid not null references public.profiles(id) on delete cascade,
  convidado uuid not null references public.profiles(id) on delete cascade,
  servidor text not null,
  criado_em timestamptz not null,
  expira_em timestamptz not null,
  status text not null default 'pendente' check (status in ('pendente', 'expirado')),
  check (convidou <> convidado and expira_em > criado_em)
);

alter table public.iro_squad_convites enable row level security;
revoke all on public.iro_squad_convites from public, anon, authenticated;
create index if not exists iro_squad_convites_destino
  on public.iro_squad_convites (convidado, servidor, id desc);
create index if not exists iro_squad_convites_expiracao
  on public.iro_squad_convites (expira_em) where status = 'pendente';

create or replace function public.iro_squad_convite(
  p_acao text,
  p_servidor text default null,
  p_autor text default null,
  p_destino text default null
)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  validade constant interval := interval '10 minutes';
  autor uuid;
  destino uuid;
  equipe bigint;
  nome_equipe text;
  equipe_destino text;
  discord_convidou text;
  convite public.iro_squad_convites%rowtype;
  agora timestamptz;
begin
  if p_acao is null or p_acao not in ('enviar', 'aceitar', 'recusar', 'expirar') then
    raise exception 'Ação de convite inválida';
  end if;

  -- Serializa os convites do bot. As inclusões do site e do bot compartilham
  -- a trava da linha da equipe e a restrição única em equipe_membros.jogador_id.
  perform pg_catalog.pg_advisory_xact_lock(20261209, 14);
  agora := clock_timestamp();

  with expirados as (
    update public.iro_squad_convites set status = 'expirado'
    where status = 'pendente' and expira_em <= agora
    returning *
  )
  insert into public.audit_log (ator_id, acao, alvo_tabela, alvo_id, dados_depois, created_at)
  select convidado, 'squad_convite_expirado', 'iro_squad_convites', id::text,
         to_jsonb(expirados) || jsonb_build_object(
           'jogador_id', convidado, 'nome_convidado', public.equipe_nome_jogador(convidado),
           'nome_convidou', public.equipe_nome_jogador(convidou)), expira_em
  from expirados;

  if p_acao = 'expirar' then
    return jsonb_build_object('status', 'ok');
  end if;

  select id into autor from public.profiles where discord_id = p_autor;
  if autor is null then
    return jsonb_build_object('status', 'autor_sem_conta');
  end if;

  if p_acao = 'enviar' then
    select id into destino from public.profiles where discord_id = p_destino;
    if destino is null then
      return jsonb_build_object('status', 'destino_sem_conta');
    end if;
    if autor = destino then
      return jsonb_build_object('status', 'mesma_pessoa');
    end if;
  else
    destino := autor;
    select c.* into convite from public.iro_squad_convites c
    where c.servidor = p_servidor and c.convidado = autor and c.status = 'pendente'
    order by c.id desc limit 1;
    if not found then
      if exists (select 1 from public.iro_squad_convites c
                 where c.servidor = p_servidor and c.convidado = autor and c.status = 'expirado') then
        return jsonb_build_object('status', 'expirado');
      end if;
      return jsonb_build_object('status', 'sem_convite');
    end if;

    if p_acao = 'recusar' then
      select discord_id into discord_convidou from public.profiles where id = convite.convidou;
      delete from public.iro_squad_convites where id = convite.id;
      insert into public.audit_log (ator_id, acao, alvo_tabela, alvo_id, dados_depois)
      values (autor, 'squad_convite_recusado', 'iro_squad_convites', convite.id::text,
              to_jsonb(convite) || jsonb_build_object('status', 'recusado',
                'jogador_id', autor, 'nome_convidado', public.equipe_nome_jogador(autor),
                'nome_convidou', public.equipe_nome_jogador(convite.convidou)));
      return jsonb_build_object('status', 'recusado', 'convidou', discord_convidou);
    end if;
  end if;

  select e.nome into equipe_destino
  from public.equipe_membros m join public.equipes e on e.id = m.equipe_id
  where m.jogador_id = destino;
  if found then
    return jsonb_build_object('status', 'ja_tem_equipe', 'equipe', equipe_destino);
  end if;

  if p_acao = 'enviar' then
    select equipe_id into equipe from public.equipe_membros where jogador_id = autor;
    if equipe is null then
      insert into public.equipes (nome, criado_por)
      select left('Equipe de ' || nome_ninja, 40), autor from public.profiles where id = autor
      returning id into equipe;
      insert into public.equipe_membros (equipe_id, tipo, jogador_id, adicionado_por)
      values (equipe, 'jogador', autor, autor) on conflict (jogador_id) do nothing;
      if not found then
        delete from public.equipes where id = equipe;
        select equipe_id into equipe from public.equipe_membros where jogador_id = autor;
      else
        insert into public.audit_log (ator_id, acao, alvo_tabela, alvo_id, dados_depois)
        select autor, 'equipe_criada', 'equipes', id::text, jsonb_build_object('equipe', nome, 'jogador_id', autor)
        from public.equipes where id = equipe;
      end if;
    end if;
  else
    equipe := convite.equipe_id;
  end if;

  select nome into nome_equipe from public.equipes where id = equipe for update;
  if not found or not exists (
    select 1 from public.equipe_membros
    where equipe_id = equipe and jogador_id = coalesce(convite.convidou, autor)
  ) then
    delete from public.iro_squad_convites where id = convite.id;
    return jsonb_build_object('status', 'equipe_mudou');
  end if;

  -- Confere o prazo também após esperar a trava da equipe.
  if p_acao = 'aceitar' and convite.expira_em <= clock_timestamp() then
    update public.iro_squad_convites set status = 'expirado' where id = convite.id;
    insert into public.audit_log (ator_id, acao, alvo_tabela, alvo_id, dados_depois, created_at)
    values (autor, 'squad_convite_expirado', 'iro_squad_convites', convite.id::text,
            to_jsonb(convite) || jsonb_build_object('status', 'expirado',
              'jogador_id', autor, 'nome_convidado', public.equipe_nome_jogador(autor),
              'nome_convidou', public.equipe_nome_jogador(convite.convidou)), convite.expira_em);
    return jsonb_build_object('status', 'expirado');
  end if;

  if (select count(*) from public.equipe_membros where equipe_id = equipe) >= public.equipe_max_membros() then
    return jsonb_build_object('status', 'cheio', 'equipe', nome_equipe, 'limite', public.equipe_max_membros());
  end if;

  if p_acao = 'enviar' then
    delete from public.iro_squad_convites
    where servidor = p_servidor and equipe_id = equipe and convidado = destino and status = 'pendente';
    agora := clock_timestamp();
    insert into public.iro_squad_convites (equipe_id, convidou, convidado, servidor, criado_em, expira_em)
    values (equipe, autor, destino, p_servidor, agora, agora + validade)
    returning * into convite;
    insert into public.audit_log (ator_id, acao, alvo_tabela, alvo_id, dados_depois)
    values (autor, 'squad_convite_enviado', 'iro_squad_convites', convite.id::text,
            to_jsonb(convite) || jsonb_build_object('equipe', nome_equipe, 'jogador_id', destino,
              'nome_convidado', public.equipe_nome_jogador(destino), 'nome_convidou', public.equipe_nome_jogador(autor)));
    return jsonb_build_object('status', 'enviado', 'equipe', nome_equipe);
  end if;

  insert into public.equipe_membros (equipe_id, tipo, jogador_id, adicionado_por)
  values (equipe, 'jogador', autor, convite.convidou) on conflict (jogador_id) do nothing;
  if not found then
    select e.nome into equipe_destino
    from public.equipe_membros m join public.equipes e on e.id = m.equipe_id
    where m.jogador_id = autor;
    return jsonb_build_object('status', 'ja_tem_equipe', 'equipe', equipe_destino);
  end if;
  delete from public.iro_squad_convites where convidado = autor;
  insert into public.audit_log (ator_id, acao, alvo_tabela, alvo_id, dados_depois)
  values (autor, 'squad_convite_aceito', 'iro_squad_convites', convite.id::text,
          to_jsonb(convite) || jsonb_build_object('status', 'aceito', 'equipe', nome_equipe,
            'jogador_id', autor, 'nome_convidado', public.equipe_nome_jogador(autor),
            'nome_convidou', public.equipe_nome_jogador(convite.convidou)));
  return jsonb_build_object('status', 'aceito', 'equipe', nome_equipe);
end;
$$;

revoke all on function public.iro_squad_convite(text, text, text, text) from public, anon, authenticated;
grant execute on function public.iro_squad_convite(text, text, text, text) to service_role;

notify pgrst, 'reload schema';
commit;
