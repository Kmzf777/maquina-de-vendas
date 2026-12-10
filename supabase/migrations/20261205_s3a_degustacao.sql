-- supabase/migrations/20261205_s3a_degustacao.sql
--
-- S3a (05/12/2026): funil "João - Degustação", tipo da venda e kit reconhecido pelos ids.
-- Decisões do Rafael: KIT, K1, K4, K5, K8, G1, E2, E17 e E21 (DECISOES.md da investigação).
--
-- O que faz:
--   1. Cria o funil "João - Degustação" (id fixo, do João) e as seis etapas:
--      kit_enviado, respondeu, proposta_enviada, em_atencao, fechado_ganho, fechado_perdido.
--   2. Cria `sales.tipo` ('kit' | 'pedido' | vazio = não classificada) e `sales.tipo_fonte`
--      ('itens' = calculado pelos itens | 'vendedor' = corrigido à mão).
--   3. Kit passa a ser o produto com um dos quatro ids do Bling (a mesma lista de
--      backend/app/follow_up/kit.py). A descrição do item não decide mais: muda
--      `fn_lead_events_venda_metadata` e o gatilho `trg_lead_events_sale_items_kit`.
--   4. O mesmo gatilho dos itens grava `sales.tipo` sozinho, sem passar por cima do vendedor.
--
-- O que NÃO faz: não move card, não classifica venda antiga, não toca em evento antigo. Os
-- acertos retroativos são scripts à parte (backend/scripts/s3a_*.py), cada um com simulação,
-- desfazer e ok do Rafael.
--
-- NAO E APLICADA PELO DEPLOY. Aplicar à mão, pelo psql do supabase_db, como `supabase_admin`
-- ou `postgres`: ela troca para o papel `postgres` sozinha, que é o dono das tabelas e funções.
-- O código novo aceita o banco sem ela: sem o funil, nenhum card é movido.
-- Reexecutar é seguro. Desfazer: scripts/s3a/rollback_20261205_s3a_degustacao.sql.

begin;
set local lock_timeout = '5s';
set local role postgres;

-- ── 1. FUNIL E ETAPAS ──────────────────────────────────────────────────────────────────
insert into public.pipelines (id, name, order_index, owner_user_id, is_universal)
values ('28512569-84d4-4319-ac3d-d4eef6843027', 'João - Degustação', 0,
        '1c3c78ed-ef47-4dca-9a63-2052f28e8fd6', false)
on conflict (id) do nothing;

insert into public.pipeline_stages (pipeline_id, key, label, dot_color, order_index, is_protected)
select '28512569-84d4-4319-ac3d-d4eef6843027'::uuid, v.key, v.label, v.dot_color,
       v.order_index, v.is_protected
  from (values
    ('kit_enviado', 'Kit enviado', '#e07a7a', 0, false),
    ('respondeu', 'Em conversa', '#d4a04a', 1, false),
    ('proposta_enviada', 'Proposta enviada', '#9b7abf', 2, false),
    ('em_atencao', 'Em atenção', '#c9457b', 3, false),
    ('fechado_ganho', 'Ganho', '#5aad65', 4, true),
    ('fechado_perdido', 'Perdido', '#9ca3af', 5, true)
  ) as v(key, label, dot_color, order_index, is_protected)
 where not exists (
   select 1 from public.pipeline_stages s
    where s.pipeline_id = '28512569-84d4-4319-ac3d-d4eef6843027'::uuid and s.key = v.key);

-- ── 2. TIPO DA VENDA ───────────────────────────────────────────────────────────────────
alter table public.sales add column if not exists tipo text;
alter table public.sales add column if not exists tipo_fonte text;

do $$
begin
  if not exists (select 1 from pg_constraint
                  where conrelid = 'public.sales'::regclass and conname = 'sales_tipo_check') then
    alter table public.sales add constraint sales_tipo_check
      check (tipo is null or tipo in ('kit', 'pedido'));
  end if;
  if not exists (select 1 from pg_constraint
                  where conrelid = 'public.sales'::regclass and conname = 'sales_tipo_fonte_check') then
    alter table public.sales add constraint sales_tipo_fonte_check
      check (tipo_fonte is null or tipo_fonte in ('itens', 'vendedor'));
  end if;
