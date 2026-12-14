-- Loja de Ryo (formulário avançado e consumo de itens). Rodar DEPOIS do schema_loja_admin.sql, no SQL Editor.
-- Pode rodar mais de uma vez.
alter table public.leth_shop_stock add column if not exists usos integer not null default 1;   -- 0 = infinito
alter table public.leth_shop_stock add column if not exists requisitos text;                   -- ex.: level:10,cargo:123
alter table public.leth_shop_stock add column if not exists disponivel_ate timestamptz;        -- vazio = infinito
alter table public.leth_shop_stock add column if not exists imagem text;

-- Troca o ID de um item e leva junto inventários, usos gastos e histórico (tudo ou nada).
create or replace function public.leth_trocar_item_id(p_old text, p_new text) returns void
language plpgsql set search_path = '' as $$
declare p text;
begin
  if exists (select 1 from public.leth_shop_stock where item_id = p_new) then
    raise exception 'o ID % já está em uso', p_new;
  end if;
  update public.leth_shop_stock set item_id = p_new where item_id = p_old;
  if not found then raise exception 'o item % não existe', p_old; end if;
  update public.leth_shop_log set item_id = p_new where item_id = p_old;
  foreach p in array array['leth_shop_', 'leth_uses_'] loop
    update public.player_vars
       set vars = (vars - (p || p_old)) || jsonb_build_object(p || p_new, vars -> (p || p_old))
     where vars ? (p || p_old);
  end loop;
end $$;
revoke all on function public.leth_trocar_item_id(text, text) from public, anon, authenticated;
grant execute on function public.leth_trocar_item_id(text, text) to service_role;
