-- scripts/s3a/rollback_20261205_s3a_degustacao.sql
--
-- Desfaz supabase/migrations/20261205_s3a_degustacao.sql. Só com o ok do Rafael.
--
-- ANTES: desfaça os acertos que moveram cards para a Degustação
-- (`python -m scripts.s3a_levar_compradores_de_kit --desfazer <arquivo>`). Com card no funil
-- esta reversão PARA e não altera nada: apagar o funil deixaria os cards sem quadro.
--
-- Atenção: as colunas `sales.tipo` e `sales.tipo_fonte` são apagadas com o que tiverem
-- (inclusive correção feita pelo vendedor). Guarde antes, se for o caso:
--   \copy (select id, tipo, tipo_fonte from sales where tipo is not null) to 'sales_tipo.csv' csv header
--
-- Rodar ANTES de voltar o código (o código antigo não conhece o funil nem as colunas).

begin;
set local lock_timeout = '5s';
set local role postgres;

do $$
declare
  v_cards integer;
begin
  select count(*) into v_cards
    from public.deals
   where pipeline_id = '28512569-84d4-4319-ac3d-d4eef6843027'::uuid;
  if v_cards > 0 then
    raise exception 'João - Degustação ainda tem % card(s): desfaça os acertos antes', v_cards;
  end if;
end $$;

-- Kit volta a ser reconhecido pela descrição (estado de 20261006b_lead_timeline_triggers.sql).
create or replace function public.fn_lead_events_venda_metadata(p_sale public.sales)
returns jsonb language sql stable as $$
  select jsonb_build_object(
    'sale_id', p_sale.id,
    'valor', p_sale.value,
    'produto', p_sale.product,
    'origin', p_sale.origin,
    'status', p_sale.status,
    'sold_by', p_sale.sold_by,
    'bling_account', p_sale.bling_account,
    'bling_order_number', p_sale.bling_order_number,
    'deal_id', p_sale.deal_id,
    'kit', exists (select 1 from public.sale_items i
                    where i.sale_id = p_sale.id and i.descricao ilike '%kit degust%'))
$$;

create or replace function public.fn_lead_events_sale_items_kit()
returns trigger language plpgsql security definer set search_path = public, pg_temp as $$
declare
  v_sale uuid;
  v_kit boolean;
begin
  if tg_op = 'UPDATE' then
    if new.descricao is not distinct from old.descricao and new.sale_id is not distinct from old.sale_id then
      return null;
    end if;
  end if;
  if tg_op = 'DELETE' then
    v_sale := old.sale_id;
  else
    v_sale := new.sale_id;
  end if;
  if v_sale is null then
    return null;
  end if;
  begin
    v_kit := exists (select 1 from public.sale_items i
                      where i.sale_id = v_sale and i.descricao ilike '%kit degust%');
    update public.lead_events e
       set metadata = coalesce(e.metadata, '{}'::jsonb) || jsonb_build_object('kit', v_kit)
     where e.dedupe_key in ('venda:' || v_sale, 'venda_cancelada:' || v_sale)
       and (e.metadata->'kit') is distinct from to_jsonb(v_kit);
  exception when others then
    raise warning 'fn_lead_events_sale_items_kit: %', sqlerrm;
  end;
  return null;
end $$;

revoke execute on function public.fn_lead_events_sale_items_kit() from public, anon, authenticated;

drop trigger if exists trg_lead_events_sale_items_kit on public.sale_items;
create trigger trg_lead_events_sale_items_kit
  after insert or delete or update of descricao
  on public.sale_items
  for each row execute function public.fn_lead_events_sale_items_kit();

drop function if exists public.fn_bling_produto_e_kit(bigint);

alter table public.sales drop constraint if exists sales_tipo_fonte_check;
alter table public.sales drop constraint if exists sales_tipo_check;
alter table public.sales drop column if exists tipo_fonte;
alter table public.sales drop column if exists tipo;

delete from public.pipeline_stages where pipeline_id = '28512569-84d4-4319-ac3d-d4eef6843027'::uuid;
delete from public.pipelines where id = '28512569-84d4-4319-ac3d-d4eef6843027'::uuid;

commit;

notify pgrst, 'reload schema';

-- Observação: `metadata.kit` dos eventos de venda gravados enquanto a migração esteve aplicada
-- fica como está (calculado pelos ids). Só é recalculado quando os itens da venda mudarem.
