-- Rodar no SQL Editor do Supabase ANTES de usar !additem / !edititem / !excluiritem.
-- Só acrescenta colunas; pode rodar mais de uma vez.
alter table public.leth_shop_stock add column if not exists categoria text;
alter table public.leth_shop_stock add column if not exists moeda text not null default 'sryo';
alter table public.leth_shop_stock add column if not exists descricao text;
alter table public.leth_shop_stock add column if not exists editado boolean not null default false;
alter table public.leth_shop_stock add column if not exists excluido boolean not null default false;
