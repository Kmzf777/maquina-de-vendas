-- supabase/migrations/20261206_s3a_kit_quinto_id.sql
--
-- S3a, decisão E49 do Rafael (06/12/2026): "Kit degustação personalizado" (16719862354, conta
-- `secundaria`) passa a ser kit. São cinco ids, os mesmos de backend/app/follow_up/kit.py
-- (o teste test_s3a_migracao_kit5.py confere).
--
-- Só recria `fn_bling_produto_e_kit`, que o gatilho dos itens e o histórico de vendas usam.
-- Vale para venda NOVA ou com item alterado. Não reclassifica venda antiga nem move card:
-- a venda de kit personalizado que já existe continua como está até um acerto à parte, com
-- simulação e ok do Rafael.
--
-- NAO E APLICADA PELO DEPLOY. Aplicar à mão, pelo psql do supabase_db, como `supabase_admin` ou
-- `postgres` (troca para o papel `postgres` sozinha), ANTES do push do código com cinco ids.
-- Reexecutar é seguro. Desfazer: scripts/s3a/rollback_20261206_s3a_kit_quinto_id.sql.

begin;
set local lock_timeout = '5s';
set local role postgres;

create or replace function public.fn_bling_produto_e_kit(p_id bigint)
returns boolean language sql immutable as $$
  select coalesce(p_id in (16637692216, 16658150270, 16697411791, 16701798396, 16719862354), false)
$$;

commit;

-- Conferência (não altera nada):
--   select public.fn_bling_produto_e_kit(16719862354), public.fn_bling_produto_e_kit(16536419853);
--   esperado: t, f