end $$;

comment on column public.sales.tipo is
  'S3a (05/12/2026): kit = a venda tem um kit de degustação (um dos quatro ids do Bling), mesmo com outro produto junto; pedido = tem itens e nenhum é kit; vazio = não classificada (manual sem item).';
comment on column public.sales.tipo_fonte is
  'S3a: itens = calculado pelo gatilho de sale_items; vendedor = corrigido à mão, o gatilho não sobrescreve.';

-- ── 3. KIT PELOS IDS ───────────────────────────────────────────────────────────────────
-- A lista é a de backend/app/follow_up/kit.py (o teste test_s3a_migracao.py confere).
create or replace function public.fn_bling_produto_e_kit(p_id bigint)
returns boolean language sql immutable as $$
  select coalesce(p_id in (16637692216, 16658150270, 16697411791, 16701798396), false)
$$;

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
                    where i.sale_id = p_sale.id
                      and public.fn_bling_produto_e_kit(i.bling_product_id)))
$$;

-- ── 4. GATILHO DOS ITENS: metadata.kit dos eventos e sales.tipo ────────────────────────
-- Os itens chegam depois da venda (orders.py grava sales e depois sale_items; no update do
-- Bling apaga e regrava). Por isso é aqui, e não em sales, que o tipo é calculado.
create or replace function public.fn_lead_events_sale_items_kit()
returns trigger language plpgsql security definer set search_path = public, pg_temp as $$
declare
  v_sale uuid;
  v_kit boolean;
  v_tem_item boolean;
  v_tipo text;
begin
  if tg_op = 'UPDATE' then
    if new.bling_product_id is not distinct from old.bling_product_id
       and new.sale_id is not distinct from old.sale_id then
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
    v_tem_item := exists (select 1 from public.sale_items i where i.sale_id = v_sale);
    v_kit := exists (select 1 from public.sale_items i
                      where i.sale_id = v_sale
                        and public.fn_bling_produto_e_kit(i.bling_product_id));
    update public.lead_events e
       set metadata = coalesce(e.metadata, '{}'::jsonb) || jsonb_build_object('kit', v_kit)
     where e.dedupe_key in ('venda:' || v_sale, 'venda_cancelada:' || v_sale)
       and (e.metadata->'kit') is distinct from to_jsonb(v_kit);
    if v_tem_item then
      v_tipo := case when v_kit then 'kit' else 'pedido' end;
      update public.sales s
         set tipo = v_tipo, tipo_fonte = 'itens'
       where s.id = v_sale
         and s.tipo_fonte is distinct from 'vendedor'
         and (s.tipo is distinct from v_tipo or s.tipo_fonte is distinct from 'itens');
    end if;
  exception when others then
    raise warning 'fn_lead_events_sale_items_kit: %', sqlerrm;
  end;
  return null;
end $$;

revoke execute on function public.fn_lead_events_sale_items_kit() from public, anon, authenticated;

drop trigger if exists trg_lead_events_sale_items_kit on public.sale_items;
create trigger trg_lead_events_sale_items_kit
  after insert or delete or update of bling_product_id, sale_id
  on public.sale_items
  for each row execute function public.fn_lead_events_sale_items_kit();

commit;

notify pgrst, 'reload schema';

-- Conferência (não altera nada):
--   select key, label, order_index, is_protected from pipeline_stages
--    where pipeline_id = '28512569-84d4-4319-ac3d-d4eef6843027' order by order_index;
--   select column_name from information_schema.columns
--    where table_name = 'sales' and column_name in ('tipo', 'tipo_fonte');
--   select public.fn_bling_produto_e_kit(16637692216), public.fn_bling_produto_e_kit(1);
